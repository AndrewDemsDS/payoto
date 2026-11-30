"""Bank decisions on reserved quotes that are not approvals. Lives in the core because it
changes a holder's reservation."""
from app.core.store import serialized, store
from app.shared.errors import conflict, forbidden, invalid, not_found


NO_REASON = {"declined by the bank", "declined"}  # the fixed text the bank screens sent: not a reason


@serialized
def decline_funding(actor: str, quote_id: str, reason: str | None = None) -> dict:
    """The bank says no to a reserved quote: release exactly its reserved cents and mark it DECLINED."""
    if store.orgs[actor]["kind"] != "bank":
        raise forbidden("Only a bank operator declines funding")
    q = store.quotes.get(quote_id)
    if q is None:
        raise not_found("Quote")
    if q["status"] not in ("RESERVED", "REVIEW_REQUESTED"):
        raise invalid("NOT_RESERVED", "Quote is not waiting for approval")
    attempt = q.get("payout_attempt")
    if attempt and attempt.get("result", {}).get("status") != "RJCT":
        raise conflict("FUNDING_IN_PROGRESS", "Reconcile the initiated payout before declining")
    from app.core import service
    if not service.reserved_ok(q, q["receivable_id"], q["holder_id"], q["face_cents"]):
        raise RuntimeError(f"Ledger broken: reservation for {quote_id} not found on the holder's piece")
    service.release(q, q["receivable_id"], q["holder_id"], q["face_cents"])
    q["status"] = "DECLINED"
    reason = (reason or "").strip() or None
    if reason and reason.rstrip(".").casefold() in NO_REASON:
        reason = None
    q["decline_reason"] = reason  # None: no reason given, so a screen leaves the line out
    store.emit("funding.declined", quote_id=q["id"], holder_id=q["holder_id"],
               face_cents=q["face_cents"], reason=reason)
    return q
