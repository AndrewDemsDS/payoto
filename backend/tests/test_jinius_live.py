"""Live check against the Jinius sandbox. Skipped unless JINIUS_LIVE=1 (needs JINIUS_MODE=sandbox in .env).

Run: JINIUS_LIVE=1 .venv/bin/python -m pytest -q tests/test_jinius_live.py
It creates and approves one real sandbox invoice with a unique PAYOTO- number.
"""
import os
import time
from datetime import date, timedelta

import pytest

from app.adapters import jinius
from app.shared.env import load_env

load_env()

pytestmark = pytest.mark.skipif(os.environ.get("JINIUS_LIVE") != "1", reason="live Jinius call")


def test_issue_and_approve_in_jinius():
    assert jinius.mode() == "sandbox", "set JINIUS_MODE=sandbox in .env"
    number = f"PAYOTO-LIVE-{time.strftime('%Y%m%d-%H%M%S')}"
    due = (date.today() + timedelta(days=60)).isoformat()
    ref = jinius.submit_invoice(number, "biz_bakery", "biz_market", 10_000, due, "Live test, safe to ignore")
    assert ref
    jinius.approve_invoice(ref, "biz_market")
    assert jinius.attach_file(ref, "biz_bakery", "delivery.csv", b"tag,crates\nT1,50\n", "text/csv")
    payment_id = jinius.mark_paid(ref, "biz_market", 10_000)
    assert payment_id
    jinius.accept_payment(ref, "biz_bakery", payment_id)
    assert jinius.get_invoice(ref, "biz_bakery")["status"] == "Paid"


def test_one_step_payment_and_credit_note():
    number = f"PAYOTO-LIVE2-{time.strftime('%Y%m%d-%H%M%S')}"
    due = (date.today() + timedelta(days=30)).isoformat()
    ref = jinius.submit_invoice(number, "biz_bakery", "biz_market", 300, due, "Live test 2, safe to ignore")
    jinius.approve_invoice(ref, "biz_market")
    assert jinius.add_credit_note(ref, "biz_bakery", "biz_market", number + "-CN", 100, "1 crate rejected")
    # A credit note lowers what is owed at once: EUR 3 minus EUR 1 leaves EUR 2.
    jinius.set_as_paid(ref, "biz_bakery", 200, date.today().isoformat())
    assert jinius.get_invoice(ref, "biz_bakery")["status"] == "Paid"
