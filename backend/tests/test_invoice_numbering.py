"""Invoice numbers are generated per company (Jinius takes the issuer's own number), and due dates stay
between tomorrow and a year ahead."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


def issue(number, days, who="biz_bakery"):
    due = (store.today() + timedelta(days=days)).isoformat()
    return call("POST", "/invoices", who, {"number": number, "buyer_id": "biz_market", "amount_cents": 10_000, "due_date": due})


def test_next_number_counts_up_per_company_and_year():
    store.reset()
    year = store.today().year
    first = call("GET", "/invoices/next-number", "biz_bakery").json()
    assert first["number"] == f"EB-{year}-0001"
    assert issue(first["number"], 30).status_code == 201
    assert call("GET", "/invoices/next-number", "biz_bakery").json()["number"] == f"EB-{year}-0002"
    assert call("GET", "/invoices/next-number", "biz_mill").json()["number"] == f"SF-{year}-0001"
    assert issue(f"EB-{year}-0009", 30).status_code == 201      # a hand-typed jump: continue above it
    assert call("GET", "/invoices/next-number", "biz_bakery").json()["number"] == f"EB-{year}-0010"


def test_due_date_window():
    store.reset()
    w = call("GET", "/invoices/next-number", "biz_bakery").json()
    assert w["min_due_date"] == (store.today() + timedelta(days=1)).isoformat()
    assert w["max_due_date"] == (store.today() + timedelta(days=365)).isoformat()
    assert issue("T-1", 0).status_code == 422
    assert issue("T-2", 366).status_code == 422
    assert issue("T-3", 365).status_code == 201


def test_due_date_error_uses_the_demo_date(monkeypatch):
    store.reset()
    monkeypatch.setattr(store, "clock", date(2027, 1, 26))
    w = call("GET", "/invoices/next-number", "biz_mill").json()
    assert w["min_due_date"] == "2027-01-27"
    r = call("POST", "/invoices", "biz_mill", {
        "number": w["number"], "buyer_id": "biz_bakery", "amount_cents": 1_500_000, "due_date": "2026-12-29",
    })
    assert r.status_code == 422
    assert "26 Jan 2027" in r.json()["error"]["message"]
    assert issue(w["number"], 30, who="biz_mill").status_code == 201
