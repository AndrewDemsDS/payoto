"""Bank (Nexus) read models and the decline action."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MARKET, CITY, MILL, BANK = "biz_bakery", "biz_market", "biz_city", "biz_mill", "bank"


def call(method, path, who, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def reserved_quote(amount=500_000):
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = call("POST", "/invoices", BAKERY,
               {"number": "PAYOTO-1", "buyer_id": MARKET, "amount_cents": 800_000, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", MARKET).json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": amount}).json()
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).status_code == 200
    return rcv, q


def test_queue_shows_reserved_quote():
    rcv, q = reserved_quote()
    queue = call("GET", "/bank/funding-queue", BANK).json()
    assert len(queue) == 1
    row = queue[0]
    assert (row["quote_id"], row["holder_id"], row["buyer_id"]) == (q["id"], BAKERY, MARKET)
    assert (row["face_cents"], row["proceeds_cents"]) == (500_000, 495_890)
    assert row["days_to_due"] == 60 and row["verdict"] == q["verdict"]


def test_decline_releases_reservation():
    rcv, q = reserved_quote(800_000)
    assert call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 100}).status_code == 422
    r = call("POST", f"/bank/funding/{q['id']}/decline", BANK, {"reason": "too late"}, key="d1")
    assert r.status_code == 200 and r.json()["status"] == "DECLINED"
    piece = call("GET", f"/receivables/{rcv}/positions", BANK).json()[0]
    assert (piece["amount_cents"], piece["reserved_cents"]) == (800_000, 0)
    assert call("GET", "/bank/funding-queue", BANK).json() == []
    assert call("GET", f"/buyers/{MARKET}/exposure", BANK).json()["reserved_cents"] == 0
    assert call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 800_000}).status_code == 201
    # same key, same body: first answer; a second decline without a key is refused
    assert call("POST", f"/bank/funding/{q['id']}/decline", BANK, {"reason": "too late"}, key="d1").status_code == 200
    assert call("POST", f"/bank/funding/{q['id']}/decline", BANK).json()["error"]["code"] == "NOT_RESERVED"
    assert call("GET", "/events", BANK).json()[-2]["type"] == "funding.declined"


def test_decline_without_body():
    _, q = reserved_quote()
    assert call("POST", f"/bank/funding/{q['id']}/decline", BANK).json()["status"] == "DECLINED"


def test_non_bank_gets_403():
    rcv, q = reserved_quote()
    for path in ["/bank/overview", "/bank/funding-queue", "/bank/claims",
                 f"/bank/receivables/{rcv}", "/bank/counterparties"]:
        assert call("GET", path, BAKERY).status_code == 403, path
    assert call("POST", f"/bank/funding/{q['id']}/decline", BAKERY).status_code == 403
    assert call("GET", "/bank/overview", "nobody").status_code == 401


def test_overview_and_claims_after_funding():
    rcv, q = reserved_quote()
    ov = call("GET", "/bank/overview", BANK).json()
    market = next(b for b in ov["buyers"] if b["buyer_id"] == MARKET)
    assert (market["reserved_cents"], market["outstanding_cents"]) == (500_000, 800_000)
    assert ov["open_receivables"] == 1 and ov["events"] == len(store.events)
    call("POST", f"/funding/{q['id']}/approve", BANK)
    ov = call("GET", "/bank/overview", BANK).json()
    assert (ov["funded_cents"], ov["reserved_cents"]) == (500_000, 0)
    got = {c["holder_id"]: c["amount_cents"] for c in call("GET", "/bank/claims", BANK).json()}
    assert got == {BAKERY: 300_000, BANK: 500_000}
    assert call("GET", f"/bank/claims?buyer_id={CITY}", BANK).json() == []


def test_receivable_detail():
    rcv, q = reserved_quote()
    d = call("GET", f"/bank/receivables/{rcv}", BANK).json()
    assert d["invoice"]["receivable_id"] == rcv and d["settlement"] is None
    assert [x["id"] for x in d["quotes"]] == [q["id"]] and len(d["positions"]) == 1
    assert call("GET", "/bank/receivables/rcv_9999", BANK).status_code == 404


def test_counterparties_history():
    reserved_quote()
    rows = {r["org_id"]: r for r in call("GET", "/bank/counterparties", BANK).json()}
    assert rows[BAKERY]["open_receivables_as_supplier"] == 1
    assert rows[MARKET]["open_receivables_as_buyer"] == 1
    city, market = rows[CITY]["payment_history"], rows[MARKET]["payment_history"]
    assert city["payments"] > 0 and market["recent_payments"] > 0
    assert city["recent_avg_days_late"] > market["recent_avg_days_late"]
    assert "payment_history" not in rows[BAKERY]
