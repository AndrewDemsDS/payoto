"""When the big buyer does not pay on the due date: the "bounced cheque" case.

Rule (team decision 28 Nov, option A): the bank keeps the loss on the pieces it bought. Small
businesses keep the cash they were paid; nothing is taken back from them, because the bank priced and
carried the big buyer's risk, not theirs. A piece a small business still holds (not sold to the bank)
stays owed by the buyer. The buyer is suspended from the programme, so none of its invoices can be
financed any more, and the late payment goes into its payment history.
"""
from datetime import date

from app.core.store import serialized, store
from app.shared.errors import conflict, invalid, not_found


def _days_late(rcv: dict) -> int:
    return (store.today() - date.fromisoformat(rcv["due_date"])).days


def _ai_late(rcv: dict) -> dict:
    """The late-payment model's score the quotes on this e-cheque saw (the funded one first, else the
    latest), so the bank's overdue card can say "AI predicted x%". None when no quote scored it."""
    quotes = [q for q in store.quotes.values() if q["receivable_id"] == rcv["id"]
              and isinstance(((q.get("decision_data") or {}).get("lateness_model") or {}).get("score"), (int, float))]
    funded = [q for q in quotes if q["status"] == "FUNDED"]
    q = (funded or quotes or [None])[-1]
    ml = ((q or {}).get("decision_data") or {}).get("lateness_model") or {}
    return {"ai_late_score": ml.get("score"), "ai_late_risk": ml.get("risk"),
            "ai_late_label": ml.get("label"), "ai_late_quote_id": q["id"] if q else None,
            "late_risk": {"score": ml.get("score"), "risk": ml.get("risk"), "label": ml.get("label"),
                          "model": ml.get("model"), "quote_id": q["id"] if q else None}}


def _summary(rcv: dict) -> dict:
    held = [p for p in store.positions.values() if p["receivable_id"] == rcv["id"] and p["status"] == "ACTIVE"]
    bank_cents = sum(p["amount_cents"] for p in held if p["holder"] == "bank")
    paid_out = sum(q["proceeds_cents"] for q in store.quotes.values()
                   if q["receivable_id"] == rcv["id"] and q["status"] == "FUNDED")
    return {
        "receivable_id": rcv["id"], "invoice_number": store.invoices[rcv["invoice_id"]]["number"],
        "buyer_id": rcv["buyer_id"], "buyer_name": store.orgs[rcv["buyer_id"]]["name"],
        "face_cents": rcv["face_cents"], "due_date": rcv["due_date"], "days_late": _days_late(rcv),
        "status": rcv["status"], "late_allowed": bool(rcv.get("late_allowed")),
        "bank_owed_cents": bank_cents, "bank_paid_out_cents": paid_out,
        "still_owed_to": [{"holder_id": p["holder"], "name": store.orgs[p["holder"]]["name"],
                           "amount_cents": p["amount_cents"]} for p in held if p["holder"] != "bank"],
        "paid_early": [{"holder_id": q["holder_id"], "name": store.orgs[q["holder_id"]]["name"],
                        "proceeds_cents": q["proceeds_cents"]}
                       for q in store.quotes.values() if q["receivable_id"] == rcv["id"] and q["status"] == "FUNDED"],
        **_ai_late(rcv),
    }


def overdue() -> list[dict]:
    """Promises past their due date and not paid, plus the ones already marked as not paid."""
    # Only promises inside the programme: a bill between two small businesses is settled between them.
    rows = [r for r in store.receivables.values() if r.get("bank_backed") and (
            (r["status"] == "OPEN" and _days_late(r) > 0 and not r.get("settlement_attempt")
             and not r.get("bank_payment")) or r["status"] == "DEFAULTED")]
    return [_summary(r) for r in sorted(rows, key=lambda r: (r["due_date"], r["id"]))]


@serialized
def allow_late_payment(actor: str, receivable_id: str) -> dict:
    """The bank has reviewed an overdue promise and lets the buyer pay it late, in full, once."""
    rcv = store.receivables.get(receivable_id)
    if rcv is None:
        raise not_found("Receivable")
    if rcv["status"] != "OPEN":
        raise invalid("NOT_OPEN", "This promise is already settled or marked as not paid")
    if _days_late(rcv) <= 0:
        raise invalid("NOT_OVERDUE", "The buyer still has until the due date to pay")
    if not rcv.get("late_allowed"):
        rcv["late_allowed"] = True
        rcv["late_allowed_at"] = store.today().isoformat()
        store.emit("settlement.late_allowed", receivable_id=rcv["id"], buyer_id=rcv["buyer_id"],
                   days_late=_days_late(rcv), by=actor)
    return _summary(rcv)


@serialized
def mark_not_paid(actor: str, receivable_id: str) -> dict:
    rcv = store.receivables.get(receivable_id)
    if rcv is None:
        raise not_found("Receivable")
    if rcv["status"] != "OPEN":
        raise invalid("NOT_OPEN", "This promise is already settled or marked as not paid")
    if not rcv.get("bank_backed"):
        # Between two small businesses the bank is not in the middle: the buyer pays its holders directly.
        raise invalid("NOT_BANK_BACKED", "Only a promise from a buyer in the bank's programme can be marked as not paid")
    if _days_late(rcv) <= 0:
        raise invalid("NOT_OVERDUE", "The buyer still has until the due date to pay")
    if rcv.get("settlement_attempt") or rcv.get("bank_payment"):
        raise conflict("SETTLEMENT_IN_PROGRESS", "A payment from the buyer is being reconciled")
    if any(q["receivable_id"] == receivable_id and q["status"] in ("RESERVED", "REVIEW_REQUESTED") and q.get("payout_attempt")
           for q in store.quotes.values()):
        raise conflict("FUNDING_IN_PROGRESS", "Reconcile pending funding first")
    # Nothing new can happen on this promise.
    for q in store.quotes.values():
        if q["receivable_id"] == receivable_id and q["status"] in ("QUOTED", "RESERVED", "REVIEW_REQUESTED"):
            q["status"] = "EXPIRED"
    for a in store.assignments.values():
        if a["receivable_id"] == receivable_id and a["status"] == "PROPOSED":
            a["status"] = "EXPIRED"
    rcv["status"] = "DEFAULTED"
    rcv["defaulted_at"] = store.today().isoformat()
    buyer = rcv["buyer_id"]
    # The buyer is out of the programme: no new promises from it can be financed.
    prog = store.programme.setdefault(buyer, {"status": "NONE"})
    prog.update(status="SUSPENDED", suspended_reason=f"Did not pay invoice {store.invoices[rcv['invoice_id']]['number']}",
                suspended_at=store.today().isoformat())
    store.buyer_limits.pop(buyer, None)
    store.buyer_history.setdefault(buyer, []).append({"amount_cents": rcv["face_cents"], "days_late": _days_late(rcv)})
    out = _summary(rcv)
    store.emit("receivable.defaulted", by=actor, **out)
    return out
