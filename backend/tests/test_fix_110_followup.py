from decimal import Decimal

from app.core import buyer_credit, notifications
from app.core.store import store


def test_fee_rounds_half_up_not_bankers():
    # 1 cent * 5000 bps * 10 days / 365 is not a tie; use face 100 at 5000 bps * 365/365 = 50.0.
    # Tie case: face 1_000, 5_000 bps, 1 day -> 1000*0.5/365 = 1.37; pick an exact tie instead:
    # face 5, 10_000 bps, 365 days -> 5.0; face 5, 5_000 bps, 365 days -> 2.5 (banker's 2, half-up 3).
    assert round(5 * 5_000 / 10_000 * 365 / 365) == 2
    assert buyer_credit._fee(5, 5_000, 365) == 3
    assert buyer_credit._fee(7, 5_000, 365) == 4  # 3.5, both agree
    assert isinstance(buyer_credit._fee(5, 5_000, 365), int)


def test_monthly_zero_rate_half_up_and_int():
    # 5 cents over 2 months at 0%: 2.5 per month, banker's gives 2, half-up gives 3.
    assert round(5 / 2) == 2
    assert buyer_credit._monthly(5, 0, 2) == 3
    assert isinstance(buyer_credit._monthly(100_000, 600, 6), int)
    assert buyer_credit._cents(Decimal("0.5")) == 1


def test_bell_notes_for_failed_payment_and_expired_offer():
    store.reset()
    buyer, a, b = "biz_market", "biz_bakery", "biz_mill"
    store.emit("settlement.failed", receivable_id="rcv_x", buyer_id=buyer, amount_cents=123_456, reason="BANK_PAYMENT_REJECTED", message="m")
    store.emit("assignment.expired", assignment_id="asg_x", receivable_id="rcv_x", from_id=a, to_id=b, amount_cents=50_000, payable_ref=None)
    n = notifications.for_org(buyer)
    assert n[0]["text"] == "Your payment of €1,234.56 to Bank of Cyprus was rejected by the bank. Nothing was paid. Try again."
    assert "expired: the e-cheque was paid or closed first." in notifications.for_org(a)[0]["text"]
    assert "expired: the e-cheque was paid or closed first." in notifications.for_org(b)[0]["text"]
    assert not notifications.for_org("biz_hotel")
