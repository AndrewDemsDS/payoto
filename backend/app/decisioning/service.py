"""Deterministic financing policy using the existing quote contract.

Rate: PAYOTO_ANNUAL_RATE_BPS if set (one rate for every buyer), otherwise QuoteRequest.buyer_rate_bps,
which the core works out again on every quote in decisioning/pricing.py (bank base + the buyer's payment
record + the term, never below the rate agreed in the programme), otherwise 500 bps.
"""
import os
from decimal import Decimal

from app.contracts import Decision, QuoteRequest
from app.shared.errors import AppError
from app.shared.money import discount_cents

def quote(req: QuoteRequest) -> Decision:
    if req.days_to_maturity <= 0:
        return Decision(verdict="REJECT", rate_bps=0, discount_cents=0,
                        reason_codes=["INVOICE_MATURED"], reasons=["The invoice is due or overdue."])
    if req.face_cents > req.buyer_limit_cents - req.buyer_exposure_cents:
        return Decision(verdict="REJECT", rate_bps=0, discount_cents=0,
                        reason_codes=["BUYER_LIMIT_EXCEEDED"], reasons=["The amount exceeds the remaining buyer limit."])
    # A server-wide setting wins; otherwise the rate agreed with this buyer; otherwise 5%.
    setting = os.environ.get("PAYOTO_ANNUAL_RATE_BPS") or str(req.buyer_rate_bps or 500)
    if not setting.isascii() or not setting.isdecimal() or len(setting) > 18:
        raise AppError(503, "INVALID_QUOTE_RATE", "Configure an annual rate in whole nonnegative basis points.")
    rate = int(setting)
    discount = discount_cents(req.face_cents, rate, req.days_to_maturity)
    if discount >= req.face_cents:
        return Decision(verdict="REJECT", rate_bps=0, discount_cents=0,
                        reason_codes=["NO_POSITIVE_PROCEEDS"], reasons=["The quoted proceeds must be positive."])
    if not req.buyer_history:
        return Decision(verdict="REVIEW_REQUIRED", rate_bps=0, discount_cents=0,
                        reason_codes=["NO_PAYMENT_HISTORY"], reasons=["No verified full invoice payment history is available."])
    return Decision(
        verdict="ELIGIBLE",
        rate_bps=rate,
        discount_cents=discount,
        reason_codes=["POLICY_CHECKS_PASSED"],
        reasons=[f"The request passed the financing rules at a {Decimal(rate) / 100}% annual rate."],
    )
