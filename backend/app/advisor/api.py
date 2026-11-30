"""Advisor routes under /api/v1/advisor. Read-only: none of them changes the ledger."""
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.advisor import chat as chatbot
from app.advisor import evidence, scoring
from app.core.api import principal
from app.core.store import store
from app.shared.auth import Principal
from app.shared.errors import AppError

router = APIRouter(prefix="/api/v1/advisor", tags=["Advisor"])


def _seller_for(user: Principal, seller_id: str | None) -> str:
    """A company sees only its own customers; the bank may pick any seller."""
    if user.org_id == "bank":
        return seller_id or "biz_bakery"
    if seller_id and seller_id != user.org_id:
        raise AppError(403, "FORBIDDEN", "You can only see your own customers")
    return user.org_id


def _view(user: Principal) -> str:
    """'bank' sees the buyer's record with every supplier; 'seller' only its own invoices."""
    return "bank" if store.orgs.get(user.org_id, {}).get("kind") == "bank" else "seller"


def _known_buyer(seller: str, buyer_id: str) -> None:
    if buyer_id not in {c["buyer_id"] for c in evidence.relationships(seller)}:
        raise AppError(404, "NOT_FOUND", "No invoices with that customer")


CHAT_LIMIT = 20          # requests per user per window
CHAT_WINDOW = 60.0       # seconds
ARG_MAX = 200            # characters kept of any text value in used[].args
_chat_calls: dict[str, deque] = defaultdict(deque)


def _rate_limit(user_id: str, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    q = _chat_calls[user_id]
    while q and q[0] <= now - CHAT_WINDOW:
        q.popleft()
    if len(q) >= CHAT_LIMIT:
        raise AppError(429, "RATE_LIMITED", f"Too many questions. Wait a minute and try again ({CHAT_LIMIT} a minute).")
    q.append(now)


def _cap(value):
    if isinstance(value, str):
        return value[:ARG_MAX]
    if isinstance(value, dict):
        return {str(k)[:ARG_MAX]: _cap(v) for k, v in list(value.items())[:20]}
    if isinstance(value, (list, tuple)):
        return [_cap(v) for v in value[:20]]
    return value


def cap_used(used):
    """Cap text length and size of every args value in used[] / evidence[]."""
    out = []
    for u in used or []:
        u = dict(u)
        if "args" in u:
            u["args"] = _cap(u["args"])
        out.append(u)
    return out


class Message(BaseModel):
    role: str = Field(max_length=20, examples=["user"])
    content: str = Field(max_length=4000, examples=["Should I get paid early on my EUR 8,000 invoice to Fresh Market?"])
    used: list[dict] | None = Field(None, max_length=10, description="Assistant turns only: the tools and args that "
                                    "answer looked up ({tool, args}), so a follow-up keeps the customer and amount")


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=40)
    seller_id: str | None = Field(None, description="Bank only: which seller to advise about")


@router.get("/sellers", summary="Sellers the advisor has history for (bank sees all, a company itself)")
def sellers(user: Principal = Depends(principal)):
    pairs = evidence.all_pairs()
    ids = sorted({p["seller_id"] for p in pairs})
    if user.org_id != "bank":
        ids = [i for i in ids if i == user.org_id]
    return [{"seller_id": i, "seller_name": evidence.name(i)} for i in ids]


@router.get("/customers", summary="My customers with a one-line payment summary and 0-100 score, safest first")
def customers(seller_id: str | None = Query(None), user: Principal = Depends(principal)):
    seller = _seller_for(user, seller_id)
    return chatbot.ranked_customers(seller, _view(user))


@router.get("/assess/{buyer_id}", summary="Payment record and 0-100 score for one customer")
def assess(buyer_id: str, seller_id: str | None = Query(None), user: Principal = Depends(principal)):
    seller = _seller_for(user, seller_id)
    _known_buyer(seller, buyer_id)
    return scoring.assess(seller, buyer_id, _view(user))


class OptionsRequest(BaseModel):
    buyer_id: str = Field(max_length=40)
    amount_cents: int = Field(gt=0, examples=[800000])
    days_to_due: int = Field(ge=0, le=365, examples=[60])
    seller_id: str | None = Field(None, max_length=40)


@router.post("/options", summary="Score wait vs get-paid-today options with the decision model")
def options(body: OptionsRequest, user: Principal = Depends(principal)):
    seller = _seller_for(user, body.seller_id)
    _known_buyer(seller, body.buyer_id)
    return scoring.options(seller, body.buyer_id, body.amount_cents, body.days_to_due,
                           "bank" if store.orgs[user.org_id]["kind"] == "bank" else "seller")


@router.get("/suggestions", summary="Question chips for OTO, for the caller's own role",
            description="A seller gets questions about its customers and early payment; a company that buys gets "
                        "questions about its own upcoming payments to suppliers; a company that does both gets both. "
                        "Only the caller's own counterparties are named.")
def suggestions(user: Principal = Depends(principal)):
    return {"suggestions": chatbot.suggestions(user.org_id)}


@router.post("/chat", summary="Ask the advisor (answers only from past payments and the decision model)")
def chat(body: ChatRequest, user: Principal = Depends(principal)):
    seller = _seller_for(user, body.seller_id)
    _rate_limit(user.user_id)
    messages = [m.model_dump() for m in body.messages]
    for m in messages:
        if m.get("used"):
            m["used"] = cap_used(m["used"])
    out = chatbot.chat(messages, user.org_id, seller)
    if isinstance(out, dict) and out.get("evidence"):
        out = {**out, "evidence": cap_used(out["evidence"])}
    return out


@router.get("/history", summary="Earlier invoices from the company's Jinius history (sample data)",
            description="The company's own past invoices, sent and received, newest first, with how each was paid. "
                        "The bank sees every company. Same history the advisor and the decision model read.")
def history(limit: int = Query(60, ge=1, le=500), user: Principal = Depends(principal)):
    org = user.org_id
    bank = store.orgs.get(org, {}).get("kind") == "bank"
    rows = [r for r in evidence.invoice_rows() if bank or org in (r["seller_id"], r["buyer_id"])]
    rows.sort(key=lambda r: (r["issue_date"], r["number"]), reverse=True)
    return {"as_of": evidence.as_of().isoformat(), "total": len(rows), "invoices": rows[:limit],
            "names": evidence.companies()}
