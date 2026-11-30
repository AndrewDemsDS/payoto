"""The contract between the core and the decision model.

The core calls `decisioning.service.quote(QuoteRequest)` and stores the answer.
The price is the decision model's `discount_cents`. The core never recomputes it.
Change this file only with the agreement of both teams.
"""
from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["ELIGIBLE", "REVIEW_REQUIRED", "REJECT"]


class PaymentRecord(BaseModel):
    """One past invoice the buyer paid. days_late is 0 when paid on time."""
    amount_cents: int
    days_late: int
    # Live model history uses only invoices both due and cleared before assessment.
    known_before_assessment: bool = True


class QuoteRequest(BaseModel):
    receivable_id: str
    buyer_id: str
    holder_id: str
    face_cents: int = Field(gt=0)
    days_to_maturity: int = Field(ge=0)
    buyer_limit_cents: int
    buyer_exposure_cents: int  # what the bank already holds or has reserved for this buyer
    buyer_history: list[PaymentRecord] = []
    holder_trust_score: float | None = None  # 0..1, from the scrutiny module when it exists
    buyer_rate_bps: int | None = None  # the annual rate the bank agreed with this buyer in the programme


class Decision(BaseModel):
    verdict: Verdict
    rate_bps: int
    discount_cents: int
    reason_codes: list[str] = []
    reasons: list[str] = []  # plain words a business owner can read
