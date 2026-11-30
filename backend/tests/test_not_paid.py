"""The buyer does not pay (the "bounced cheque" case), and the trusted-buyer mark."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, MARKET, CITY, BANK = "biz_bakery", "biz_mill", "biz_market", "biz_city", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def funded_story():
    """The hero story up to both businesses funded: the bank holds the whole EUR 8,000."""
    r = call("POST", "/demo/scenario/funded", BANK)
    assert r.status_code == 200, r.json()
    return r.json()["receivable_id"]


def past_due(rcv, days=5):
    due = date.fromisoformat(store.receivables[rcv]["due_date"])
    store.clock = due + timedelta(days=days)


def test_nothing_is_overdue_before_the_due_date():
    rcv = funded_story()
    assert call("GET", "/bank/overdue", BANK).json() == []
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).json()["error"]["code"] == "NOT_OVERDUE"


def test_bank_carries_the_loss_and_suppliers_keep_their_cash():
    rcv = funded_story()
    past_due(rcv)
    rows = call("GET", "/bank/overdue", BANK).json()
    assert [(r["receivable_id"], r["days_late"], r["status"]) for r in rows] == [(rcv, 5, "OPEN")]

    out = call("POST", f"/bank/receivables/{rcv}/not-paid", BANK)
    assert out.status_code == 200, out.json()
    s = out.json()
    assert s["bank_owed_cents"] == 800_000                       # the bank holds every piece
    assert s["bank_paid_out_cents"] == 495_890 + 297_534          # what it paid Eleni and Stonegrind
    assert s["still_owed_to"] == []
    assert {p["name"]: p["proceeds_cents"] for p in s["paid_early"]} == {"Eleni's Bakery": 495_890,
                                                                        "Stonegrind Flour": 297_534}
    assert store.receivables[rcv]["status"] == "DEFAULTED"
    # Nothing is taken back from the small businesses: their funding stays confirmed.
    assert sum(1 for e in store.events if e["type"] == "funding.confirmed") == 2
    # The buyer is suspended: no new promises from it can be financed.
    assert store.programme[MARKET]["status"] == "SUSPENDED" and MARKET not in store.buyer_limits
    assert store.buyer_history[MARKET][-1] == {"amount_cents": 800_000, "days_late": 5}
    assert any(e["type"] == "receivable.defaulted" for e in store.events)
    # The buyer can no longer settle it as a normal payment, and it can't be marked twice.
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).json()["error"]["code"] == "NOT_OPEN"


def test_a_piece_a_supplier_kept_stays_owed_by_the_buyer():
    st = call("POST", "/demo/scenario/approved", BANK).json()
    rcv = st["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    call("POST", f"/funding/{q['id']}/approve", BANK)
    past_due(rcv)
    s = call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).json()
    assert s["bank_owed_cents"] == 500_000
    assert s["still_owed_to"] == [{"holder_id": BAKERY, "name": "Eleni's Bakery", "amount_cents": 300_000}]
    mine = call("GET", "/positions", BAKERY).json()
    assert [(p["amount_cents"], p["receivable_status"]) for p in mine] == [(300_000, "DEFAULTED")]


def test_only_the_bank_operator_marks_not_paid():
    rcv = funded_story()
    past_due(rcv)
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BAKERY).status_code == 403


def test_trusted_buyer_mark():
    orgs = {o["org_id"]: o for o in call("GET", "/orgs", BAKERY).json()}
    assert (orgs[MARKET]["trusted"], orgs[MARKET]["bank_approved"]) == (True, True)
    assert orgs[CITY]["bank_approved"] is False
    # The grade and agreed rate are the bank's internal rating: not for businesses.
    assert "grade" not in orgs[MARKET] and "rate_bps" not in orgs[MARKET]
    bank_view = {o["org_id"]: o for o in call("GET", "/orgs", BANK).json()}
    assert (bank_view[MARKET]["grade"], bank_view[CITY]["grade"]) == ("A", None)
    assert "trusted" not in orgs[BAKERY]   # small businesses are not graded
    rcv = funded_story()
    past_due(rcv)
    call("POST", f"/bank/receivables/{rcv}/not-paid", BANK)
    orgs = {o["org_id"]: o for o in call("GET", "/orgs", BAKERY).json()}
    assert orgs[MARKET]["bank_approved"] is False and "programme_status" not in orgs[MARKET]  # the bank's to know
    bank_view = {o["org_id"]: o for o in call("GET", "/orgs", BANK).json()}
    assert bank_view[MARKET]["programme_status"] == "SUSPENDED"
