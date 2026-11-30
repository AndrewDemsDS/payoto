"""What PAYOTO did for small businesses, for the bank dashboard panel. Read-only, from saved state."""
from collections import Counter

from app.core.store import store
from app.programme.service import grade


def summary() -> dict:
    funded = [q for q in store.quotes.values() if q.get("status") == "FUNDED"]
    by_buyer = Counter()
    for q in funded:
        rcv = store.receivables.get(q["receivable_id"]) or {}
        by_buyer[rcv.get("buyer_id")] += q.get("face_cents", 0)
    top = by_buyer.most_common(1)[0][0] if by_buyer else None
    done = [e["payload"] for e in store.events if e.get("type") == "clearing.done"]
    cleared = sum(p.get("debt_removed_cents", p.get("amount_cents", 0) * len(p.get("bills") or [])) for p in done)
    netted = sum(p.get("netted_cents", p.get("amount_cents", 0)) for p in done)
    return {
        "paid_early_cents": sum(q.get("proceeds_cents", 0) for q in funded),
        # Same figures and names as GET /bank/overview: cash the bank paid, face value it bought.
        "cash_paid_out_cents": sum(q.get("proceeds_cents", 0) for q in funded),
        "face_bought_cents": sum(q.get("face_cents", 0) for q in funded),
        "payments": len(funded),
        "businesses": len({q["holder_id"] for q in funded}),
        "days_avoided": sum(max(0, q.get("days", 0)) for q in funded),
        "bank_earned_cents": sum(q.get("discount_cents", 0) for q in funded),
        "grade": grade((store.programme.get(top) or {}).get("rate_bps")) if top else None,
        "cleared_cents": cleared,          # old key: same as debt_removed_cents
        "debt_removed_cents": cleared,
        "netted_cents": netted,
    }
