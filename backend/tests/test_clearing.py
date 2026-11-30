"""Debt circles: cancel debts that go round in a circle, with no cash."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import clearing
from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, CITY, MARKET, FARMER = "biz_bakery", "biz_mill", "biz_city", "biz_market", "biz_farmer"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def bill(seller, buyer, cents):
    due = (date.today() + timedelta(days=30)).isoformat()
    inv = call("POST", "/invoices", seller, {"number": f"B-{len(store.invoices)}", "buyer_id": buyer,
                                            "amount_cents": cents, "due_date": due})
    assert inv.status_code == 201, inv.json()
    return call("POST", f"/invoices/{inv.json()['id']}/approve", buyer).json()


def net(org):
    """What the company is owed minus what it owes, on open plain bills."""
    from app.core.service import owed_cents
    bills = [i for i in store.invoices.values() if i["status"] == "APPROVED" and not i.get("receivable_id")]
    return sum(owed_cents(i) for i in bills if i["seller_id"] == org) - sum(owed_cents(i) for i in bills if i["buyer_id"] == org)


def test_three_company_circle_clears_the_smallest_amount():
    flour = bill(MILL, BAKERY, 300_000)     # Eleni owes Stonegrind 3,000
    refuse = bill(CITY, MILL, 150_000)      # Stonegrind owes City Services 1,500
    bread = bill(BAKERY, CITY, 200_000)     # City Services owes Eleni 2,000
    before = {o: net(o) for o in (BAKERY, MILL, CITY)}

    preview = call("GET", "/bank/clearing", "bank").json()
    assert [c["amount_cents"] for c in preview["circles"]] == [150_000]
    assert preview["total_cleared_cents"] == 450_000
    assert store.invoices[flour["id"]].get("cleared_cents", 0) == 0  # preview changes nothing

    r = call("POST", "/bank/clearing", "bank")
    assert r.status_code == 200, r.json()
    inv = store.invoices
    assert (inv[flour["id"]]["status"], inv[flour["id"]]["cleared_cents"]) == ("APPROVED", 150_000)
    assert (inv[refuse["id"]]["status"], inv[refuse["id"]]["cleared_cents"]) == ("PAID", 150_000)
    assert (inv[bread["id"]]["status"], inv[bread["id"]]["cleared_cents"]) == ("APPROVED", 150_000)
    assert {o: net(o) for o in (BAKERY, MILL, CITY)} == before  # nobody gains or loses
    assert any(e["type"] == "clearing.done" for e in store.events)
    assert call("GET", "/bank/clearing", "bank").json()["circles"] == []
    assert call("POST", "/bank/clearing", "bank").json()["error"]["code"] == "NO_CIRCLE"


def test_two_companies_owing_each_other_net_off():
    a = bill(MILL, BAKERY, 300_000)
    b = bill(BAKERY, MILL, 120_000)
    assert call("POST", "/bank/clearing", "bank").status_code == 200
    assert store.invoices[a["id"]]["cleared_cents"] == 120_000
    assert store.invoices[b["id"]]["status"] == "PAID"


def test_several_circles_are_cleared_until_none_is_left():
    bill(MILL, BAKERY, 300_000)
    bill(CITY, MILL, 150_000)
    bill(BAKERY, CITY, 200_000)
    bill(FARMER, MILL, 100_000)   # a second circle through the farmer
    bill(BAKERY, FARMER, 100_000)
    out = call("POST", "/bank/clearing", "bank").json()
    assert len(out["circles"]) == 2
    assert clearing.plan() == []


def test_no_circle_no_change():
    bill(MILL, BAKERY, 300_000)
    bill(CITY, MILL, 150_000)
    assert call("GET", "/bank/clearing", "bank").json()["circles"] == []


def test_promises_stay_out_of_circles():
    # The EUR 8,000 invoice to the supermarket is a promise (a receivable), so it never takes part.
    bill(BAKERY, MARKET, 800_000)
    assert call("GET", "/bank/clearing", "bank").json()["circles"] == []


def test_cleared_amount_lowers_what_a_piece_can_pay():
    flour = bill(MILL, BAKERY, 300_000)
    bill(CITY, MILL, 150_000)
    bill(BAKERY, CITY, 200_000)
    call("POST", "/bank/clearing", "bank")
    from app.core.service import owed_cents
    assert owed_cents(store.invoices[flour["id"]]) == 150_000


def test_only_the_bank_operator_clears():
    assert call("POST", "/bank/clearing", BAKERY).status_code == 403


def test_circle_scenario():
    r = call("POST", "/demo/scenario/circle", "bank")
    assert r.status_code == 200 and len(r.json()["bills"]) == 4
    assert [c["amount_cents"] for c in clearing.plan()] == [146_000, 62_000]
    out = call("POST", "/bank/clearing", "bank").json()
    assert out["total_cleared_cents"] == 146_000 * 3 + 62_000 * 2
    left = {b["number"].split("-")[0]: b["amount_cents"] - b.get("cleared_cents", 0) for b in store.invoices.values()}
    assert left == {"FLOUR": 76_000, "WHEAT": 0, "BREAD": 51_500, "CANTEEN": 0}
