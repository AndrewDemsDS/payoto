"""Relationship score and financing options for the advisor. Read-only.

Every lateness number OTO quotes comes from the same place as the funding quote:
  - late_risk: the decision model's "chance of paying 30+ days late" (decisioning/v2_score.late_risk),
    the exact score a quote with the same buyer, seller, amount and due date gets. It moves a little
    with the amount and the due date, so it always carries a `scope` sentence saying what it is for.
  - late_days: the buyer's average days late over the last 90 days, payments to all suppliers
    (decisioning/pricing.late_days). The quote's rate, the Buyers page and OTO all use this figure.
The relationship statistics (on-time share, invoices, overdue) cover only this seller's invoices with
the customer and are labelled that way. The financing options run the decision model's rules,
`app.decisioning.service.quote` then `v2_score.decide`, as a preview for several amounts, exactly as a
real quote would call them. Nothing is reserved or stored.
The advice text is rule-based so it can always be traced to the numbers. It is guidance for the user,
not the bank's decision: a real request still goes through the quote, the bank operator and the rules.
"""
from datetime import date, timedelta
from statistics import median

from app.advisor import evidence
from app.contracts import PaymentRecord, QuoteRequest
from app.core.history import buyer_history
from app.core.store import store
from app.decisioning import pricing, v2_score
from app.decisioning import service as decisioning
from app.shared.money import discount_cents

FRACTIONS = (0.25, 0.5, 0.75, 1.0)
PREVIEW = "ADVISOR-PREVIEW"


def _eur(cents: int) -> str:
    return f"EUR {cents / 100:,.2f}"


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def pct(score: float | None) -> str:
    """The model score as the quote screen writes it: one decimal, e.g. 0.9%."""
    return "not available" if score is None else f"{score * 100:.1f}%"


def _risk(buyer: str, seller: str, number: str, amount: int, due: date, scope: str, bank: bool = False) -> dict:
    r = v2_score.late_risk(buyer, seller, number, amount, due, store.today())
    if not bank:  # the counts of the buyer's overdue invoices with other suppliers: the bank only
        r.pop("overdue_rule", None)
    r["scope"] = scope
    if r["score"] is not None:
        r["text"] = f"{pct(r['score'])} {r['label']} {scope}"
    elif r.get("error") == "MODEL_NOT_INCLUDED":
        r["text"] = "AI late-payment check: not included in this copy. Train it with payoto_ml (see README)"
    else:
        r["text"] = f"{r['label'].capitalize()}: not available {scope}"
    return r


def _late_days_text(late: dict) -> str:
    if late["avg_days_late"] is None:
        return "no payment record"
    over = f"the {late['window']}" if late["window_days"] else late["window"]
    where = "across all suppliers" if late.get("scope") == "payments to all suppliers" else "on your invoices"
    return f"{late['avg_days_late']} days late on average over {over}, {where}"


OWN_SCOPE = "your invoices to this customer"


def late_for(viewer: str, buyer: str, s: dict) -> dict:
    """The days-late figure OTO quotes. The bank: the buyer's payments to all suppliers (the figure the
    quote's rate uses). A business: only its own invoices with this customer (s = evidence.summarize of
    them), because how a buyer pays other suppliers is the bank's to know."""
    if viewer == "bank":
        return pricing.late_days(buyer)
    recent = s.get("recent_avg_days_late")
    return {"avg_days_late": recent if recent is not None else s.get("avg_days_late"),
            "payments": s.get("recent_paid_invoices") if recent is not None else s.get("paid_invoices"),
            "window_days": evidence.RECENT_DAYS if recent is not None else None,
            "window": f"last {evidence.RECENT_DAYS} days" if recent is not None else "all your invoices",
            "scope": OWN_SCOPE}


def _late_all_for(viewer: str, buyer: str, s: dict) -> dict:
    if viewer == "bank":
        return pricing.late_days_all(buyer)
    return {"avg_days_late": s.get("avg_days_late"), "payments": s.get("paid_invoices"), "window_days": None,
            "window": "all your invoices", "scope": OWN_SCOPE}


def _with(viewer: str, seller: str) -> tuple[str, str]:
    """How OTO names the seller's invoices: 'with you' to the seller, 'from <seller>' to the bank."""
    if viewer == "bank":
        return f"from {evidence.name(seller)}", f"of the invoices from {evidence.name(seller)}"
    return "with you", "of your invoices"


def _open_for(seller: str, buyer: str) -> list[dict]:
    return sorted((i for i in open_invoices(seller) if i["buyer_id"] == buyer and i["days_to_due"] > 0),
                  key=lambda i: i["due_date"])


def _match(seller: str, buyer: str, amount: int | None, days: int | None, receivable_id: str | None) -> dict | None:
    """The open invoice the question is about: by receivable id, else by amount (and due date)."""
    rows = _open_for(seller, buyer)
    if receivable_id:
        return next((i for i in rows if i["receivable_id"] == receivable_id), None)
    same = [i for i in rows if i["amount_cents"] == amount]
    return next((i for i in same if i["days_to_due"] == days), same[0] if same else None)


def _scored_as(inv: dict, seller: str) -> tuple[str, str]:
    """(issuer, invoice number) the model scores an open piece with, exactly as its quote does: the
    e-cheque's own seller and number. Looked up here, never shown to a holder that is not the seller."""
    rcv = store.receivables.get(inv.get("receivable_id") or "") or {}
    real = store.invoices.get(rcv.get("invoice_id") or "") or {}
    return real.get("seller_id") or seller, real.get("number") or PREVIEW


def _invoice_scope(inv: dict) -> str:
    what = f"invoice {inv['invoice_number']}" if inv.get("invoice_number") else "your piece"
    return (f"for {what} ({_eur(inv['amount_cents'])}, "
            f"due {_day(date.fromisoformat(inv['due_date']))})")


def assess(seller: str, buyer: str, viewer: str = "seller") -> dict:
    """How this customer has paid this seller, and a 0-100 score built from it.

    viewer "bank" adds the buyer's record with all suppliers; a business sees only its own invoices
    with the customer, plus the late-payment risk figure that prices its own deal."""
    rows = evidence.invoice_rows(seller=seller, buyer=buyer)
    s = evidence.summarize(rows)
    terms = s["typical_terms_days"] or 30
    late = late_for(viewer, buyer, s)
    whole = _late_all_for(viewer, buyer, s)
    with_, of_ = _with(viewer, seller)

    # The late-payment risk for the invoice the seller would finance: its open one with this customer,
    # else a typical invoice (median amount, usual terms) issued today.
    opened = _open_for(seller, buyer)
    if opened:
        inv = opened[0]
        risk = _risk(buyer, *_scored_as(inv, seller), inv["amount_cents"],
                     date.fromisoformat(inv["due_date"]), _invoice_scope(inv), viewer == "bank")
    else:
        typical = int(median([r["amount_cents"] for r in rows])) if rows else 100_000
        risk = _risk(buyer, seller, PREVIEW, typical, store.today() + timedelta(days=terms),
                     f"for a typical {_eur(typical)} invoice on {terms}-day terms issued today", viewer == "bank")
    medium, high = v2_score._limits()

    depth = min(1.0, s["paid_invoices"] / 12)
    overdue = min(1.0, s["overdue_invoices"] / 3)
    if risk["score"] is None:
        risk_points = 27.5  # unknown: half the points, never a free pass
    else:
        risk_points = round(55 * max(0.0, 1 - risk["score"] / high), 1)  # 0 points at the refusal line
    drift = 0.0
    if late["avg_days_late"] is not None and whole["avg_days_late"] is not None:
        drift = min(1.0, max(0.0, late["avg_days_late"] - whole["avg_days_late"]) / 15)
    factors = [
        {"factor": "Late-payment risk (AI model)", "weight": 55, "value": risk["text"], "points": risk_points},
        {"factor": "Length of record", "weight": 20, "value": f"{s['paid_invoices']} paid invoices {with_}",
         "points": round(20 * depth, 1)},
        {"factor": "Overdue right now", "weight": 15,
         "value": f"{s['overdue_invoices']} {of_} overdue ({_eur(s['overdue_cents'])})",
         "points": round(15 * (1 - overdue), 1)},
        {"factor": "Recent trend", "weight": 10,
         "value": f"{late['avg_days_late']} days late on average in the {late['window']} vs {whole['avg_days_late']} "
                  f"over {whole['window']} ({late['scope']})",
         "points": round(10 * (1 - drift), 1)},
    ]
    total = round(sum(f["points"] for f in factors))
    band = "strong" if total >= 75 else "moderate" if total >= 55 else "weak"
    if not rows:
        band, total = "no_history", 0

    out = {
        "seller_id": seller, "seller_name": evidence.name(seller),
        "buyer_id": buyer, "buyer_name": evidence.name(buyer),
        "data_source": "sample payment history",
        "as_of": evidence.as_of().isoformat(),
        "score": total, "band": band, "factors": factors,
        "late_risk": risk,
        "late_model": risk,  # old key, now the same decision-model figure as late_risk
        "late_days": late,
        "relationship": s,
        "relationship_scope": (f"your invoices to this customer" if viewer != "bank" else
                               f"the invoices {with_} to this customer") + f" since {s['first_invoice']}; "
                              f"'recent' = paid in the {evidence.RECENT_DAYS} days to {evidence.as_of().isoformat()}",
        "trend": evidence.monthly(rows),
        "recent_invoices": rows[-8:][::-1],
        "worst_invoices": sorted([r for r in rows if r["paid_date"]], key=lambda r: -r["days_late"])[:3]
                          + [r for r in rows if r["overdue_days"] > 0][:3],
        "programme": programme_status(buyer, viewer),
        "summary": _summary(evidence.name(buyer), s, risk, late, band, with_, of_),
    }
    if viewer == "bank":  # the buyer's record with every supplier: the bank's view only
        out["buyer_with_all_suppliers"] = {"payments": whole["payments"], "avg_days_late": whole["avg_days_late"],
                                           "avg_window": whole["window"], "recent_avg_days_late": late["avg_days_late"],
                                           "recent_window": late["window"], "scope": late["scope"]}
    return out


def programme_status(buyer: str, viewer: str = "bank") -> dict:
    """Is the buyer bank-approved. Its programme status (a suspension, say), the agreed rate and the
    bank's limit are for the bank only."""
    p = store.programme.get(buyer) or {}
    trusted = buyer in store.buyer_limits
    out = {"trusted": trusted, "bank_approved": trusted}
    if viewer == "bank":
        out.update(status=p.get("status", "NONE"), rate_bps=p.get("rate_bps") if trusted else None,
                   limit_cents=store.buyer_limits.get(buyer))
    return out


def _summary(who: str, s: dict, risk: dict, late: dict, band: str, with_: str = "with you",
             of_: str = "of your invoices") -> str:
    if not s["invoices"]:
        return f"No invoices {with_} to {who} on record, so there is nothing to base advice on." if with_ != "with you" \
            else f"No invoices with {who} on record, so there is nothing to base advice on."
    bits = [f"{who}: {s['invoices']} invoices {with_} over {s['months_trading']} months, "
            f"{(s['on_time_share'] or 0):.0%} of them paid on time",
            f"{_late_days_text(late)}"]
    if s["overdue_invoices"]:
        bits.append(f"{s['overdue_invoices']} {of_} overdue now ({_eur(s['overdue_cents'])})")
    bits.append(f"{risk['text']}; relationship looks {band}")
    return "; ".join(bits) + "."


def _exposure(buyer: str) -> int:
    from app.core import service as core
    e = core.buyer_exposure(buyer)
    return e["funded_cents"] + e["reserved_cents"]


def options(seller: str, buyer: str, amount_cents: int, days_to_due: int, viewer: str = "seller",
            receivable_id: str | None = None) -> dict:
    """Wait, or get paid early on part or all of an invoice: each option scored by the decision model."""
    days_to_due = max(0, int(days_to_due))
    inv = _match(seller, buyer, amount_cents, days_to_due, receivable_id)
    if inv and receivable_id:
        days_to_due = inv["days_to_due"]
    issuer, number = _scored_as(inv, seller) if inv else (seller, PREVIEW)
    rows = evidence.invoice_rows(seller=seller, buyer=buyer)
    s = evidence.summarize(rows)
    due = store.today() + timedelta(days=days_to_due)
    scope = _invoice_scope(inv) if inv and inv["amount_cents"] == amount_cents and inv["days_to_due"] == days_to_due \
        else f"for this {_eur(amount_cents)} invoice due {_day(due)}"
    risk = _risk(buyer, issuer, number, amount_cents, due, scope, viewer == "bank")
    bank_view = viewer == "bank"
    late = late_for("bank" if bank_view else "seller", buyer, s)
    expected_delay = late["avg_days_late"] or 0
    prog = programme_status(buyer, "bank")  # used for the preview; trimmed for a business below

    opts = [{"option": "Wait for the due date", "amount_cents": amount_cents, "fee_cents": 0,
             # cash_on is the due date itself: the day the money is owed. A typical delay is said apart.
             "proceeds_cents": amount_cents, "cash_on": due.isoformat(),
             "expected_cash_on": (due + timedelta(days=round(expected_delay))).isoformat(),
             "verdict": "AVAILABLE",
             "note": f"No fee. Due on {_day(due)}. The customer pays {_late_days_text(late)}"
                     + (f", so the money may come about {expected_delay} days after the due date"
                        if round(expected_delay) >= 1 else ", so expect it on the due date")
                     + f"; {risk['text']}."}]

    if prog["trusted"]:
        history = [PaymentRecord(**r) for r in (store.buyer_history.get(buyer) or buyer_history(buyer))]
        exposure = _exposure(buyer)
        for f in FRACTIONS:
            face = int(round(amount_cents * f))
            # Same chain as core.service.create_quote: the rules and price, then the team's v2 late-payment
            # model and overdue rule, which may raise the price, ask for review or refuse.
            d = decisioning.quote(QuoteRequest(
                receivable_id=(inv or {}).get("receivable_id") or "advisor-preview", buyer_id=buyer,
                holder_id=seller, face_cents=face,
                days_to_maturity=days_to_due, buyer_limit_cents=prog["limit_cents"], buyer_exposure_cents=exposure,
                buyer_history=history, buyer_rate_bps=prog["rate_bps"]))
            ev: dict = {}
            v2_score.annotate(ev, buyer, issuer, number, face, due, store.today())
            d = v2_score.decide(d, ev, face, days_to_due)
            ml = ev.get("lateness_model") or {}
            offered = d.verdict == "ELIGIBLE"  # a review or refusal has no price: never show "fee 0"
            opt = {"option": f"Get paid today for {int(f * 100)}%", "amount_cents": face,
                   "fee_cents": d.discount_cents if offered else None,
                   "proceeds_cents": face - d.discount_cents if offered else None,
                   "rate_bps": d.rate_bps, "cash_on": store.today().isoformat(), "verdict": d.verdict,
                   "reason_codes": d.reason_codes, "note": "; ".join(d.reasons),
                   "v2_model": {k: ml.get(k) for k in ("score", "risk", "decided", "error") if k in ml}}
            if bank_view:  # the buyer's overdue invoices with other suppliers: the bank's to know
                opt["overdue_rule"] = ev.get("overdue_rule")
            opts.append(opt)
    else:
        opts.append({"option": "Get paid today (bank)", "amount_cents": amount_cents, "verdict": "NOT_AVAILABLE",
                     "fee_cents": None, "proceeds_cents": None,
                     "note": f"{evidence.name(buyer)} is not a trusted programme member, so the bank does not pay early. "
                             "You can still pass a piece of the e-cheque to pay your own supplier."})

    # What a late payment would cost the bank at the agreed rate, against the fee it earns.
    rate = prog["rate_bps"] or 500
    late_cost = discount_cents(amount_cents, rate, round(expected_delay)) if expected_delay else 0
    fee_full = discount_cents(amount_cents, rate, days_to_due)
    priced = [o for o in opts if o.get("verdict") == "ELIGIBLE"]
    if priced and priced[-1]["amount_cents"] == amount_cents:
        fee_full = priced[-1]["fee_cents"]  # the decision model's price, including any v2 surcharge
    advice = _advice(viewer, buyer, prog, opts, risk, late, s, fee_full, late_cost)
    return {"seller_id": seller, "buyer_id": buyer, "buyer_name": evidence.name(buyer), "amount_cents": amount_cents,
            "days_to_due": days_to_due, "due_date": due.isoformat(),
            "programme": prog if bank_view else programme_status(buyer, "seller"),
            "invoice": inv,
            "late_risk": risk,
            "late_score_for_this_invoice": risk,  # old key, now the same decision-model figure as late_risk
            "late_days": late,
            "relationship": {k: s[k] for k in ("invoices", "paid_invoices", "on_time_share", "avg_days_late",
                                               "recent_avg_days_late", "earlier_avg_days_late", "overdue_invoices",
                                               "overdue_cents", "max_overdue_days")},
            "expected_delay_days": expected_delay, "options": opts, "advice": advice, "viewer": viewer,
            **({"bank_fee_full_cents": fee_full, "bank_late_cost_cents": late_cost} if bank_view else {}),
            "basis": "decisioning.service.quote (financing rules + price), then decisioning.v2_score (the team's "
                     "late-payment model and overdue rule). late_risk is the score a quote for the same amount and due "
                     "date gets; late_days is the figure the quote's rate uses. Assistant guidance only, not a bank "
                     "decision."}


def _advice(viewer, buyer, prog, opts, risk, late, s, fee_full, late_cost) -> dict:
    who = evidence.name(buyer)
    eligible = [o for o in opts if o.get("verdict") == "ELIGIBLE"]
    delay = late["avg_days_late"] or 0
    medium = risk.get("medium_at") or v2_score._limits()[0]
    no_ai = risk["score"] is None and risk.get("error") != "MODEL_NOT_INCLUDED"
    risky = (no_ai or (risk["score"] is not None and risk["score"] >= medium)) or delay > 7 or s["overdue_invoices"] > 0
    chance = risk["text"]
    days = _late_days_text(late)
    if viewer == "bank":
        if not prog["trusted"]:
            return {"pick": "Not in programme", "why": f"{who} is not a trusted member, so the bank has no early payment to make."}
        if not eligible:
            return {"pick": "Refuse or review", "why": "The financing rules did not pass: " + (opts[-1].get("note") or "")}
        covered = fee_full >= late_cost
        return {"pick": "Worth financing" if covered and not risky else "Finance with care",
                "why": f"Fee on the full amount {_eur(fee_full)} vs about {_eur(late_cost)} of extra waiting if {who} "
                       f"pays {delay} days late, as it does now ({days}). {chance[0].upper() + chance[1:]}."}
    if not prog["trusted"]:
        if risky:
            return {"pick": "Be careful giving more credit",
                    "why": f"{who} pays {days}, {chance}, and there is no bank option. Consider shorter terms, "
                           "a deposit, or chasing overdue invoices first."}
        return {"pick": "Wait, or pay your supplier with a piece",
                "why": f"{who} pays reliably ({days}; {chance}), so waiting is low risk."}
    if not eligible:
        return {"pick": "Wait", "why": "The bank's rules would not pay this early: " + (opts[-1].get("note") or "")}
    full = eligible[-1]
    if risky:
        return {"pick": full["option"],
                "why": f"{who} pays {days}; {chance}. Getting paid today costs {_eur(full['fee_cents'])} and the "
                       "bank, not you, carries the wait."}
    half = next((o for o in eligible if o["option"].endswith("50%")), full)
    return {"pick": "Wait, or take only what you need",
            "why": f"{who} pays on time ({days}; {chance}), so waiting costs little. If you need cash, "
                   f"50% today costs {_eur(half['fee_cents'])}, all of it {_eur(full['fee_cents'])}."}


def open_invoices(org: str) -> list[dict]:
    """Open e-cheque pieces this company holds in the PAYOTO ledger right now (the live demo state)."""
    out = []
    for p in store.positions.values():
        if p["holder"] != org or p["status"] != "ACTIVE":
            continue
        r = store.receivables.get(p["receivable_id"]) or {}
        if r.get("status") != "OPEN":
            continue
        inv = store.invoices.get(r.get("invoice_id")) or {}
        out.append({"receivable_id": r["id"], "invoice_number": inv.get("number") if inv.get("seller_id") == org else None,
                    "seller_id": inv.get("seller_id") if inv.get("seller_id") == org else None,
                    "buyer_id": r["buyer_id"],
                    "buyer_name": evidence.name(r["buyer_id"]), "amount_cents": p["amount_cents"] - p["reserved_cents"],
                    "due_date": r["due_date"], "days_to_due": (date.fromisoformat(r["due_date"]) - store.today()).days})
    return out


def _org_name(org_id: str) -> str:
    return evidence.companies().get(org_id) or store.orgs.get(org_id, {}).get("name", org_id)


def my_bills(org: str) -> dict:
    """The company's own side as a BUYER: what it has to pay its suppliers (live PAYOTO ledger) and how it
    has paid each supplier before (its own record in the history). Its own data only: it learns whom to
    pay, never who else holds a piece of what it owes."""
    today = store.today()
    due = []
    for inv in store.invoices.values():
        if inv["buyer_id"] != org or inv["status"] not in ("ISSUED", "APPROVED"):
            continue
        rcv = store.receivables.get(inv.get("receivable_id") or "") or {}
        if inv["status"] == "APPROVED" and rcv.get("status") not in ("OPEN", "DEFAULTED"):
            continue
        open_cents = rcv["face_cents"] if rcv else inv["amount_cents"]
        if open_cents <= 0:
            continue
        due_day = date.fromisoformat(inv["due_date"])
        status = ("waiting for your approval" if inv["status"] == "ISSUED" else
                  "marked as not paid" if rcv.get("status") == "DEFAULTED" else
                  "overdue" if due_day < today else "to pay")
        due.append({"invoice_number": inv["number"], "supplier_id": inv["seller_id"],
                    "supplier_name": _org_name(inv["seller_id"]), "amount_cents": open_cents,
                    "due_date": inv["due_date"], "days_to_due": (due_day - today).days, "status": status,
                    "pay_to": "Bank of Cyprus" if rcv.get("bank_backed") else "the holders of the e-cheque directly"})
    due.sort(key=lambda r: (r["due_date"], r["invoice_number"]))
    by_seller: dict[str, list[dict]] = {}
    for r in evidence.invoice_rows(buyer=org):
        by_seller.setdefault(r["seller_id"], []).append(r)
    suppliers = []
    for seller, rows in by_seller.items():
        s = evidence.summarize(rows)
        suppliers.append({"supplier_id": seller, "supplier_name": _org_name(seller),
                          **{k: s[k] for k in ("invoices", "billed_cents", "on_time_share", "avg_days_late",
                                               "recent_avg_days_late", "open_cents", "overdue_invoices",
                                               "overdue_cents")}})
    suppliers.sort(key=lambda r: -r["billed_cents"])
    return {"org_id": org, "org_name": store.orgs.get(org, {}).get("name", org), "to_pay": due,
            "to_pay_cents": sum(r["amount_cents"] for r in due if r["status"] != "waiting for your approval"),
            "suppliers": suppliers,
            "scope": "your own invoices from your suppliers (live) and how you paid them (sample payment history)"}


def suppliers_of(org: str) -> dict[str, str]:
    """Companies that invoiced this company (live or in the history): id -> name."""
    ids = {r["seller_id"] for r in evidence.invoice_rows(buyer=org)}
    ids |= {i["seller_id"] for i in store.invoices.values() if i["buyer_id"] == org}
    return {i: _org_name(i) for i in ids if i != org}
