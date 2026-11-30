"""The ledger. Only this module moves money or changes who holds a piece."""
import os
from datetime import date, datetime, timedelta, timezone

from app.adapters import boc, jinius
from app.contracts import Decision, QuoteRequest
from app.core import invoice_lines, payment, quote_data
from app.core.store import MAX_LEVELS, serialized, store
from app.decisioning import service as decisioning
from app.decisioning.lateness import apply_lateness_policy
from app.decisioning import pricing, v2_score
from app.shared import outbound
from app.shared.money import discount_cents
from app.shared.auth import demo_login_enabled
from app.shared.errors import AppError, conflict, forbidden, invalid, not_found


def _get(table: dict, key: str, what: str) -> dict:
    if key not in table:
        raise not_found(what)
    return table[key]


def _kind(org_id: str) -> str:
    return store.orgs[org_id]["kind"]


def _pieces(receivable_id: str, holder: str) -> list[dict]:
    """The holder's active pieces of one e-cheque, lowest hand-off level first.

    A holder can hold several pieces of the same e-cheque at different levels (its own level-0 piece
    and a piece that came back to it after two hand-offs). Each keeps its own level."""
    return sorted((p for p in store.positions.values()
                   if p["receivable_id"] == receivable_id and p["holder"] == holder and p["status"] == "ACTIVE"),
                  key=lambda p: (p["level"], p["id"]))


def _position(receivable_id: str, holder: str) -> dict | None:
    """The holder's lowest-level active piece (for callers that need one piece only)."""
    pieces = _pieces(receivable_id, holder)
    return pieces[0] if pieces else None


def _available(p: dict) -> int:
    return p["amount_cents"] - p["reserved_cents"]


def free_cents(receivable_id: str, holder: str, below_level: int | None = None) -> int:
    """What the holder can still use on this e-cheque (optionally only pieces below a level)."""
    return sum(_available(p) for p in _pieces(receivable_id, holder)
               if below_level is None or p["level"] < below_level)


def _reserve(receivable_id: str, holder: str, amount: int, below_level: int | None = None) -> list[dict]:
    """Reserve `amount` on the holder's pieces, lowest level first. Returns the parts reserved."""
    parts, left = [], amount
    for p in _pieces(receivable_id, holder):
        if left == 0:
            break
        if below_level is not None and p["level"] >= below_level:
            continue
        take = min(left, _available(p))
        if take > 0:
            p["reserved_cents"] += take
            parts.append({"position_id": p["id"], "cents": take, "level": p["level"]})
            left -= take
    if left:
        raise RuntimeError("Ledger broken: reservation larger than the free amount")
    return parts


def _reserved_parts(obj: dict, receivable_id: str, holder: str, amount: int) -> list[dict]:
    """The parts a quote or offer reserved. Records saved before parts existed: find them on the
    holder's reserved pieces, lowest level first."""
    if obj.get("parts"):
        return obj["parts"]
    parts, left = [], amount
    for p in _pieces(receivable_id, holder):
        take = min(left, p["reserved_cents"])
        if take > 0:
            parts.append({"position_id": p["id"], "cents": take, "level": p["level"]})
            left -= take
    if left:
        raise RuntimeError("Ledger broken: reservation not found on the holder's pieces")
    return parts


def release(obj: dict, receivable_id: str, holder: str, amount: int) -> None:
    """Undo a reservation (offer declined, funding declined)."""
    for part in _reserved_parts(obj, receivable_id, holder, amount):
        store.positions[part["position_id"]]["reserved_cents"] -= part["cents"]


def reserved_ok(obj: dict, receivable_id: str, holder: str, amount: int) -> bool:
    try:
        parts = _reserved_parts(obj, receivable_id, holder, amount)
    except RuntimeError:
        return False
    return all(store.positions[x["position_id"]]["status"] == "ACTIVE"
               and store.positions[x["position_id"]]["reserved_cents"] >= x["cents"] for x in parts)


def _consume(obj: dict, receivable_id: str, holder: str, amount: int) -> list[dict]:
    """Take the reserved parts off the holder. Returns the parts (each with its level)."""
    parts = _reserved_parts(obj, receivable_id, holder, amount)
    for part in parts:
        _take(store.positions[part["position_id"]], part["cents"])
    return parts


def _give(receivable_id: str, holder: str, amount: int, level: int) -> dict:
    """Add to the holder's piece at exactly this level. Pieces at other levels stay separate,
    so a piece that came back keeps its own hand-off count."""
    for p in _pieces(receivable_id, holder):
        if p["level"] == level:
            p["amount_cents"] += amount
            return p
    p = {"id": store.new_id("clm"), "receivable_id": receivable_id, "holder": holder,
         "amount_cents": amount, "reserved_cents": 0, "level": level, "status": "ACTIVE"}
    store.positions[p["id"]] = p
    return p


def _take(p: dict, amount: int) -> None:
    p["amount_cents"] -= amount
    p["reserved_cents"] -= amount
    if p["amount_cents"] == 0:
        p["status"] = "SPENT"


def _per_holder(held: list[dict]) -> list[dict]:
    """One payment line per holder, even when it holds pieces at several levels."""
    totals: dict[str, int] = {}
    for p in held:
        totals[p["holder"]] = totals.get(p["holder"], 0) + p["amount_cents"]
    return [{"holder_id": h, "amount_cents": c} for h, c in totals.items()]


def _require_open(rcv: dict, code: str) -> None:
    """Refuse a change on an e-cheque that is no longer open, saying why in plain words."""
    if rcv["status"] == "OPEN":
        return
    if rcv["status"] == "DEFAULTED":
        raise invalid("MARKED_NOT_PAID", "This e-cheque was marked as not paid by the bank. "
                                         "Contact the bank to sort out the payment")
    raise invalid(code, "This e-cheque is already paid")


def _check_sum(receivable_id: str) -> None:
    r = store.receivables[receivable_id]
    total = sum(p["amount_cents"] for p in store.positions.values()
                if p["receivable_id"] == receivable_id and p["status"] == "ACTIVE")
    if r["status"] == "OPEN" and total != r["face_cents"]:
        raise RuntimeError(f"Ledger broken: positions {total} != face {r['face_cents']}")


# ---- invoices -------------------------------------------------------------

def number_used(seller_id: str, number: str) -> bool:
    """Has this seller already issued an invoice with this number (ignoring case and spaces)?"""
    key = number.strip().casefold()
    return any(i["seller_id"] == seller_id and i["number"].strip().casefold() == key
               for i in store.invoices.values())


def suggest_number(seller_id: str, number: str) -> str:
    """The next free number like this one: INV-0007 -> INV-0008, else INV-7 -> INV-7-2, INV-7-3, ..."""
    import re
    m = re.match(r"^(.*?)(\d+)$", number)
    if m:
        head, digits = m.groups()
        n = int(digits)
        while True:
            n += 1
            candidate = f"{head}{n:0{len(digits)}d}"
            if not number_used(seller_id, candidate):
                return candidate
    n = 2
    while number_used(seller_id, f"{number}-{n}"):
        n += 1
    return f"{number}-{n}"


MAX_TERMS_DAYS = 365  # a due date at most a year ahead: longer is not a trade invoice


def invoice_channel(seller: str, buyer: str, *, demo: bool = False) -> str:
    mode = jinius.mode()
    if mode == "mock" or (seller in jinius.COMPANIES and buyer in jinius.COMPANIES):
        return "jinius"
    if mode == "sandbox" and demo and demo_login_enabled():
        return "demo"
    return "unavailable"


def number_prefix(seller_id: str) -> str:
    """The company's initials for its invoice numbers: Eleni's Bakery -> EB, Magics Fresh Market -> MFM."""
    import re
    words = re.findall(r"[A-Za-z]+", store.orgs.get(seller_id, {}).get("name", seller_id).replace("'s ", " "))
    initials = "".join(w[0] for w in words if w.lower() not in ("s", "ltd", "the", "of"))[:4].upper()
    return initials or "INV"


def next_number(seller_id: str) -> str:
    """The seller's next invoice number, <initials>-<year>-<4-digit counter>, one above the highest used this
    year. Jinius does not number invoices: the issuer sends its own documentNumber, new every time."""
    import re
    head = f"{number_prefix(seller_id)}-{store.today().year}-"
    pat = re.compile(re.escape(head) + r"(\d+)$", re.I)
    used = [int(m.group(1)) for i in store.invoices.values() if i["seller_id"] == seller_id
            for m in [pat.match(i["number"].strip())] if m]
    n = max(used, default=0) + 1
    while number_used(seller_id, f"{head}{n:04d}"):
        n += 1
    return f"{head}{n:04d}"


@serialized
def issue_invoice(actor: str, number: str, buyer_id: str, amount_cents: int | None, due_date: date,
                  lines: list[dict] | None = None, *, demo: bool = False) -> dict:
    """Issue by amount (one line, no VAT, as before) or by lines (amount = net + VAT of the lines).
    With both, they must agree."""
    # Small businesses and big companies both sell (e.g. City Services bills a mill for refuse collection).
    if _kind(actor) not in ("sme", "buyer"):
        raise forbidden("Only a company issues invoices")
    if buyer_id not in store.orgs or buyer_id == actor or _kind(buyer_id) == "bank":
        raise invalid("INVALID_BUYER", "Unknown buyer")
    number = (number or "").strip()
    if not number:
        raise invalid("INVALID_INVOICE", "Give the invoice a number")
    if number_used(actor, number):
        raise AppError(409, "DUPLICATE_NUMBER", f"You already issued an invoice numbered {number}. Use a new number",
                       {"suggested_number": suggest_number(actor, number)})
    priced = None
    if lines:
        if len(lines) > invoice_lines.MAX_LINES:
            raise invalid("INVALID_INVOICE", f"At most {invoice_lines.MAX_LINES} lines")
        priced, net, vat = invoice_lines.price(lines)
        if amount_cents is not None and amount_cents != net + vat:
            raise invalid("AMOUNT_MISMATCH", "amount_cents does not equal the lines' net plus VAT",
                          amount_cents=amount_cents, net_cents=net, vat_cents=vat, total_cents=net + vat)
        amount_cents = net + vat
    elif amount_cents is None:
        raise invalid("INVALID_INVOICE", "Send lines or amount_cents")
    else:
        net, vat = amount_cents, 0
    if amount_cents <= 0:
        raise invalid("INVALID_INVOICE", "The invoice total must be above zero")
    if amount_cents > invoice_lines.MAX_TOTAL_CENTS:
        raise invalid("INVALID_INVOICE", "The invoice total can be at most €1,000,000 including VAT")
    today = store.today()
    if due_date <= today:
        raise invalid("INVALID_INVOICE", f"Choose a due date after the app date ({today:%d %b %Y})")
    if (due_date - today).days > MAX_TERMS_DAYS:
        raise invalid("INVALID_INVOICE", f"The due date can be at most {MAX_TERMS_DAYS} days ahead")
    channel = invoice_channel(actor, buyer_id, demo=demo)
    if channel == "unavailable":
        raise invalid("JINIUS_COMPANY_UNAVAILABLE", "Both companies need a Jinius sandbox account to send this invoice")
    demo_only = channel == "demo"
    ref = None if demo_only else jinius.submit_invoice(number, actor, buyer_id, amount_cents, due_date.isoformat(), lines=priced)
    inv = {"id": store.new_id("inv"), "number": number, "seller_id": actor, "buyer_id": buyer_id,
           "amount_cents": amount_cents, "due_date": due_date.isoformat(), "status": "ISSUED",
           "external_ref": ref, "demo_only": demo_only, "receivable_id": None, "issue_date": today.isoformat(),
           "lines": priced, "net_cents": net, "vat_cents": vat}
    store.invoices[inv["id"]] = inv
    # The parties let the story guide tell a sent flour bill from any other invoice.
    store.emit("invoice.issued", invoice_id=inv["id"], external_ref=ref, seller_id=actor, buyer_id=buyer_id,
               amount_cents=amount_cents, **({"demo_only": True} if demo_only else {}))
    if not demo_only:
        _attach_invoice_pdf(inv)
    return inv


def _attach_invoice_pdf(inv: dict) -> None:
    """Attach the invoice PDF in Jinius (as the seller). The invoice already exists there, so a
    failure is only recorded, never raised."""
    from app.core import invoice_pdf
    try:
        name, content = invoice_pdf.build(inv)
        inv["pdf_file_id"] = jinius.attach_pdf(inv["external_ref"], inv["seller_id"], name, content)
    except Exception as e:  # noqa: BLE001 - nothing here may fail the invoice
        message = e.message if isinstance(e, AppError) else f"Invoice PDF not attached: {e}"
        inv["pdf_error"] = message[:200]
        store.emit("jinius.mirror_failed", invoice_id=inv["id"], message=message[:200])


def invoice_pdf_for(actor: str, invoice_id: str) -> tuple[str, bytes]:
    """(file name, PDF) for the seller, the buyer or the bank. Anyone else: 403."""
    from app.core import invoice_pdf
    inv = _get(store.invoices, invoice_id, "Invoice")
    if _kind(actor) != "bank" and actor not in (inv["seller_id"], inv["buyer_id"]):
        raise forbidden("Only the seller, the buyer or the bank can see this invoice")
    return invoice_pdf.build(inv)


@serialized
def approve_invoice(actor: str, invoice_id: str) -> dict:
    inv = _get(store.invoices, invoice_id, "Invoice")
    if actor != inv["buyer_id"]:
        raise forbidden("Only the buyer approves")
    if inv["status"] != "ISSUED":
        raise invalid("NOT_ISSUED", "Invoice is not waiting for approval")
    if not inv.get("demo_only"):
        jinius.approve_invoice(inv["external_ref"], inv["buyer_id"])
    inv["status"] = "APPROVED"
    # Every approved invoice becomes an e-cheque: a promise to pay on the due date that its holder
    # can split and pass on. Only one from a trusted big company (a programme member) can be paid
    # early by the bank; the others are paid by the buyer directly to each holder on the due date.
    trusted = not inv.get("demo_only") and inv["buyer_id"] in store.buyer_limits
    rcv = {"id": store.new_id("rcv"), "invoice_id": inv["id"], "buyer_id": inv["buyer_id"],
           "face_cents": inv["amount_cents"], "due_date": inv["due_date"], "status": "OPEN",
           "bank_backed": trusted}
    store.receivables[rcv["id"]] = rcv
    inv["receivable_id"] = rcv["id"]
    _give(rcv["id"], inv["seller_id"], inv["amount_cents"], level=0)
    if inv.get("demo_only"):
        store.emit("invoice.approved_outside_programme", invoice_id=inv["id"], receivable_id=rcv["id"],
                   buyer_id=inv["buyer_id"], amount_cents=inv["amount_cents"], demo_only=True)
        return inv
    if trusted:
        store.emit("invoice.approved", invoice_id=inv["id"], receivable_id=rcv["id"],
                   face_cents=rcv["face_cents"], due_date=rcv["due_date"])
    elif _kind(inv["buyer_id"]) == "sme":
        # A bill between small businesses (e.g. flour to the bakery): an e-cheque without the bank.
        # The buyer can also pay it with a piece of another e-cheque.
        store.emit("debt.approved", invoice_id=inv["id"], receivable_id=rcv["id"], debtor_id=inv["buyer_id"],
                   creditor_id=inv["seller_id"], amount_cents=inv["amount_cents"])
    else:
        # A big company that is not in the programme: an e-cheque, but the bank does not pay it early.
        store.emit("invoice.approved_outside_programme", invoice_id=inv["id"], receivable_id=rcv["id"],
                   buyer_id=inv["buyer_id"], amount_cents=inv["amount_cents"])
    # A new approved bill can close a circle of debts: clear it at once, no cash moves.
    from app.core import clearing
    clearing.auto(inv)
    return inv


def _with_open(i: dict) -> dict:
    """The invoice as the API shows it: lines (one synthesized line for invoices issued by amount
    only), net and VAT, the PDF link and where its e-cheque stands."""
    rcv = store.receivables.get(i.get("receivable_id") or "")
    lines = [dict(ln) for ln in i.get("lines") or [invoice_lines.legacy_line(i["amount_cents"])]]
    return {**i, "lines": lines, "net_cents": i.get("net_cents", i["amount_cents"]),
            "vat_cents": i.get("vat_cents", 0), "pdf_url": f"/api/v1/invoices/{i['id']}/pdf",
            # What is still owed: an e-cheque marked as not paid is still owed in full.
            "open_cents": rcv["face_cents"] if rcv and rcv["status"] in ("OPEN", "DEFAULTED") else 0,
            "bank_backed": bool(rcv and rcv.get("bank_backed")),
            "receivable_status": rcv["status"] if rcv else None, "late_allowed": bool(rcv and rcv.get("late_allowed"))}


invoice_view = _with_open


def list_invoices(actor: str) -> list[dict]:
    if _kind(actor) == "bank":
        return [_with_open(i) for i in store.invoices.values()]
    return [_with_open(i) for i in store.invoices.values() if actor in (i["seller_id"], i["buyer_id"])]


def positions(receivable_id: str) -> list[dict]:
    _get(store.receivables, receivable_id, "Receivable")
    return [p for p in store.positions.values() if p["receivable_id"] == receivable_id]


def my_positions(actor: str) -> list[dict]:
    out = []
    for p in store.positions.values():
        if p["holder"] == actor and p["status"] == "ACTIVE":
            r = store.receivables[p["receivable_id"]]
            out.append({**p, "receivable_status": r["status"], "buyer_id": r["buyer_id"], "due_date": r["due_date"],
                        "bank_backed": bool(r.get("bank_backed")),
                        "demo_only": bool(store.invoices[r["invoice_id"]].get("demo_only"))})
    return out


# ---- financing ------------------------------------------------------------

def buyer_exposure(buyer_id: str) -> dict:
    """The bank's limit for a buyer and how much of it is in use.

    An active member: its limit, what the bank holds or has reserved on its open e-cheques, and what is
    left. A suspended buyer (it did not pay an e-cheque) keeps its record: limit_cents is the limit it
    had, available_cents is 0 and status says SUSPENDED. Any other buyer: 404."""
    prog = store.programme.get(buyer_id) or {}
    active = buyer_id in store.buyer_limits
    if not active and prog.get("status") != "SUSPENDED":
        raise not_found("Buyer")
    rcvs = {r["id"] for r in store.receivables.values() if r["buyer_id"] == buyer_id and r["status"] == "OPEN"}
    funded = sum(p["amount_cents"] for p in store.positions.values()
                 if p["receivable_id"] in rcvs and p["holder"] == "bank" and p["status"] == "ACTIVE")
    reserved = sum(q["face_cents"] for q in store.quotes.values()
                   if q["receivable_id"] in rcvs and q["status"] in ("RESERVED", "REVIEW_REQUESTED"))
    if active:
        limit = store.buyer_limits[buyer_id]
        return {"buyer_id": buyer_id, "limit_cents": limit, "funded_cents": funded, "reserved_cents": reserved,
                "available_cents": limit - funded - reserved, "status": prog.get("status", "ACTIVE")}
    return {"buyer_id": buyer_id, "limit_cents": prog.get("limit_cents") or 0, "funded_cents": funded,
            "reserved_cents": reserved, "available_cents": 0, "status": "SUSPENDED", "limit_is_former": True,
            "suspended_reason": prog.get("suspended_reason"), "suspended_at": prog.get("suspended_at")}


def _check_open_for_changes(rcv: dict) -> None:
    if rcv.get("settlement_attempt") or rcv.get("bank_payment"):
        raise conflict("SETTLEMENT_IN_PROGRESS", "Wait for the current settlement to reconcile")
    if any(r["receivable_id"] == rcv["id"] and r["status"] == "REQUESTED" and r.get("payout_attempt")
           for r in store.credit_requests.values()):
        # A bank payout to the holders is unconfirmed: the ledger stays frozen until it is reconciled.
        raise conflict("PAYOUT_IN_PROGRESS", "Wait for the bank payout on this e-cheque to reconcile")
    if store.invoices[rcv["invoice_id"]].get("paid_externally"):
        raise invalid("PAID_EXTERNALLY", "Reconcile the external Jinius payment before continuing")


def require_no_pending_payments() -> None:
    if boc.mode() == "mock":
        return
    unfinished = any(
        q["status"] in ("RESERVED", "REVIEW_REQUESTED") and q.get("payout_attempt")
        for q in store.quotes.values()
    ) or any(
        r["status"] == "OPEN" and (r.get("settlement_attempt") or r.get("bank_payment"))
        for r in store.receivables.values()
    )
    if unfinished:
        raise conflict("PAYMENT_IN_PROGRESS", "Reconcile initiated bank payments before resetting")


def _require_matching_payment_modes() -> None:
    if boc.mode() != jinius.mode():
        raise conflict("PAYMENT_MODE_MISMATCH", "Run Jinius and BoC in the same mode for money movement")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "")
    return int(raw) if raw.isdecimal() and len(raw) <= 5 else default


def _after_due_carry() -> int:
    """Days an overdue buyer is still expected to take: the term an after-due quote is priced for."""
    return _env_int("PAYOTO_AFTER_DUE_CARRY_DAYS", 30)


def _after_due_extra() -> int:
    """Late surcharge on top of the normal rate for an overdue e-cheque, in bps a year."""
    return _env_int("PAYOTO_AFTER_DUE_EXTRA_BPS", 300)


def _check_after_due_window(q: dict, rcv: dict) -> None:
    """An overdue quote is good only while the e-cheque is within the after-due window: checked when the
    quote is made, and again when it is confirmed and when the bank funds it."""
    if not q.get("after_due"):
        return
    late = (store.today() - date.fromisoformat(rcv["due_date"])).days
    if late > _after_due_limit():
        raise invalid("TOO_LATE_TO_FINANCE",
                      f"The bank pays early on an overdue e-cheque only up to {_after_due_limit()} days after it",
                      days_overdue=late)


def _after_due_limit() -> int:
    """How many days after the due date the bank still finances an e-cheque."""
    return _env_int("PAYOTO_AFTER_DUE_MAX_DAYS", 60)


@serialized
def create_quote(actor: str, receivable_id: str, amount_cents: int) -> dict:
    rcv = _get(store.receivables, receivable_id, "Receivable")
    _require_open(rcv, "NOT_OPEN")
    if store.invoices[rcv["invoice_id"]].get("demo_only"):
        raise invalid("DEMO_INVOICE", "Demo invoices cannot be financed by the bank")
    if _kind(actor) == "bank":
        raise forbidden("The bank does not ask for quotes")
    ever_held = any(p["receivable_id"] == receivable_id and p["holder"] == actor for p in store.positions.values())
    if actor == rcv["buyer_id"] or not ever_held:
        raise forbidden("Only a holder can get paid early")
    free = free_cents(receivable_id, actor)
    if amount_cents <= 0 or amount_cents > free:
        raise invalid("INSUFFICIENT_AVAILABLE_FACE", "Not enough free amount on this invoice",
                      available_cents=free)
    _check_open_for_changes(rcv)
    quote_data.require_unpaid_invoice(store.invoices[rcv["invoice_id"]])
    as_of = store.today()
    due = date.fromisoformat(rcv["due_date"])
    days = (due - as_of).days
    exposure = buyer_exposure(rcv["buyer_id"]) if rcv["buyer_id"] in store.buyer_limits else None
    if exposure is None:
        raise invalid("BUYER_NOT_IN_PROGRAMME", "The bank pays early only on e-cheques from a trusted big company")
    # After the due date (outline 2b): the holder can still be paid, priced for the time the buyer is
    # still expected to take (AFTER_DUE_CARRY_DAYS) plus a late surcharge. The bank collects later.
    after_due = days < 0
    if after_due and -days > _after_due_limit():
        raise invalid("TOO_LATE_TO_FINANCE", f"The due date passed {-days} days ago. The bank finances an "
                      f"overdue e-cheque only up to {_after_due_limit()} days after it", days_overdue=-days)
    term = _after_due_carry() if after_due else max(0, days)
    records, evidence = quote_data.evidence(rcv["buyer_id"], as_of,
                                           store.buyer_history.get(rcv["buyer_id"], []))
    evidence["buyer_limit_left_cents"] = exposure["available_cents"]
    # The rate is worked out again on every quote: bank base + the buyer's payment record + the term.
    price = pricing.rate_today(rcv["buyer_id"], (store.programme.get(rcv["buyer_id"]) or {}).get("rate_bps"),
                               term)
    if os.environ.get("PAYOTO_ANNUAL_RATE_BPS"):
        price = {"mode": "fixed", "rate_bps": None}  # one configured rate for everyone wins
    if after_due and price.get("rate_bps") is not None:
        price = {**price, "after_due_bps": _after_due_extra(), "days_overdue": -days, "carry_days": term,
                 "rate_bps": price["rate_bps"] + _after_due_extra()}
    evidence["pricing"] = price
    decision = decisioning.quote(QuoteRequest(
        receivable_id=receivable_id, buyer_id=rcv["buyer_id"], holder_id=actor,
        face_cents=amount_cents, days_to_maturity=term,
        buyer_limit_cents=exposure["limit_cents"],
        buyer_exposure_cents=exposure["funded_cents"] + exposure["reserved_cents"],
        buyer_history=records,
        buyer_rate_bps=price["rate_bps"],
    ))
    if evidence.get("bank_error") and decision.verdict == "ELIGIBLE":
        decision = Decision(verdict="REVIEW_REQUIRED", rate_bps=0, discount_cents=0,
                            reason_codes=["BOC_BALANCE_UNAVAILABLE"],
                            reasons=["The Bank of Cyprus balance could not be verified."])
    decision = apply_lateness_policy(decision, records, due, days, evidence)
    # The late-payment model and the overdue rule: review, a higher price or a refusal (v2_score.py).
    _inv = store.invoices[rcv["invoice_id"]]
    v2_score.annotate(evidence, rcv["buyer_id"], _inv["seller_id"], _inv["number"], amount_cents, due, as_of)
    decision = v2_score.decide(decision, evidence, amount_cents, term)
    if decision.verdict == "ELIGIBLE":
        # One final rate everywhere: rate_bps, decision_data.pricing and the reason text.
        risk = (evidence.get("lateness_model") or {}).get("extra_bps") or 0
        sentence = pricing.finalize(evidence["pricing"], decision.rate_bps, risk)
        reasons = [sentence if r.startswith("The request passed the financing rules") else r
                   for r in decision.reasons]
        decision = Decision(verdict=decision.verdict, rate_bps=decision.rate_bps,
                            discount_cents=decision.discount_cents, reason_codes=decision.reason_codes,
                            reasons=reasons)
    review_price = None
    if decision.verdict == "REVIEW_REQUIRED":
        # What the bank would pay if a person approves: parts that add up, and a price ready for the review.
        rate = evidence["pricing"].get("rate_bps") or int(os.environ.get("PAYOTO_ANNUAL_RATE_BPS") or 0) or None
        if rate:
            pricing.finalize(evidence["pricing"], rate, 0)
            disc = discount_cents(amount_cents, rate, term)
            if disc < amount_cents:
                review_price = {"rate_bps": rate, "discount_cents": disc, "proceeds_cents": amount_cents - disc}
    q = {"id": store.new_id("qte"), "receivable_id": receivable_id, "holder_id": actor,
         "face_cents": amount_cents, "days": term, "rate_bps": decision.rate_bps,
         "after_due": after_due, "days_overdue": max(0, -days),
         "discount_cents": decision.discount_cents,
         "proceeds_cents": amount_cents - decision.discount_cents if decision.verdict == "ELIGIBLE" else 0,
         "verdict": decision.verdict,
         "reason_codes": decision.reason_codes + (["AFTER_DUE_DATE"] if after_due else []),
         "reasons": decision.reasons + ([f"The due date passed {-days} days ago. Priced for {term} more days, with a "
                                         f"{_after_due_extra() / 100:.2f}% a year late surcharge."] if after_due else []),
         "status": "REJECTED" if decision.verdict == "REJECT" else "QUOTED",
         "created_on": as_of.isoformat(), "created_at": datetime.now(timezone.utc).isoformat(),
         "decision_data": evidence}
    if review_price:
        q["review_price"] = review_price
    store.quotes[q["id"]] = q
    store.emit("quote.created", quote_id=q["id"], verdict=q["verdict"], face_cents=amount_cents)
    return q


PAY_EARLY_DAYS = 5  # a buyer may pay from this many days before the due date


QUOTE_TTL_MINUTES = 15  # a quote's fee, limit check and AI checks are good for this long, and for one demo day


def _require_fresh(q: dict) -> None:
    """A quote from an earlier demo day, or older than QUOTE_TTL_MINUTES, is refused: ask for a new offer."""
    stale = q.get("created_on") is not None and q["created_on"] != store.today().isoformat()
    if not stale and q.get("created_at"):
        age = datetime.now(timezone.utc) - datetime.fromisoformat(q["created_at"])
        stale = age > timedelta(minutes=QUOTE_TTL_MINUTES)
    if stale:
        q["status"] = "EXPIRED"
        raise invalid("QUOTE_EXPIRED", "This offer is out of date. Get a new offer.")


@serialized
def confirm_quote(actor: str, quote_id: str) -> dict:
    q = _get(store.quotes, quote_id, "Quote")
    if actor != q["holder_id"]:
        raise forbidden()
    if q["status"] == "REJECTED" and "BUYER_LIMIT_EXCEEDED" in q["reason_codes"]:
        raise invalid("BUYER_LIMIT_EXCEEDED", "The bank's limit for this buyer would be exceeded")
    if q["status"] != "QUOTED":
        raise invalid("NOT_QUOTED", "Quote cannot be confirmed in its current state")
    if q["verdict"] != "ELIGIBLE":
        raise invalid("NOT_ELIGIBLE", "This offer needs the bank to look at it: ask the bank to review it")
    _require_fresh(q)
    rcv = store.receivables[q["receivable_id"]]
    _check_open_for_changes(rcv)
    if rcv["status"] != "OPEN" or (date.fromisoformat(rcv["due_date"]) <= store.today() and not q.get("after_due")):
        raise invalid("QUOTE_EXPIRED", "The receivable is closed or due")
    _check_after_due_window(q, rcv)
    quote_data.require_unpaid_invoice(store.invoices[rcv["invoice_id"]])
    if q["face_cents"] > free_cents(q["receivable_id"], actor):
        raise invalid("INSUFFICIENT_AVAILABLE_FACE", "Not enough free amount on this invoice")
    buyer_id = store.receivables[q["receivable_id"]]["buyer_id"]
    if buyer_id not in store.buyer_limits:
        raise invalid("BUYER_NOT_IN_PROGRAMME", "The bank no longer pays early on e-cheques from this company")
    if q["face_cents"] > buyer_exposure(buyer_id)["available_cents"]:
        raise invalid("BUYER_LIMIT_EXCEEDED", "The bank's limit for this buyer would be exceeded")
    q["parts"] = _reserve(q["receivable_id"], actor, q["face_cents"])
    q["status"] = "RESERVED"
    # Amounts only (no company or receivable id), so the holder's own screen can say "EUR X on its way".
    store.emit("quote.reserved", quote_id=q["id"], face_cents=q["face_cents"], proceeds_cents=q["proceeds_cents"])
    return q


@serialized
def request_review(actor: str, quote_id: str) -> dict:
    """The holder sends a REVIEW_REQUIRED quote to the bank. The piece is reserved (as confirm does) and the
    bank sees it in its funding queue with needs_review. The bank approves or declines it."""
    q = _get(store.quotes, quote_id, "Quote")
    if actor != q["holder_id"]:
        raise forbidden()
    if q["status"] != "QUOTED" or q["verdict"] != "REVIEW_REQUIRED":
        raise invalid("NOT_REVIEWABLE", "Only an offer that needs the bank's review can be sent to the bank")
    price = q.get("review_price")
    if not price:
        raise invalid("NO_POSITIVE_PROCEEDS", "The quoted proceeds must be positive")
    _require_fresh(q)
    rcv = store.receivables[q["receivable_id"]]
    _check_open_for_changes(rcv)
    if rcv["status"] != "OPEN" or (date.fromisoformat(rcv["due_date"]) <= store.today() and not q.get("after_due")):
        raise invalid("QUOTE_EXPIRED", "The receivable is closed or due")
    _check_after_due_window(q, rcv)
    quote_data.require_unpaid_invoice(store.invoices[rcv["invoice_id"]])
    if q["face_cents"] > free_cents(q["receivable_id"], actor):
        raise invalid("INSUFFICIENT_AVAILABLE_FACE", "Not enough free amount on this invoice")
    buyer_id = rcv["buyer_id"]
    if buyer_id not in store.buyer_limits:
        raise invalid("BUYER_NOT_IN_PROGRAMME", "The bank no longer pays early on e-cheques from this company")
    if q["face_cents"] > buyer_exposure(buyer_id)["available_cents"]:
        raise invalid("BUYER_LIMIT_EXCEEDED", "The bank's limit for this buyer would be exceeded")
    q["parts"] = _reserve(q["receivable_id"], actor, q["face_cents"])
    q.update(rate_bps=price["rate_bps"], discount_cents=price["discount_cents"],
             proceeds_cents=price["proceeds_cents"], status="REVIEW_REQUESTED")
    store.emit("funding.review_requested", quote_id=q["id"], holder_id=actor, face_cents=q["face_cents"],
               proceeds_cents=q["proceeds_cents"])
    return q


@serialized
def approve_funding(actor: str, quote_id: str) -> dict:
    if _kind(actor) != "bank":
        raise forbidden("Only a bank operator approves funding")
    q = _get(store.quotes, quote_id, "Quote")
    if q["status"] == "FUNDED":
        return q
    if q["status"] not in ("RESERVED", "REVIEW_REQUESTED"):
        raise invalid("NOT_RESERVED", "Quote is not waiting for approval")
    if q["verdict"] != "ELIGIBLE" and q["status"] != "REVIEW_REQUESTED":
        raise invalid("NOT_ELIGIBLE", "Verdict needs a resolved review first")
    rcv = store.receivables[q["receivable_id"]]
    if not q.get("payout_attempt"):
        _require_matching_payment_modes()
        _check_open_for_changes(rcv)
        if rcv["status"] != "OPEN" or (date.fromisoformat(rcv["due_date"]) <= store.today() and not q.get("after_due")):
            raise invalid("QUOTE_EXPIRED", "The receivable is closed or due")
        _check_after_due_window(q, rcv)
        # A buyer suspended after the quote was reserved (it did not pay another promise) is out.
        if rcv["buyer_id"] not in store.buyer_limits:
            raise invalid("BUYER_NOT_IN_PROGRAMME", "The bank no longer pays early on e-cheques from this company")
        if q["proceeds_cents"] <= 0:
            raise invalid("NO_POSITIVE_PROCEEDS", "Funding proceeds must be positive")
        quote_data.require_unpaid_invoice(store.invoices[rcv["invoice_id"]])
    if not reserved_ok(q, q["receivable_id"], q["holder_id"], q["face_cents"]):
        raise conflict("RESERVATION_MISSING", "The quote no longer has its reserved amount")
    payout = payment.complete(q, "payout_attempt", "bank", [(q["holder_id"], q["proceeds_cents"])])
    # The bank's bought pieces keep the level each one had.
    for part in _consume(q, q["receivable_id"], q["holder_id"], q["face_cents"]):
        _give(q["receivable_id"], "bank", part["cents"], part["level"])
    q["status"] = "FUNDED"
    q["payout"] = payout
    _check_sum(q["receivable_id"])
    store.emit("funding.confirmed", quote_id=q["id"], holder_id=q["holder_id"],
               face_cents=q["face_cents"], proceeds_cents=q["proceeds_cents"], payout=payout)
    _attach_notice(q, rcv)
    payment.checkpoint()
    return q


def _attach_notice(q: dict, rcv: dict) -> None:
    """Show the change inside Jinius: attach a 'Notice of assignment' PDF to the invoice (as its seller).
    The bank has already paid, so a Jinius failure is only recorded, never undone or raised."""
    from app.core import notice
    inv = store.invoices[rcv["invoice_id"]]
    try:
        name, content = notice.build(q)
        q["notice_file_id"] = jinius.attach_file(inv["external_ref"], inv["seller_id"], name, content, "application/pdf")
        store.emit("jinius.notice_attached", invoice_id=inv["id"], invoice_number=inv["number"], holder_id=q["holder_id"],
                   seller_id=inv["seller_id"], external_ref=inv["external_ref"], file_name=name)
    except AppError as e:
        store.emit("jinius.mirror_failed", invoice_id=inv["id"], message=e.message[:200])


# ---- passing a piece on ---------------------------------------------------
# Rule: a business may pass a piece only to pay a real debt. The receiver must have sent it an
# approved, unpaid invoice, and the piece cannot be larger than what is still owed on it.

def owed_cents(inv: dict) -> int:
    """What the buyer can still pay its seller with a piece or in a debt circle.

    The bill is an e-cheque. Only the part its seller still holds (not passed on, not offered) counts:
    a part the seller passed to someone else is owed to that holder, paid on the due date."""
    pending = sum(a["amount_cents"] for a in store.assignments.values()
                  if a.get("pays_invoice_id") == inv["id"] and a["status"] == "PROPOSED")
    rcv = store.receivables.get(inv.get("receivable_id") or "")
    if rcv is not None:
        if rcv["status"] != "OPEN":
            return 0
        return free_cents(rcv["id"], inv["seller_id"]) - pending
    # Older bills saved before every invoice became an e-cheque.
    used = sum(a["amount_cents"] for a in store.assignments.values()
               if a.get("pays_invoice_id") == inv["id"] and a["status"] == "ACCEPTED")
    return inv["amount_cents"] - used - pending - inv.get("cleared_cents", 0)


def reduce_claim(inv: dict, amount_cents: int) -> None:
    """Part of a bill was paid without cash (with a piece, or in a debt circle): the seller's part of
    the bill's e-cheque shrinks by that amount. When nothing is left, the e-cheque and the bill are paid."""
    rcv = store.receivables.get(inv.get("receivable_id") or "")
    if rcv is None:
        return
    # Cancel the seller's highest-level free pieces first: its lower-level pieces can still be passed on.
    left = amount_cents
    for p in reversed(_pieces(rcv["id"], inv["seller_id"])):
        cut = min(left, _available(p))
        if cut <= 0:
            continue
        p["amount_cents"] -= cut
        left -= cut
        if p["amount_cents"] == 0:
            p["status"] = "SETTLED"
        if left == 0:
            break
    if left:
        raise RuntimeError("Ledger broken: the seller does not hold enough free amount to cancel")
    rcv["face_cents"] -= amount_cents
    if rcv["face_cents"] == 0:
        rcv["status"] = "SETTLED"
        inv["status"] = "PAID"
    _check_sum(rcv["id"])


def open_debts(debtor: str, creditor: str | None = None) -> list[dict]:
    """Approved, unpaid bills the debtor owes (to one creditor, or to anyone), oldest first."""
    bills = [i for i in store.invoices.values()
             if i["buyer_id"] == debtor and i["status"] == "APPROVED" and _kind(i["buyer_id"]) == "sme"
             and (creditor is None or i["seller_id"] == creditor) and owed_cents(i) > 0]
    return sorted(bills, key=lambda i: (i["due_date"], i["id"]))


def _debt_for(actor: str, to_id: str, amount_cents: int, pays_invoice_id: str | None) -> dict:
    who = store.orgs[to_id]["name"]
    if pays_invoice_id:
        bill = store.invoices.get(pays_invoice_id)
        if not bill or bill["seller_id"] != to_id or bill["buyer_id"] != actor or bill["status"] != "APPROVED":
            raise invalid("NO_DEBT", f"That is not an approved, unpaid invoice from {who} to you")
    else:
        bills = [bill for bill in open_debts(actor, to_id) if not bill.get("demo_only")]
        if not bills:
            raise invalid("NO_DEBT", f"You can pass a piece to {who} only to pay an approved invoice "
                                     "they sent you, and there is none open")
        bill = bills[0]
    owed = owed_cents(bill)
    if amount_cents > owed:
        raise invalid("MORE_THAN_OWED", f"You owe {who} only {owed / 100:.2f} EUR on invoice {bill['number']}",
                      owed_cents=owed, invoice_id=bill["id"])
    return bill


@serialized
def propose_assignment(actor: str, receivable_id: str, to_id: str, amount_cents: int, payable_ref: str,
                       pays_invoice_id: str | None = None) -> dict:
    rcv = _get(store.receivables, receivable_id, "Receivable")
    _require_open(rcv, "NOT_OPEN")
    if store.invoices[rcv["invoice_id"]].get("demo_only"):
        raise invalid("DEMO_INVOICE", "A demo e-cheque cannot be transferred")
    _check_open_for_changes(rcv)
    if to_id not in store.orgs or _kind(to_id) == "bank" or to_id == actor:
        raise invalid("INVALID_ASSIGNEE", "A piece can only be passed to another company")
    if to_id == rcv["buyer_id"]:
        # It would hold a claim on itself and be paid its own money at settlement.
        # What the two owe each other is cancelled in a debt circle instead (POST /bank/clearing).
        raise invalid("OWN_ECHEQUE", f"{store.orgs[to_id]['name']} owes this e-cheque, so it cannot hold a piece "
                                     "of it. The bank can cancel what you owe each other in a debt circle")
    free = free_cents(receivable_id, actor)
    if amount_cents <= 0 or amount_cents > free:
        raise invalid("INSUFFICIENT_AVAILABLE_FACE", "Not enough free amount on this invoice",
                      available_cents=free)
    # Only pieces handed on fewer than MAX_LEVELS times can move again; the lowest levels go first.
    passable = free_cents(receivable_id, actor, below_level=MAX_LEVELS)
    if amount_cents > passable:
        if passable > 0:
            message = (f"You can pass on up to EUR {passable / 100:,.2f} of this e-cheque (pieces you received "
                       "from your customers cannot be passed on again)")
        else:
            message = ("This piece cannot be passed on again: it has already been passed on "
                       f"{MAX_LEVELS} times. It is still paid to you on the due date")
        raise invalid("MAX_LEVELS_REACHED", message, passable_cents=passable)
    bill = _debt_for(actor, to_id, amount_cents, pays_invoice_id)
    if bill.get("demo_only"):
        raise invalid("DEMO_INVOICE", "A demo invoice can only be paid in the demo")
    parts = _reserve(receivable_id, actor, amount_cents, below_level=MAX_LEVELS)
    a = {"id": store.new_id("asg"), "receivable_id": receivable_id, "from_id": actor, "to_id": to_id,
         "amount_cents": amount_cents, "payable_ref": payable_ref or f"invoice {bill['number']}",
         "pays_invoice_id": bill["id"], "level": max(x["level"] for x in parts) + 1, "parts": parts,
         "status": "PROPOSED"}
    store.assignments[a["id"]] = a
    store.emit("assignment.proposed", assignment_id=a["id"], receivable_id=receivable_id, from_id=actor, to_id=to_id, amount_cents=amount_cents,
               pays_invoice_id=bill["id"], pays_invoice_number=bill["number"],
               bill_open_cents=owed_cents(bill),
               # What the receiver is offered: whose e-cheque, when it is due, and its hand-off count.
               buyer_id=rcv["buyer_id"], due_date=rcv["due_date"], level=a["level"],
               bank_backed=bool(rcv.get("bank_backed")))
    return a


@serialized
def answer_assignment(actor: str, assignment_id: str, accept: bool) -> dict:
    a = _get(store.assignments, assignment_id, "Assignment")
    if actor != a["to_id"]:
        raise forbidden("Only the receiving business answers")
    if a["status"] != "PROPOSED":
        raise invalid("NOT_PROPOSED", "Assignment was already answered")
    _check_open_for_changes(store.receivables[a["receivable_id"]])
    if accept:
        # The bill may have been paid, or passed on, since the piece was offered: never pay it twice.
        bill = store.invoices.get(a.get("pays_invoice_id") or "")
        if bill and (bill["status"] == "PAID" or owed_cents(bill) + a["amount_cents"] < a["amount_cents"]):
            # owed_cents already counts this offer as pending, hence the amount added back above.
            release(a, a["receivable_id"], a["from_id"], a["amount_cents"])
            a["status"] = "EXPIRED"
            raise invalid("BILL_ALREADY_PAID",
                          f"Invoice {bill['number']} is already paid, or less is owed on it than this piece")
        # Each part moves one level up from the level it had, so it is never relabelled.
        for part in _consume(a, a["receivable_id"], a["from_id"], a["amount_cents"]):
            level = part["level"] + 1 if a.get("parts") else a["level"]
            _give(a["receivable_id"], a["to_id"], part["cents"], level)
        a["status"] = "ACCEPTED"
        _check_sum(a["receivable_id"])
        store.emit("claim.assigned", assignment_id=a["id"], from_id=a["from_id"], to_id=a["to_id"],
                   amount_cents=a["amount_cents"], payable_ref=a["payable_ref"],
                   pays_invoice_id=a.get("pays_invoice_id"))
        _pay_debt_with_piece(a)
    else:
        release(a, a["receivable_id"], a["from_id"], a["amount_cents"])
        a["status"] = "DECLINED"
        store.emit("assignment.declined", assignment_id=a["id"])
    return a


def _pay_debt_with_piece(a: dict) -> None:
    """The accepted piece pays the bill. Jinius records it as paid by method Other, with the piece
    transfer as reference. The ledger change already happened, so a Jinius failure is reported as an
    event, never undone."""
    bill = store.invoices.get(a.get("pays_invoice_id") or "")
    if not bill:
        return
    try:
        payment_id = jinius.mark_paid(bill["external_ref"], bill["buyer_id"], a["amount_cents"],
                                      reference=f"PAYOTO-{a['id']}",
                                      comments="Paid with a piece of an approved invoice (PAYOTO)")
        if payment_id:
            jinius.accept_payment(bill["external_ref"], bill["seller_id"], payment_id)
    except AppError as e:
        store.emit("jinius.mirror_failed", invoice_id=bill["id"], message=e.message[:200])
    if bill.get("receivable_id"):
        reduce_claim(bill, a["amount_cents"])
    elif owed_cents(bill) <= 0:
        bill["status"] = "PAID"
    store.emit("debt.paid", invoice_id=bill["id"], invoice_number=bill["number"], debtor_id=bill["buyer_id"],
               creditor_id=bill["seller_id"], amount_cents=a["amount_cents"], fully_paid=bill["status"] == "PAID")


# ---- settlement -----------------------------------------------------------

def expire_offers(receivable_id: str) -> None:
    """Pending piece offers on an e-cheque that is paid or paid out: expire them and tell both sides."""
    for a in store.assignments.values():
        if a["receivable_id"] == receivable_id and a["status"] == "PROPOSED":
            a["status"] = "EXPIRED"
            store.emit("assignment.expired", assignment_id=a["id"], receivable_id=receivable_id,
                       from_id=a["from_id"], to_id=a["to_id"], amount_cents=a["amount_cents"],
                       payable_ref=a.get("payable_ref"))

@serialized
def settle(actor: str, receivable_id: str, amount_cents: int) -> dict:
    rcv = _get(store.receivables, receivable_id, "Receivable")
    if actor != rcv["buyer_id"]:
        raise forbidden("Only the buyer settles")
    _require_open(rcv, "ALREADY_SETTLED")
    if amount_cents != rcv["face_cents"]:
        raise invalid("INVARIANT_VIOLATION", "Settlement is one exact full payment",
                      face_cents=rcv["face_cents"])
    inv = store.invoices[rcv["invoice_id"]]
    opens = date.fromisoformat(rcv["due_date"]) - timedelta(days=PAY_EARLY_DAYS)
    if store.today() < opens:
        raise invalid("NOT_DUE", f"This invoice is due on {rcv['due_date']}. Payment opens {PAY_EARLY_DAYS} days "
                      f"before the due date, on {opens.isoformat()}", due_date=rcv["due_date"])
    if inv.get("demo_only"):
        return _settle_direct(rcv, inv)
    held_by_bank = any(p["receivable_id"] == receivable_id and p["holder"] == "bank" and p["status"] == "ACTIVE"
                       for p in store.positions.values())
    if rcv["buyer_id"] not in store.buyer_limits and not held_by_bank and not rcv.get("bank_payment"):
        return _settle_direct(rcv, inv)
    if not rcv.get("settlement_attempt") and not rcv.get("bank_payment"):
        _require_matching_payment_modes()
        _check_open_for_changes(rcv)
        if date.fromisoformat(rcv["due_date"]) < store.today() and not rcv.get("late_allowed"):
            raise invalid("LATE_SETTLEMENT_REVIEW", "Late payment: the bank must allow it first")
        if any(q["receivable_id"] == receivable_id and q["status"] in ("RESERVED", "REVIEW_REQUESTED")
               and q.get("payout_attempt") and q["payout_attempt"].get("result", {}).get("status") != "RJCT"
               for q in store.quotes.values()):
            raise conflict("FUNDING_IN_PROGRESS", "Reconcile pending funding before settling")
        quote_data.require_unpaid_invoice(inv)
    held = [p for p in store.positions.values()
            if p["receivable_id"] == receivable_id and p["status"] == "ACTIVE"]
    allocations = _per_holder(held)
    assert sum(x["amount_cents"] for x in allocations) == amount_cents
    # External calls first, so a refusal leaves the ledger untouched.
    # 1. The buyer pays once; the bank splits it to the current holders.
    # Kept on the receivable, so a retry after a later failure never pays twice.
    bank_payment = rcv.get("bank_payment")
    if not bank_payment or bank_payment.get("status") != "CPLT":
        if bank_payment and not rcv.get("settlement_attempt"):
            raise conflict("BANK_PAYMENT_UNCONFIRMED", "Reconcile the earlier bank payment before continuing")
        try:
            bank_payment = payment.complete(rcv, "settlement_attempt", rcv["buyer_id"],
                                            [(x["holder_id"], x["amount_cents"]) for x in allocations])
        except AppError as e:
            if e.code == "BANK_PAYMENT_REJECTED":
                # Cleared by payment.complete, so the buyer can try again. The buyer sees this event.
                store.emit("settlement.failed", receivable_id=receivable_id, buyer_id=rcv["buyer_id"],
                           amount_cents=amount_cents, reason="BANK_PAYMENT_REJECTED",
                           message="The bank rejected the payment. Nothing was paid; you can try again.")
                payment.checkpoint()
            raise
        rcv["bank_payment"] = bank_payment
        payment.checkpoint()
    # 2. Mirror the payment into Jinius: buyer records it, seller confirms it.
    resume = rcv.get("jinius_mirror_started", False)
    if jinius.mode() != "mock" and not resume:
        rcv["jinius_mirror_started"] = True
        try:
            payment.checkpoint()
        except Exception:
            rcv.pop("jinius_mirror_started")
            raise
    options = {"resume": True} if resume and jinius.mode() != "mock" else {}
    try:
        payment_id = jinius.mark_paid(inv["external_ref"], inv["buyer_id"], amount_cents,
                                      reference=bank_payment.get("ref"), **options)
    except AppError as e:
        if outbound.not_sent(e) and rcv.pop("jinius_mirror_started", None):
            # Nothing was recorded in Jinius: the next try sends "mark as paid" again (the bank is not paid twice).
            payment.checkpoint()
        raise
    if payment_id:
        jinius.accept_payment(inv["external_ref"], inv["seller_id"], payment_id)
    for q in store.quotes.values():
        if q["receivable_id"] == receivable_id and q["status"] in ("QUOTED", "RESERVED", "REVIEW_REQUESTED"):
            q["status"] = "EXPIRED"
    expire_offers(receivable_id)
    for p in held:
        p["status"], p["reserved_cents"] = "SETTLED", 0
    rcv["status"] = "SETTLED"
    inv["status"] = "PAID"
    days_late = max(0, (store.today() - date.fromisoformat(rcv["due_date"])).days)
    store.buyer_history.setdefault(rcv["buyer_id"], []).append(
        {"amount_cents": amount_cents, "days_late": days_late})
    stl = {"id": store.new_id("stl"), "receivable_id": receivable_id, "amount_cents": amount_cents,
           "allocations": allocations, "payment": bank_payment}
    store.settlements[stl["id"]] = stl
    store.emit("settlement.done", settlement_id=stl["id"], paid_on=store.today().isoformat(), receivable_id=receivable_id,
               amount_cents=amount_cents, allocations=allocations, payment=bank_payment)
    payment.checkpoint()
    return stl


def _settle_direct(rcv: dict, inv: dict) -> dict:
    """An e-cheque without the bank (not from a trusted big company): on the due date the buyer pays
    each holder directly. No Bank of Cyprus payment, no fee. Jinius records the invoice as paid."""
    _check_open_for_changes(rcv)
    held = [p for p in store.positions.values() if p["receivable_id"] == rcv["id"] and p["status"] == "ACTIVE"]
    allocations = _per_holder(held)
    amount_cents = rcv["face_cents"]
    assert sum(x["amount_cents"] for x in allocations) == amount_cents
    reference = "PAYOTO-DIRECT-" + rcv["id"].split("_")[-1]
    demo_only = inv.get("demo_only", False)
    if not demo_only:
        try:
            payment_id = jinius.mark_paid(inv["external_ref"], inv["buyer_id"], amount_cents, reference=reference,
                                          comments="Paid directly to each holder of the e-cheque, no bank (PAYOTO)")
            if payment_id:
                jinius.accept_payment(inv["external_ref"], inv["seller_id"], payment_id)
        except AppError as e:
            store.emit("jinius.mirror_failed", invoice_id=inv["id"], message=e.message[:200])
    expire_offers(rcv["id"])
    for p in held:
        p["status"], p["reserved_cents"] = "SETTLED", 0
    rcv["status"] = "SETTLED"
    inv["status"] = "PAID"
    if not demo_only:
        days_late = max(0, (store.today() - date.fromisoformat(rcv["due_date"])).days)
        store.buyer_history.setdefault(rcv["buyer_id"], []).append({"amount_cents": amount_cents, "days_late": days_late})
    direct = {"direct": True, "ref": reference, **({"demo_only": True} if demo_only else {})}
    stl = {"id": store.new_id("stl"), "receivable_id": rcv["id"], "amount_cents": amount_cents,
           "allocations": allocations, "payment": direct}
    store.settlements[stl["id"]] = stl
    store.emit("settlement.done", settlement_id=stl["id"], paid_on=store.today().isoformat(), receivable_id=rcv["id"], amount_cents=amount_cents,
               allocations=allocations, payment=direct, direct=True, **({"demo_only": True} if demo_only else {}))
    return stl
