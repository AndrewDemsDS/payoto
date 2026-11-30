"""The bank's switch for automatic debt circles, and the live demo where one approval clears them."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, CITY = "biz_bakery", "biz_mill", "biz_city"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def auto_on(monkeypatch):
    monkeypatch.setenv("PAYOTO_AUTO_CLEARING", "on")
    store.reset()
    yield
    store.reset()


def bill(seller, buyer, cents):
    due = (date.today() + timedelta(days=30)).isoformat()
    inv = call("POST", "/invoices", seller, {"number": f"S-{len(store.invoices)}", "buyer_id": buyer,
                                            "amount_cents": cents, "due_date": due}).json()
    return call("POST", f"/invoices/{inv['id']}/approve", buyer).json()


def test_auto_run_is_marked_and_names_the_closing_bill():
    bill(MILL, BAKERY, 300_000)
    bill(CITY, MILL, 150_000)
    closing = bill(BAKERY, CITY, 200_000)
    done = [e["payload"] for e in store.events if e["type"] == "clearing.done"]
    assert len(done) == 1 and done[0]["auto"] is True and done[0]["trigger_invoice"] == closing["number"]


def test_switch_off_leaves_the_circle_for_the_button_and_on_clears_it():
    r = call("POST", "/bank/clearing/auto", "bank", {"enabled": False})
    assert r.status_code == 200 and r.json()["auto"] is False
    bill(MILL, BAKERY, 300_000)
    bill(CITY, MILL, 150_000)
    bill(BAKERY, CITY, 200_000)
    preview = call("GET", "/bank/clearing", "bank").json()
    assert preview["auto"] is False and preview["total_cleared_cents"] == 450_000
    r = call("POST", "/bank/clearing/auto", "bank", {"enabled": True}).json()
    assert r["auto"] is True and r["cleared"]["total_cleared_cents"] == 450_000 and r["circles"] == []


def test_only_the_bank_operator_flips_the_switch():
    assert call("POST", "/bank/clearing/auto", BAKERY, {"enabled": False}).status_code == 403


def test_circle_auto_scenario_waits_for_the_farm_then_clears_both_circles():
    r = call("POST", "/demo/scenario/circle-auto", "bank")
    assert r.status_code == 200, r.json()
    assert not any(e["type"] == "clearing.done" for e in store.events)  # set-up never clears
    bread = next(b for b in r.json()["bills"] if b["status"] == "ISSUED")
    assert call("POST", f"/invoices/{bread['invoice_id']}/approve", "biz_farmer").status_code == 200
    done = [e["payload"] for e in store.events if e["type"] == "clearing.done"]
    assert sum(d["amount_cents"] * len(d["bills"]) for d in done) == 562_000   # 6,895 -> 1,275, no cash
    assert all(d["auto"] and d["trigger_invoice"] == bread["number"] for d in done)
