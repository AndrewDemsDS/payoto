"""Money movements for the map replay, and the bank's impact summary, built from saved events."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import flows, service
from app.bank import impact
from app.core.store import store
from app.main import app

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")  # the model has its own tests
    store.reset()


def fund(holder, rcv, cents):
    q = call("POST", f"/receivables/{rcv}/quote", holder, {"amount_cents": cents}).json()
    call("POST", f"/quotes/{q['id']}/confirm", holder)
    assert call("POST", f"/funding/{q['id']}/approve", "bank").json()["status"] == "FUNDED"


def hero():
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    fund("biz_bakery", rcv, 500_000)
    bill = next(i for i in call("GET", "/invoices", "biz_bakery").json()
                if i["seller_id"] == "biz_mill" and i["status"] == "APPROVED")
    a = call("POST", f"/receivables/{rcv}/assignments", "biz_bakery",
             {"to_id": "biz_mill", "amount_cents": 300_000, "pays_invoice_id": bill["id"]}).json()
    call("POST", f"/assignments/{a['id']}/accept", "biz_mill")
    fund("biz_mill", rcv, 300_000)
    call("POST", "/demo/clock", "bank", {"today": store.receivables[rcv]["due_date"]})
    assert call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000}).status_code == 201
    return rcv


def test_empty():
    assert flows.for_viewer("bank") == []
    s = impact.summary()
    assert (s["paid_early_cents"], s["businesses"], s["days_avoided"], s["bank_earned_cents"], s["cleared_cents"]) == (0, 0, 0, 0, 0)


def test_hero_flows_and_impact():
    hero()
    f = flows.for_viewer("bank")
    assert [x["amount_cents"] for x in f] == [495_890, 300_000, 297_534, 800_000]
    assert [x["kind"] for x in f] == ["bank_paid", "piece", "bank_paid", "buyer_paid"]
    assert [(x["from_id"], x["to_id"]) for x in f] == [
        ("bank", "biz_bakery"), ("biz_bakery", "biz_mill"), ("bank", "biz_mill"), ("biz_market", "bank")]
    assert all(x["caption"] for x in f)
    s = impact.summary()
    assert (s["paid_early_cents"], s["businesses"], s["bank_earned_cents"], s["grade"]) == (793_424, 2, 6_576, "A")
    assert s["days_avoided"] > 0 and s["payments"] == 2


def test_network_carries_flows():
    hero()
    assert len(call("GET", "/network", "bank").json()["flows"]) == 4


def test_company_sees_only_its_flows():
    hero()
    assert flows.for_viewer("biz_city") == []
    mill = flows.for_viewer("biz_mill")
    assert {x["kind"] for x in mill} == {"piece", "bank_paid"} and all("biz_mill" in (x["from_id"], x["to_id"]) for x in mill)


def test_direct_settlement_flows():
    inv = service.issue_invoice("biz_bakery", "DIRECT-1", "biz_market", 80_000, store.today() + timedelta(days=30))
    rcv = service.approve_invoice("biz_market", inv["id"])["receivable_id"]
    store.emit("settlement.done", settlement_id="stl_x", receivable_id=rcv, amount_cents=80_000,
               allocations=[{"holder_id": "biz_bakery", "amount_cents": 50_000},
                            {"holder_id": "biz_mill", "amount_cents": 30_000}],
               payment={"direct": True, "ref": "PAYOTO-DIRECT-1"}, direct=True)
    f = [x for x in flows.for_viewer("bank") if x["kind"] == "buyer_paid"]
    assert [(x["from_id"], x["to_id"], x["amount_cents"]) for x in f] == [
        ("biz_market", "biz_bakery", 50_000), ("biz_market", "biz_mill", 30_000)]


def test_clearing_counts():
    call("POST", "/demo/scenario/circle", "bank")
    r = call("POST", "/bank/clearing", "bank").json()
    f = [x for x in flows.for_viewer("bank") if x["kind"] == "cleared"]
    assert f and f[0]["from_id"] is None and sum(x["amount_cents"] for x in f) == r["total_cleared_cents"]
    assert impact.summary()["cleared_cents"] == r["total_cleared_cents"] > 0


def test_impact_is_bank_only():
    hero()
    assert call("GET", "/bank/impact", "bank").json()["paid_early_cents"] == 793_424
    assert call("GET", "/bank/impact", "biz_bakery").status_code == 403
