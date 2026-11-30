"""Routes for the buyer asking Bank of Cyprus for more time or a loan (core/buyer_credit.py)."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core import buyer_credit
from app.core.api import IdemKey, actor, err, once, require_role
from app.shared.auth import Principal
from app.shared.errors import forbidden
from app.core.store import store

router = APIRouter(prefix="/api/v1", tags=["Settlement"])


class CreditAsk(BaseModel):
    kind: Literal["time", "loan"] = Field(description="'time': move the due date; 'loan': a BoC loan pays it now")
    days: int | None = Field(None, description="For 'time': 14 or 30", examples=[30])
    months: int | None = Field(None, description="For 'loan': 3, 6 or 12", examples=[6])


class Decline(BaseModel):
    reason: str = Field("", max_length=300)


@router.get("/receivables/{receivable_id}/buyer-credit", summary="What the buyer can ask the bank for, with prices",
            description="More time (14 or 30 days, a fee) or a Bank of Cyprus loan (3, 6 or 12 monthly instalments). "
                        "From 7 days before the due date to 60 days after. Changes nothing.",
            responses=err(401, 403, 404))
def credit_options(receivable_id: str, who: str = Depends(actor)):
    return buyer_credit.options(who, receivable_id)


@router.post("/receivables/{receivable_id}/buyer-credit", status_code=201,
             summary="Buyer asks the bank for more time or a loan",
             description="The bank decides. When it approves, every small business holding the e-cheque is paid in "
                         "full at once, so nobody waits for the buyer.",
             responses=err(401, 403, 404, 409, 422))
def credit_request(receivable_id: str, body: CreditAsk, who: str = Depends(actor),
                   idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "credit", "who": who, "id": receivable_id, **body.model_dump()},
                lambda: _for_buyer(buyer_credit.request(who, receivable_id, body.kind, body.days, body.months)))


def _for_buyer(req: dict) -> dict:
    """The buyer's copy of its request: the bank's own assessment of the buyer stays with the bank."""
    return {k: v for k, v in req.items() if k != "assessment"}


@router.get("/bank/credit-requests", tags=["Bank"], summary="Buyers asking for more time or a loan",
            responses=err(401, 403))
def credit_list(who: str = Depends(actor)):
    if store.orgs.get(who, {}).get("kind") != "bank":
        raise forbidden("Only the bank")
    return buyer_credit.for_bank()


@router.post("/bank/credit-requests/{request_id}/approve", tags=["Bank"], summary="Approve: pay the holders now",
             description="Pays every other holder in full, then moves the due date (time) or pays the e-cheque off "
                         "with the loan (Jinius: Paid). Needs the bank_operator role.",
             responses=err(401, 403, 404, 409, 422))
def credit_approve(request_id: str, user: Principal = Depends(require_role("bank_operator")),
                   idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "credit_ok", "id": request_id},
                lambda: buyer_credit.approve(user.org_id, request_id))


@router.post("/bank/credit-requests/{request_id}/decline", tags=["Bank"], summary="Decline the request",
             responses=err(401, 403, 404, 422))
def credit_decline(request_id: str, body: Decline, user: Principal = Depends(require_role("bank_operator"))):
    return buyer_credit.decline(user.org_id, request_id, body.reason)
