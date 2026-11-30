"""Financing an e-cheque after its due date (pitch outline 2b): priced for the expected extra wait plus a
late surcharge, with limits; the bank then collects from the buyer when it pays late."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def overdue_hero():
    store.reset()
    assert call("POST", "/demo/scenario/approved", "bank").status_code == 200
    yield
    store.reset()


def hero():
    rcv = next(r for r in store.receivables.values() if r["buyer_id"] == "biz_market")
    return rcv["id"], date.fromisoformat(rcv["due_date"])


def go_to(d):
    assert call("POST", "/demo/clock", "bank", {"today": d.isoformat()}).status_code == 200


def test_overdue_e_cheque_can_be_paid_today_with_a_late_surcharge():
    rid, due = hero()
    before = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 300_000}).json()
    go_to(due + timedelta(days=5))
    q = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 300_000}).json()
    assert q["verdict"] == "ELIGIBLE", q
    assert q["after_due"] is True and q["days_overdue"] == 5 and q["days"] == 30
    assert "AFTER_DUE_DATE" in q["reason_codes"]
    assert q["rate_bps"] >= before["rate_bps"] + 300           # the late surcharge is in the rate
    assert q["discount_cents"] == round(300_000 * q["rate_bps"] / 10_000 * 30 / 365)
    assert q["decision_data"]["pricing"]["after_due_bps"] == 300

    assert call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery").json()["status"] == "RESERVED"
    funded = call("POST", f"/funding/{q['id']}/approve", "bank").json()
    assert funded["status"] == "FUNDED", funded

    # The buyer pays late (the bank allows it) and the bank gets its part.
    assert call("POST", f"/bank/receivables/{rid}/allow-late", "bank").status_code == 200
    r = call("POST", "/settlements", "biz_market", {"receivable_id": rid, "amount_cents": 800_000})
    assert r.status_code in (200, 201), r.json()


def test_too_late_is_refused():
    rid, due = hero()
    go_to(due + timedelta(days=61))
    r = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 100_000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_LATE_TO_FINANCE"


def test_a_quote_made_before_the_due_date_still_expires_at_it():
    rid, due = hero()
    q = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 100_000}).json()
    go_to(due + timedelta(days=1))
    r = call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery")
    assert r.json()["error"]["code"] == "QUOTE_EXPIRED"


def test_not_paid_e_cheque_cannot_be_financed():
    rid, due = hero()
    go_to(due + timedelta(days=5))
    assert call("POST", f"/bank/receivables/{rid}/not-paid", "bank").status_code == 200
    r = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 100_000})
    assert r.status_code == 422
