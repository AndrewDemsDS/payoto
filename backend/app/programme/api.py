"""Routes for step 0: big buyers join the programme."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.api import actor
from app.core.store import store
from app.programme import service
from app.shared.errors import AppError

router = APIRouter(prefix="/api/v1/programme", tags=["Programme"])


def bank(who: str = Depends(actor)) -> str:
    if store.orgs[who]["kind"] != "bank":
        raise AppError(403, "FORBIDDEN", "Bank users only")
    return who


class Terms(BaseModel):
    limit_cents: int = Field(ge=1, le=service.MAX_LIMIT_CENTS, examples=[50_000_000])
    rate_bps: int = Field(ge=1, le=service.MAX_RATE_BPS, description="Annual rate in basis points. 850 means 8.50%.",
                          examples=[500])


class Reason(BaseModel):
    reason: str = Field("", description="Leave empty to use the reason worked out from the buyer's payment record",
                        examples=[""])


class Accept(BaseModel):
    agree: bool = Field(description="The buyer ticks that it agrees to the programme terms", examples=[True])


@router.get("/agreement", summary="The programme agreement a buyer accepts")
def agreement():
    return service.agreement()


@router.get("/me", summary="My programme status (buyer)")
def me(who: str = Depends(actor)):
    return service.view(who, for_bank=store.orgs[who]["kind"] == "bank")


@router.post("/apply", summary="Ask to join the programme (buyer)")
def apply(who: str = Depends(actor)):
    return service.apply(who)


@router.post("/accept", summary="Accept the bank's offer and the agreement (buyer)")
def accept(body: Accept, who: str = Depends(actor)):
    return service.accept(who, body.agree)


@router.get("/buyers", summary="Every big buyer, its status, history and suggested terms (bank)")
def buyers(who: str = Depends(bank)):
    return service.all_buyers()


@router.post("/buyers/{buyer_id}/offer", summary="Approve a buyer with a limit and rate (bank operator)")
def offer(buyer_id: str, body: Terms, who: str = Depends(bank)):
    return service.offer(who, buyer_id, body.limit_cents, body.rate_bps)


@router.post("/buyers/{buyer_id}/decline", summary="Decline a buyer (bank operator)")
def decline(buyer_id: str, body: Reason | None = None, who: str = Depends(bank)):
    return service.decline(who, buyer_id, (body.reason if body else ""))
