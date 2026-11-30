"""Preflight and scenarios on the mock."""
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


def test_preflight_on_mock_is_green():
    r = client.get("/api/v1/demo/preflight").json()
    assert r["ok"] and r["bank"]["mode"] == "mock" and r["jinius"]["mode"] == "mock"


def test_scenario_approved_stops_before_financing():
    r = client.post("/api/v1/demo/scenario/approved").json()
    assert r["receivable_id"] in store.receivables
    assert not store.quotes


def test_scenario_funded_is_ready_to_settle_with_hero_numbers():
    r = client.post("/api/v1/demo/scenario/funded").json()
    assert (r["bakery_proceeds_cents"], r["mill_proceeds_cents"]) == (495_890, 297_534)
    held = {(p["holder"], p["level"]): p["amount_cents"] for p in store.positions.values() if p["status"] == "ACTIVE"}
    # The bank's bought pieces keep their own levels: Eleni's own 5,000 and the 3,000 handed on once.
    assert held == {("bank", 0): 500_000, ("bank", 1): 300_000}


def test_scenario_fresh_and_unknown():
    client.post("/api/v1/demo/scenario/funded")
    assert client.post("/api/v1/demo/scenario/fresh").json() == {"scenario": "fresh"}
    assert not store.invoices
    assert client.post("/api/v1/demo/scenario/nope").status_code == 404


def test_scenario_held_is_a_delivery_waiting_for_the_bank():
    r = client.post("/api/v1/demo/scenario/held").json()
    assert r["status"] == "REVIEW_REQUIRED" and r["flags"] == ["IMPLAUSIBLE_TRANSIT"]
    assert not any(i["seller_id"] == "biz_bakery" for i in store.invoices.values())   # no bread invoice yet
    seen = client.get("/api/v1/deliveries", headers={"X-Acting-As": "bank"}).json()
    held = [d for d in seen if d["id"] == r["delivery_id"]]
    assert held and held[0]["status"] == "REVIEW_REQUIRED"
    out = client.post(f"/api/v1/bank/deliveries/{r['delivery_id']}/release", headers={"X-Acting-As": "bank"})
    assert out.status_code == 200, out.text
    assert any(i["amount_cents"] == 800_000 and i["seller_id"] == "biz_bakery" for i in store.invoices.values())
