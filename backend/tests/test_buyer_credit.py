"""The buyer asks Bank of Cyprus for more time or a loan; on approval nobody small waits for the buyer."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
MARKET, BAKERY, MILL = "biz_market", "biz_bakery", "biz_mill"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def funded_at_due_date():
    """The hero e-cheque approved: Eleni holds all EUR 8,000 of it."""
    store.reset()
    assert call("POST", "/demo/scenario/approved", "bank").status_code == 200
    yield
    store.reset()


def hero():
    return next(r for r in store.receivables.values() if r["buyer_id"] == MARKET)


def go_to(d):
    assert call("POST", "/demo/clock", "bank", {"today": d.isoformat()}).status_code == 200


def holds(org, rid):
    return sum(p["amount_cents"] for p in store.positions.values()
               if p["receivable_id"] == rid and p["holder"] == org and p["status"] == "ACTIVE")


def test_too_early_to_ask():
    o = call("GET", f"/receivables/{hero()['id']}/buyer-credit", MARKET).json()
    assert o["allowed"] is False and "7 days" in o["why_not"]
    r = call("POST", f"/receivables/{hero()['id']}/buyer-credit", MARKET, {"kind": "time", "days": 30})
    assert r.json()["error"]["code"] == "TOO_EARLY"


def test_more_time_pays_the_supplier_now_and_moves_the_due_date():
    rcv = hero()
    due = date.fromisoformat(rcv["due_date"])
    go_to(due - timedelta(days=2))
    o = call("GET", f"/receivables/{rcv['id']}/buyer-credit", MARKET).json()
    assert o["allowed"] and [t["days"] for t in o["time"]] == [14, 30]
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "time", "days": 30}).json()
    assert req["status"] == "REQUESTED" and req["fee_cents"] > 0 and "assessment" not in req
    assert call("GET", "/bank/credit-requests", "bank").json()[0]["assessment"]["view"]
    assert call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "loan", "months": 6}).status_code == 409
    assert call("POST", f"/bank/credit-requests/{req['id']}/approve", BAKERY).status_code == 403

    ok = call("POST", f"/bank/credit-requests/{req['id']}/approve", "bank").json()
    assert ok["status"] == "APPROVED"
    assert ok["paid_now"] == [{"holder_id": BAKERY, "name": "Eleni's Bakery", "amount_cents": 800_000}]
    assert holds(BAKERY, rcv["id"]) == 0 and holds("bank", rcv["id"]) == 800_000
    assert rcv["due_date"] == (due + timedelta(days=30)).isoformat() and rcv["original_due_date"] == due.isoformat()
    # The buyer pays the bank on the new date.
    go_to(due + timedelta(days=30))
    r = call("POST", "/settlements", MARKET, {"receivable_id": rcv["id"], "amount_cents": 800_000})
    assert r.status_code in (200, 201), r.json()
    seen = [e["type"] for e in call("GET", "/events?after=0", BAKERY).json()]
    assert "credit.approved" in seen   # Eleni is told she was paid


def test_loan_pays_it_off_today_with_a_schedule():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]) + timedelta(days=3))
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "loan", "months": 6}).json()
    assert req["monthly_cents"] * 6 > 800_000
    ok = call("POST", f"/bank/credit-requests/{req['id']}/approve", "bank").json()
    assert ok["status"] == "APPROVED" and ok["reference"].startswith("PAYOTO-LOAN-") and len(ok["schedule"]) == 6
    assert rcv["status"] == "SETTLED" and store.invoices[rcv["invoice_id"]]["status"] == "PAID"
    assert ok["paid_now"][0]["amount_cents"] == 800_000


def test_decline_leaves_everything_as_it_was():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]))
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "time", "days": 14}).json()
    r = call("POST", f"/bank/credit-requests/{req['id']}/decline", "bank", {"reason": "Pay on time"}).json()
    assert r["status"] == "DECLINED" and holds(BAKERY, rcv["id"]) == 800_000


def test_only_the_buyer_asks():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]))
    assert call("POST", f"/receivables/{rcv['id']}/buyer-credit", BAKERY, {"kind": "time", "days": 14}).status_code == 403


def test_credit_events_and_earlier_circles_stay_confidential():
    """Who else was paid when the bank gave the buyer time is for the bank and that holder only, and a
    company sees only its own bills in the earlier debt circles."""
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]) - timedelta(days=2))
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "time", "days": 30}).json()
    call("POST", f"/bank/credit-requests/{req['id']}/approve", "bank")
    ev = lambda who: [e for e in call("GET", "/events?after=0", who).json() if e["type"].startswith("credit.")]
    market = ev(MARKET)
    assert market and all("paid_now" not in e["payload"] for e in market)
    eleni = [e for e in ev(BAKERY) if e["type"] == "credit.approved"]
    assert eleni and all(x["holder_id"] == BAKERY for e in eleni for x in e["payload"]["paid_now"])
    assert ev(MILL) == [] and ev("biz_farmer") == []
    for org in (BAKERY, MILL, "biz_farmer", "biz_hotel"):
        for c in call("GET", "/circles/earlier", org).json():
            assert all(org in (b["debtor_id"], b["creditor_id"]) for b in c["bills"])
    bank_all = call("GET", "/circles/earlier", "bank").json()
    assert any(len(c["bills"]) >= 3 for c in bank_all)
