"""Fixes from the team review list: per-buyer rate (#3) and live login on the demo laptop (#1)."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
LOGIN = "/api/v1/auth/demo-login"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("PAYOTO_ANNUAL_RATE_BPS", raising=False)
    store.reset()


def _quote(amount=500_000):
    h = lambda who: {"X-Acting-As": who}
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = client.post("/api/v1/invoices", headers=h("biz_bakery"),
                      json={"number": "R-1", "buyer_id": "biz_market", "amount_cents": amount, "due_date": due}).json()
    inv = client.post(f"/api/v1/invoices/{inv['id']}/approve", headers=h("biz_market")).json()
    return client.post(f"/api/v1/receivables/{inv['receivable_id']}/quote", headers=h("biz_bakery"),
                       json={"amount_cents": amount}).json()


def test_quote_uses_the_buyers_agreed_rate():
    store.programme["biz_market"]["rate_bps"] = 850
    q = _quote()
    assert (q["verdict"], q["rate_bps"], q["discount_cents"]) == ("ELIGIBLE", 850, 6986)


def test_hero_rate_is_still_5_percent():
    q = _quote()
    assert (q["rate_bps"], q["proceeds_cents"]) == (500, 495_890)


def test_server_wide_rate_setting_still_wins(monkeypatch):
    store.programme["biz_market"]["rate_bps"] = 850
    monkeypatch.setenv("PAYOTO_ANNUAL_RATE_BPS", "500")
    assert _quote()["rate_bps"] == 500


def _live(monkeypatch):
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "test-demo-key")


def test_live_login_on_the_demo_laptop_needs_no_access_key(monkeypatch):
    _live(monkeypatch)
    local = TestClient(app, client=("127.0.0.1", 50000))
    r = local.post(LOGIN, json={"user_id": "u_bakery_owner"})
    assert r.status_code == 200 and r.json()["token"]


def test_live_login_from_another_device_still_needs_the_key(monkeypatch):
    monkeypatch.delenv("PAYOTO_OPEN_DEMO", raising=False)
    _live(monkeypatch)
    remote = TestClient(app, client=("198.51.100.50", 50000))
    assert remote.post(LOGIN, json={"user_id": "u_bakery_owner"}).status_code == 401
    ok = remote.post(LOGIN, json={"user_id": "u_bakery_owner", "access_key": "test-demo-key"})
    assert ok.status_code == 200
