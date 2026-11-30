"""Step 0: a big buyer joins the programme before its invoices can be financed."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, CITY, MARKET, BANK = "biz_bakery", "biz_city", "biz_market", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def city_invoice():
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = call("POST", "/invoices", BAKERY, {"number": f"CITY-{len(store.invoices)}", "buyer_id": CITY,
                                             "amount_cents": 200_000, "due_date": due}).json()
    return call("POST", f"/invoices/{inv['id']}/approve", CITY).json()


def test_start_market_member_city_not():
    rows = {b["buyer_id"]: b for b in call("GET", "/programme/buyers", BANK).json()}
    assert rows[MARKET]["status"] == "ACTIVE" and rows[CITY]["status"] == "NONE"
    assert CITY not in store.buyer_limits


def test_outside_the_programme_an_approval_is_an_echeque_the_bank_does_not_pay_early():
    inv = city_invoice()
    assert inv["status"] == "APPROVED" and inv["receivable_id"]
    q = call("POST", f"/receivables/{inv['receivable_id']}/quote", BAKERY, {"amount_cents": 100_000})
    assert q.json()["error"]["code"] == "BUYER_NOT_IN_PROGRAMME"


def test_suggestion_is_stricter_for_a_late_payer():
    rows = {b["buyer_id"]: b["suggestion"] for b in call("GET", "/programme/buyers", BANK).json()}
    assert rows[CITY]["limit_cents"] < rows[MARKET]["limit_cents"]
    assert rows[CITY]["rate_bps"] > rows[MARKET]["rate_bps"]


def test_full_onboarding_then_financing_works():
    assert call("POST", "/programme/apply", CITY).json()["status"] == "APPLIED"
    r = call("POST", f"/programme/buyers/{CITY}/offer", BANK, {"limit_cents": 15_000_000, "rate_bps": 850})
    assert r.json()["status"] == "OFFERED"
    assert call("POST", "/programme/accept", CITY, {"agree": False}).json()["error"]["code"] == "MUST_AGREE"
    assert call("POST", "/programme/accept", CITY, {"agree": True}).json()["status"] == "ACTIVE"
    assert store.buyer_limits[CITY] == 15_000_000
    inv = city_invoice()
    assert inv["receivable_id"]
    assert call("POST", f"/receivables/{inv['receivable_id']}/quote", BAKERY, {"amount_cents": 100_000}).status_code == 201


def test_rules():
    assert call("POST", f"/programme/buyers/{CITY}/offer", BANK, {"limit_cents": 1, "rate_bps": 500}).json()["error"]["code"] == "NOT_APPLIED"
    call("POST", "/programme/apply", CITY)
    assert call("POST", "/programme/apply", CITY).json()["error"]["code"] == "ALREADY_APPLIED"
    assert call("POST", f"/programme/buyers/{CITY}/offer", BAKERY, {"limit_cents": 1, "rate_bps": 500}).status_code == 403
    assert call("POST", f"/programme/buyers/{CITY}/decline", BANK, {"reason": "too new"}).json()["status"] == "DECLINED"
    assert call("POST", "/programme/apply", CITY).json()["status"] == "APPLIED"   # may apply again


def test_offer_rejects_invalid_terms_without_changing_status():
    call("POST", "/programme/apply", CITY)
    path = f"/programme/buyers/{CITY}/offer"
    for limit, rate in [(15_000_000, 0), (15_000_000, 5_000), (15_000_000, 10**16), (2**53, 850), (0, 850)]:
        r = call("POST", path, BANK, {"limit_cents": limit, "rate_bps": rate})
        assert r.status_code == 422
        assert store.programme[CITY]["status"] == "APPLIED"
    r = call("POST", path, BANK, {"limit_cents": 15_000_001, "rate_bps": 4_999})
    assert r.status_code == 200
    assert r.json()["rate_bps"] == 4_999 and r.json()["limit_cents"] == 15_000_001


def test_analyst_cannot_approve():
    call("POST", "/programme/apply", CITY)
    token = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bank_analyst"}).json()["token"]
    r = client.post(f"/api/v1/programme/buyers/{CITY}/offer", headers={"Authorization": f"Bearer {token}"},
                    json={"limit_cents": 1_000_000, "rate_bps": 500})
    assert r.status_code == 403
