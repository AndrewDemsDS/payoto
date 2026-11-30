"""Checkpoint a bank intent before submission and reconcile retries by reference."""

from uuid import uuid4

from app.adapters import boc
from app.core import persist
from app.core.store import store
from app.shared import outbound
from app.shared.errors import AppError, conflict


def checkpoint() -> None:
    if boc.mode() != "mock":
        if not persist.enabled():
            raise conflict("PERSISTENCE_REQUIRED", "Configure PAYOTO_STATE_FILE before sending sandbox payments")
        persist.save(store)


def complete(owner: dict, field: str, payer: str, payouts: list[tuple[str, int]]) -> dict:
    attempt = owner.get(field)
    if attempt is None:
        # Keep the reference within the adapter's filename limit.
        reference = "P" + uuid4().hex[:15].upper()
        attempt = {"reference": reference}
        owner[field] = attempt
        try:
            checkpoint()
        except Exception:
            owner.pop(field)
            raise
        try:
            result = boc.pay(payer, payouts, reference)
        except AppError as e:
            if outbound.not_sent(e):
                # Nothing reached the bank: forget this attempt, so the next try starts fresh.
                owner.pop(field, None)
                checkpoint()
            raise
    else:
        result = attempt.get("result", {})
        if result.get("status") != "RJCT" and not (result.get("status") == "CPLT" and result.get("ref")):
            try:
                observed = boc.group_payment_status(attempt["reference"])
            except AppError:
                raise AppError(409, "BANK_PAYMENT_UNCONFIRMED",
                               "Bank payment requires reconciliation before retrying",
                               {"submission_reference": attempt["reference"]}) from None
            # Keep the reference the bank gave when the payment was made (it is what Jinius records);
            # a later lookup may name the same payment with a different identifier.
            result = {**result, **{key: value for key, value in observed.items() if value and not (key == "ref" and result.get("ref"))}}
    attempt["result"] = result
    checkpoint()
    status = result.get("status")
    if status == "RJCT":
        # The bank refused: nothing moved. Forget the attempt so the lock clears and a retry starts fresh.
        owner.pop(field, None)
        checkpoint()
        raise conflict("BANK_PAYMENT_REJECTED", "Bank rejected this payment")
    if status != "CPLT" or not result.get("ref"):
        raise AppError(409, "BANK_PAYMENT_UNCONFIRMED",
                       "Bank payment requires reconciliation before continuing",
                       {"submission_reference": attempt["reference"], "bank_status": status or "UNKNOWN"})
    return result
