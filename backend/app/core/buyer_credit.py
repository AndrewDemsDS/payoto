"""When the big buyer needs longer to pay (pitch outline 2, "Buyer will"): it asks Bank of Cyprus for
more time, or for a loan to pay the invoice now (BoC factoring / loan application).

Either way the small businesses never wait: when the bank approves, it pays every holder of the
e-cheque (other than itself) the full amount it holds, at once. Then:

- more time: the due date moves 14 or 30 days. The buyer pays the bank the full amount then, plus a fee
  (amount x (agreed rate + 2%) x days / 365).
- loan: the e-cheque is paid off today (Jinius: Paid, reference PAYOTO-LOAN-...). The buyer repays the
  bank in equal monthly instalments over 3, 6 or 12 months at the agreed rate + 4% a year.

Only for e-cheques behind a trusted buyer, from 7 days before the due date to 60 days after it. The bank
sees a check of the buyer's payment record with each request; the decision is the bank's.
Repayments themselves happen outside the demo.
"""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.adapters import jinius
from app.core import payment
from app.core.store import serialized, store
from app.shared.errors import AppError, conflict, forbidden, invalid, not_found

WINDOW_BEFORE, WINDOW_AFTER = 7, 60
TIME_DAYS = (14, 30)
LOAN_MONTHS = (3, 6, 12)
TIME_EXTRA_BPS, LOAN_EXTRA_BPS = 200, 400


def _rcv(receivable_id: str) -> dict:
    rcv = store.receivables.get(receivable_id)
    if rcv is None:
        raise not_found("Receivable")
    return rcv


def _rate(buyer: str) -> int:
    return int((store.programme.get(buyer) or {}).get("rate_bps") or 500)


def _cents(x: Decimal) -> int:
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _fee(face: int, rate_bps: int, days: int) -> int:
    """Extension fee in whole cents, rounded half up (not banker's rounding)."""
    return _cents(Decimal(face) * Decimal(rate_bps) / Decimal(10_000) * Decimal(days) / Decimal(365))


def _monthly(principal: int, annual_bps: int, months: int) -> int:
    r = Decimal(annual_bps) / Decimal(10_000) / Decimal(12)
    if not r:
        return _cents(Decimal(principal) / Decimal(months))
    return _cents(Decimal(principal) * r / (1 - (1 + r) ** -months))


def _days_to_due(rcv: dict) -> int:
    return (date.fromisoformat(rcv["due_date"]) - store.today()).days


def _check(rcv: dict) -> None:
    if rcv["status"] != "OPEN":
        raise invalid("NOT_OPEN", "This e-cheque is already paid or marked as not paid")
    if not rcv.get("bank_backed") or rcv["buyer_id"] not in store.buyer_limits:
        raise invalid("BUYER_NOT_IN_PROGRAMME", "Only a trusted buyer in the bank's programme can ask the bank")
    left = _days_to_due(rcv)
    if left > WINDOW_BEFORE:
        raise invalid("TOO_EARLY", f"You can ask from {WINDOW_BEFORE} days before the due date", days_to_due=left)
    if -left > WINDOW_AFTER:
        raise invalid("TOO_LATE", f"Only up to {WINDOW_AFTER} days after the due date", days_late=-left)
    if rcv.get("settlement_attempt") or rcv.get("bank_payment"):
        raise conflict("SETTLEMENT_IN_PROGRESS", "A payment from the buyer is being reconciled")


def assessment(buyer: str) -> dict:
    """What the bank sees next to a request: the buyer's payment record, in plain words."""
    from app.bank.service import payment_summary
    s = payment_summary(buyer)
    recent = s["recent_avg_days_late"]
    open_now = sum(r["face_cents"] for r in store.receivables.values()
                   if r["buyer_id"] == buyer and r["status"] == "OPEN" and r.get("bank_backed"))
    if recent is None:
        view, tone = "No payment record yet: the bank should look closely.", "wait"
    elif recent <= 5:
        view, tone = f"Pays on time (about {recent} days late on average lately). Low risk to give it time.", "ok"
    elif recent <= 15:
        view, tone = f"Pays {recent} days late on average lately. Some risk: a shorter term is safer.", "wait"
    else:
        view, tone = f"Pays {recent} days late on average lately. High risk.", "bad"
    return {"payments": s["payments"], "recent_avg_days_late": recent, "open_cents": open_now,
            "view": view, "tone": tone}


def options(actor: str, receivable_id: str) -> dict:
    """What the buyer can ask for on this e-cheque, with the prices (changes nothing)."""
    rcv = _rcv(receivable_id)
    if actor != rcv["buyer_id"]:
        raise forbidden("Only the buyer asks for more time")
    face, rate = rcv["face_cents"], _rate(rcv["buyer_id"])
    pending = next((r for r in store.credit_requests.values()
                    if r["receivable_id"] == receivable_id and r["status"] == "REQUESTED"), None)
    try:
        _check(rcv)
        allowed, why = True, None
    except AppError as e:
        allowed, why = False, e.message
    return {
        "receivable_id": receivable_id, "face_cents": face, "due_date": rcv["due_date"],
        "allowed": allowed and not pending, "why_not": why or ("A request is already with the bank" if pending else None),
        "pending": pending,
        "time": [{"days": d, "new_due_date": (date.fromisoformat(rcv["due_date"]) + timedelta(days=d)).isoformat(),
                  "rate_bps": rate + TIME_EXTRA_BPS,
                  "fee_cents": _fee(face, rate + TIME_EXTRA_BPS, d)} for d in TIME_DAYS],
        "loan": [{"months": m, "rate_bps": rate + LOAN_EXTRA_BPS,
                  "monthly_cents": _monthly(face, rate + LOAN_EXTRA_BPS, m),
                  "interest_cents": _monthly(face, rate + LOAN_EXTRA_BPS, m) * m - face} for m in LOAN_MONTHS],
    }


@serialized
def request(actor: str, receivable_id: str, kind: str, days: int | None = None, months: int | None = None) -> dict:
    rcv = _rcv(receivable_id)
    if actor != rcv["buyer_id"]:
        raise forbidden("Only the buyer asks for more time")
    _check(rcv)
    if any(r["receivable_id"] == receivable_id and r["status"] == "REQUESTED" for r in store.credit_requests.values()):
        raise conflict("ALREADY_REQUESTED", "A request for this e-cheque is already with the bank")
    offer = options(actor, receivable_id)
    if kind == "time":
        pick = next((o for o in offer["time"] if o["days"] == days), None)
    elif kind == "loan":
        pick = next((o for o in offer["loan"] if o["months"] == months), None)
    else:
        raise invalid("BAD_KIND", "Ask for 'time' or a 'loan'")
    if pick is None:
        raise invalid("BAD_TERM", f"Choose {TIME_DAYS} days or {LOAN_MONTHS} months")
    inv = store.invoices[rcv["invoice_id"]]
    req = {"id": store.new_id("crd"), "kind": kind, "receivable_id": receivable_id, "buyer_id": actor,
           "buyer_name": store.orgs[actor]["name"], "seller_id": inv["seller_id"], "invoice_number": inv["number"],
           "face_cents": rcv["face_cents"], "due_date": rcv["due_date"], "status": "REQUESTED",
           "requested_on": store.today().isoformat(), **pick, "assessment": assessment(actor)}
    store.credit_requests[req["id"]] = req
    store.emit("credit.requested", request_id=req["id"], receivable_id=receivable_id, kind=kind, buyer_id=actor, invoice_number=inv["number"],
               face_cents=req["face_cents"], days=days, months=months)
    return req


def _get(request_id: str) -> dict:
    req = store.credit_requests.get(request_id)
    if req is None:
        raise not_found("Request")
    return req


def _pay_the_holders(req: dict, rcv: dict) -> list[dict]:
    """The bank pays every other holder its full amount now and takes their part of the e-cheque.

    The holders and amounts are frozen at the first payout attempt (req["payout_plan"]) and reused on every
    retry. A piece moves to the bank only after the payout it was part of completed."""
    from app.core.service import _give, expire_offers
    plan = req.get("payout_plan")
    if plan is None:
        held = [p for p in store.positions.values()
                if p["receivable_id"] == rcv["id"] and p["status"] == "ACTIVE" and p["holder"] != "bank"]
        if any(p["reserved_cents"] for p in held):
            raise conflict("FUNDING_IN_PROGRESS", "A holder has a request with the bank on this e-cheque; finish it first")
        plan = [{"position_id": p["id"], "holder_id": p["holder"], "name": store.orgs[p["holder"]]["name"],
                 "amount_cents": p["amount_cents"]} for p in held]
        req["payout_plan"] = plan
    else:
        for x in plan:  # the ledger is frozen while the payout is unconfirmed; check it really is
            p = store.positions.get(x["position_id"])
            if p is None or p["status"] != "ACTIVE" or p["amount_cents"] != x["amount_cents"] or p["holder"] != x["holder_id"]:
                raise conflict("PAYOUT_PLAN_CHANGED", "A holder's piece changed since the payout started; reconcile with the bank")
    paid = [{k: x[k] for k in ("holder_id", "name", "amount_cents")} for x in plan]
    if paid:
        try:
            result = payment.complete(req, "payout_attempt", "bank", [(x["holder_id"], x["amount_cents"]) for x in paid])
        except AppError as e:
            if e.code == "BANK_PAYMENT_REJECTED":
                req.pop("payout_plan", None)  # nothing was paid: a retry may look at the holders again
                payment.checkpoint()
            raise
        req["payout_ref"] = result.get("ref")
    for x in plan:
        p = store.positions[x["position_id"]]
        amount, level = p["amount_cents"], p["level"]
        p["amount_cents"], p["reserved_cents"], p["status"] = 0, 0, "SPENT"
        _give(rcv["id"], "bank", amount, level)
    expire_offers(rcv["id"])
    for q in store.quotes.values():
        if q["receivable_id"] == rcv["id"] and q["status"] == "QUOTED":
            q["status"] = "EXPIRED"
    return paid


def _refresh_terms(req: dict, rcv: dict) -> None:
    """A debt circle may have cut the e-cheque since the request: price it on what is owed now."""
    face = rcv["face_cents"]
    if face == req["face_cents"]:
        return
    req["face_cents"] = face
    if req["kind"] == "time":
        req["fee_cents"] = _fee(face, req["rate_bps"], req["days"])
    else:
        req["monthly_cents"] = _monthly(face, req["rate_bps"], req["months"])
        req["interest_cents"] = req["monthly_cents"] * req["months"] - face


@serialized
def approve(actor: str, request_id: str) -> dict:
    req = _get(request_id)
    if req["status"] == "APPROVED":
        return req
    if req["status"] != "REQUESTED":
        raise invalid("NOT_REQUESTED", "This request is no longer waiting")
    rcv = _rcv(req["receivable_id"])
    _check(rcv)
    if not req.get("payout_attempt"):
        _refresh_terms(req, rcv)
    req["paid_now"] = _pay_the_holders(req, rcv)
    inv = store.invoices[rcv["invoice_id"]]
    if req["kind"] == "time":
        rcv.setdefault("original_due_date", rcv["due_date"])
        rcv["due_date"] = req["new_due_date"]
        # PAYOTO's copy of the invoice moves with it (Jinius keeps the original due date).
        inv.setdefault("original_due_date", inv["due_date"])
        inv["due_date"] = req["new_due_date"]
        rcv["late_allowed"] = True
        rcv["extension"] = {"request_id": req["id"], "days": req["days"], "fee_cents": req["fee_cents"]}
    else:
        # The loan pays the e-cheque off today: the bank (now the only holder) is paid by the loan.
        ref = "PAYOTO-LOAN-" + req["id"].split("_")[-1]
        try:
            payment_id = jinius.mark_paid(inv["external_ref"], inv["buyer_id"], rcv["face_cents"], reference=ref,
                                          comments="Paid with a Bank of Cyprus loan (PAYOTO)")
            if payment_id:
                jinius.accept_payment(inv["external_ref"], inv["seller_id"], payment_id)
        except AppError as e:  # the ledger is right either way; report the Jinius step
            store.emit("jinius.mirror_failed", invoice_id=inv["id"], message=e.message[:200])
        for p in store.positions.values():
            if p["receivable_id"] == rcv["id"] and p["status"] == "ACTIVE":
                p["status"], p["reserved_cents"] = "SETTLED", 0
        rcv["status"], inv["status"] = "SETTLED", "PAID"
        rcv["paid_by_loan"] = req["id"]
        days_late = max(0, (store.today() - date.fromisoformat(rcv["due_date"])).days)
        store.buyer_history.setdefault(rcv["buyer_id"], []).append({"amount_cents": rcv["face_cents"],
                                                                     "days_late": days_late})
        start = store.today()
        req["reference"] = ref
        req["schedule"] = [{"n": i + 1, "date": (start + timedelta(days=30 * (i + 1))).isoformat(),
                            "amount_cents": req["monthly_cents"]} for i in range(req["months"])]
    req["status"], req["decided_on"], req["decided_by"] = "APPROVED", store.today().isoformat(), actor
    store.emit("credit.approved", request_id=req["id"], receivable_id=req["receivable_id"], kind=req["kind"], buyer_id=req["buyer_id"],
               invoice_number=req["invoice_number"], face_cents=req["face_cents"], paid_now=req["paid_now"],
               new_due_date=req.get("new_due_date"), fee_cents=req.get("fee_cents"),
               months=req.get("months"), monthly_cents=req.get("monthly_cents"), reference=req.get("reference"))
    return req


@serialized
def decline(actor: str, request_id: str, reason: str = "") -> dict:
    req = _get(request_id)
    if req["status"] != "REQUESTED":
        raise invalid("NOT_REQUESTED", "This request is no longer waiting")
    if req.get("payout_attempt"):
        raise conflict("PAYOUT_IN_PROGRESS", "The bank already started paying the holders; approve again to finish it")
    req["status"], req["decided_on"], req["decided_by"], req["reason"] = "DECLINED", store.today().isoformat(), actor, reason
    store.emit("credit.declined", request_id=req["id"], receivable_id=req["receivable_id"], kind=req["kind"], buyer_id=req["buyer_id"],
               invoice_number=req["invoice_number"], reason=reason)
    return req


def for_bank() -> list[dict]:
    return sorted(store.credit_requests.values(), key=lambda r: (r["status"] != "REQUESTED", r["id"]))
