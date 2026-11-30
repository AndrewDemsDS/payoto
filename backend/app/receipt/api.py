"""Receipt routes: deliveries, the NFC tag tap and the buyer's receipt. Rules live in service.py."""
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints

from app.core.api import IdemKey, actor, err, once, require_demo_operator, require_role
from app.receipt import service
from app.shared.net import public_base

router = APIRouter(prefix="/api/v1")

RECEIPT_ERRORS = {
    403: {"description": "WRONG_PARTY: this delivery or tag belongs to another company. The tag is not used up."},
    409: {"description": "TAG_REPLAY: the tag was already used, or the idempotency key was reused"},
}


def _text(max_length: int):
    """Trimmed, non-empty text of at most max_length characters."""
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]


class Line(BaseModel):
    description: _text(120) = Field(examples=["Bread crates"])
    quantity_ordered: int = Field(gt=0, le=100_000, examples=[52])
    unit_price_cents: int = Field(gt=0, le=100_000_000, description="Whole cents per unit, at most EUR 1,000,000",
                                  examples=[16000])


class NewDelivery(BaseModel):
    order_ref: _text(40) = Field(description="The buyer's order number", examples=["PO-2026-118"])
    buyer_id: str = Field(max_length=40, description="A buyer company, not the seller", examples=["biz_market"])
    lines: list[Line] = Field(min_length=1, max_length=50)
    due_days: int = Field(60, ge=1, le=365, description="Invoice due date = receipt day + this many days",
                          examples=[60])
    from_city: _text(60) = Field(examples=["Limassol"])
    to_city: _text(60) = Field(examples=["Nicosia"])


class Receipt(BaseModel):
    tag_ref: str = Field(description="The opaque ref from the tapped tag URL", examples=["q3V9cX1m0bT2yZ8wK4pL6A"])
    accepted: list[int] = Field(min_length=1, description="Accepted quantity per line, in line order",
                                examples=[[50]])


class Activate(BaseModel):
    sticker_id: str | None = Field(None, description="Bind this bank-issued sticker (see GET /stickers). "
                                                     "Leave out for a one-off random tag ref.",
                                   examples=["A2PXWER6"])


class Age(BaseModel):
    minutes: int = Field(gt=0, le=24 * 60, examples=[60])


def _linked(d: dict, request: Request) -> dict:
    """Add tag_link: the full URL to write on the NFC tag, reachable from a phone on the same network."""
    if d.get("tag_url"):
        return {**d, "tag_link": public_base(request) + d["tag_url"]}
    return d


def _errs(*codes: int) -> dict:
    out = err(*[c for c in codes if c not in RECEIPT_ERRORS])
    out.update({c: RECEIPT_ERRORS[c] for c in codes if c in RECEIPT_ERRORS})
    return out


@router.get("/deliveries", tags=["Receipt"], summary="Deliveries I send or receive", responses=err(401))
def list_deliveries(request: Request, who: str = Depends(actor)):
    return [_linked(d, request) for d in service.list_deliveries(who)]


@router.post("/deliveries", status_code=201, tags=["Receipt"], summary="Create a delivery for an order (supplier)",
             description="Records what is on the truck. No tag yet (tag_state UNASSIGNED).",
             responses=err(401, 403, 409, 422))
def create_delivery(body: NewDelivery, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "delivery", "who": who, **body.model_dump()},
                lambda: service.create_delivery(who, body.order_ref, body.buyer_id,
                                                 [ln.model_dump() for ln in body.lines], body.due_days,
                                                 body.from_city, body.to_city))


@router.get("/deliveries/{delivery_id}", tags=["Receipt"], summary="One delivery (supplier, buyer or bank)",
            responses=_errs(401, 403, 404))
def get_delivery(delivery_id: str, request: Request, who: str = Depends(actor)):
    return _linked(service.get_delivery(who, delivery_id), request)


@router.post("/deliveries/{delivery_id}/activate", tags=["Receipt"], summary="Bind an NFC tag (supplier)",
             description="Binds a random, unguessable tag ref and returns tag_url, the path to write on "
                         "the tag: /business/tap/{opaque_ref}, and tag_link, the full URL a phone on the same "
                         "network can open (PAYOTO_PUBLIC_URL if set). The transit clock starts now. "
                         "With a body {\"sticker_id\"}, binds that bank-issued sticker instead: tag_url is "
                         "/t/{sticker_id}. Errors: 404 UNKNOWN_STICKER, 403 WRONG_PARTY (another company's "
                         "sticker), 409 STICKER_IN_USE (on a delivery not yet received).",
             responses={**_errs(401, 404, 409, 422),
                        403: {"description": "WRONG_PARTY: the sticker was issued to another company, "
                                             "or FORBIDDEN: not the supplier"}})
def activate(delivery_id: str, request: Request, body: Activate | None = None, who: str = Depends(actor),
             idempotency_key: str | None = IdemKey):
    sticker_id = body.sticker_id if body else None
    fingerprint = {"op": "activate", "who": who, "id": delivery_id}
    if sticker_id is not None:  # unbound activation keeps its old fingerprint
        fingerprint["sticker_id"] = sticker_id
    return _linked(once(idempotency_key, fingerprint,
                        lambda: service.activate(who, delivery_id, sticker_id)), request)


@router.get("/stickers", tags=["Receipt"], summary="My NFC stickers, free or bound (supplier; bank sees all)",
            description="Bank-issued stickers, written once with tag_link (<base>/t/<sticker_id>) and reused "
                        "for every delivery. FREE: can be bound at activation. BOUND: on a delivery not yet "
                        "received (delivery_id).",
            responses=err(401))
def stickers(request: Request, who: str = Depends(actor)):
    base = public_base(request)
    return [{**s, "tag_link": base + s["tag_url"]} for s in service.list_stickers(who)]


@router.get("/stickers/{sticker_id}", tags=["Receipt"], summary="One of my stickers, to register it (supplier)",
            description="For the sticker's owner: status FREE or BOUND (delivery_id), tag_link, and shippable: "
                        "the owner's deliveries that are CREATED and not activated yet, so a phone that taps a "
                        "free sticker can put it on one (POST /deliveries/{id}/activate with {\"sticker_id\"}). "
                        "Ids are case-insensitive. Any other company gets the same 404 UNKNOWN_STICKER as an "
                        "unknown id. The bank reads the status, with an empty shippable list.",
            responses={**err(401), 404: {"description": "UNKNOWN_STICKER: no such sticker, or not yours"}})
def sticker(sticker_id: str, request: Request, who: str = Depends(actor)):
    s = service.sticker(who, sticker_id)
    return {**s, "tag_link": public_base(request) + s["tag_url"]}


@router.get("/tap/{tag_ref}", tags=["Receipt"], summary="Open a tapped tag (buyer)",
            description="Shows the delivery to the buyer. Read only: the tag is not used up. "
                        "Any other company gets 403 WRONG_PARTY. A sticker that is not on a delivery "
                        "right now gets 404 TAG_NOT_ACTIVE.",
            responses=_errs(401, 403, 404))
def tap(tag_ref: str, who: str = Depends(actor)):
    return service.tap(who, tag_ref)


@router.post("/deliveries/{delivery_id}/receipt", tags=["Receipt"], summary="Confirm what arrived (buyer)",
             description="Uses up the tag. Clean: status RECEIVED, the invoice is issued for the ACCEPTED "
                         "total and a CSV delivery record is attached in Jinius. Flagged (QTY_MISMATCH, "
                         "IMPLAUSIBLE_TRANSIT, AMOUNT_OUTLIER): status REVIEW_REQUIRED and no invoice.",
             responses=_errs(401, 403, 404, 409, 422, 502))
def receipt(delivery_id: str, body: Receipt, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "receipt", "who": who, "id": delivery_id, **body.model_dump()},
                lambda: service.submit_receipt(who, delivery_id, body.tag_ref, body.accepted))


@router.post("/demo/deliveries/{delivery_id}/age", tags=["Demo"], summary="Pretend the truck left earlier",
             description="Demo only. Moves the activation time back so a live tap passes the transit rule. "
                         "In live mode only the bank operator may call it, so nobody else can dodge the rule.",
             responses=err(401, 403, 404, 422))
def age(delivery_id: str, body: Age, _: None = Depends(require_demo_operator),
        __=Depends(require_role("bank_operator"))):
    return service.age_delivery(delivery_id, body.minutes)
