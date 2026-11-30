"""Phone tap: the tag link a phone can open, connecting a phone with the access key, and the locked age route."""
import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)  # requests come from host "testclient": another device, not the demo laptop
LOGIN = "/api/v1/auth/demo-login"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("PAYOTO_PUBLIC_URL", "PAYOTO_DEMO_ACCESS_KEY", "BOC_MODE", "JINIUS_MODE"):
        monkeypatch.delenv(name, raising=False)
    store.reset()


def _activated():
    h = {"X-Acting-As": "biz_bakery"}
    d = client.post("/api/v1/deliveries", headers=h, json={
        "order_ref": "PO-1", "buyer_id": "biz_market", "due_days": 60, "from_city": "Limassol", "to_city": "Nicosia",
        "lines": [{"description": "Bread crates", "quantity_ordered": 52, "unit_price_cents": 16000}]}).json()
    return client.post(f"/api/v1/deliveries/{d['id']}/activate", headers=h).json()


def test_tag_link_uses_the_public_url(monkeypatch):
    monkeypatch.setenv("PAYOTO_PUBLIC_URL", "http://198.51.100.20:8000/")
    d = _activated()
    assert d["tag_link"] == "http://198.51.100.20:8000" + d["tag_url"]
    listed = client.get("/api/v1/deliveries", headers={"X-Acting-As": "biz_bakery"}).json()
    assert listed[0]["tag_link"] == d["tag_link"]


def test_buyer_never_sees_the_tag_link():
    d = _activated()
    seen = client.get(f"/api/v1/deliveries/{d['id']}", headers={"X-Acting-As": "biz_market"}).json()
    assert "tag_link" not in seen and seen["tag_url"] is None


def test_device_link_answers_only_the_demo_laptop():
    r = client.get("/api/v1/auth/device-link")
    assert r.status_code == 403


def test_phone_logs_in_with_the_access_key_in_live_mode(monkeypatch):
    monkeypatch.delenv("PAYOTO_OPEN_DEMO", raising=False)
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "phone-key")
    assert client.post(LOGIN, json={"user_id": "u_market_approver"}).status_code == 401
    assert client.post(LOGIN, json={"user_id": "u_market_approver", "access_key": "wrong"}).status_code == 401
    r = client.post(LOGIN, json={"user_id": "u_market_approver", "access_key": "phone-key"})
    assert r.status_code == 200 and r.json()["token"]


def test_open_demo_needs_no_access_key(monkeypatch):
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "phone-key")
    monkeypatch.setenv("PAYOTO_OPEN_DEMO", "1")
    r = client.post(LOGIN, json={"user_id": "u_market_approver"})
    assert r.status_code == 200 and r.json()["token"]


def test_age_route_needs_the_bank_operator_in_live_mode(monkeypatch):
    d = _activated()
    monkeypatch.setenv("PAYOTO_DEMO_BANK", "1")  # bank-staff demo login is off by default outside mock mode
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "phone-key")
    path = f"/api/v1/demo/deliveries/{d['id']}/age"
    assert client.post(path, json={"minutes": 60}).status_code == 401
    token = lambda u: client.post(LOGIN, json={"user_id": u, "access_key": "phone-key"}).json()["token"]
    bakery = {"Authorization": f"Bearer {token('u_bakery_owner')}"}
    assert client.post(path, headers=bakery, json={"minutes": 60}).status_code == 403
    operator = {"Authorization": f"Bearer {token('u_bank_operator')}"}
    assert client.post(path, headers=operator, json={"minutes": 60}).status_code == 200


def test_laptop_opening_itself_by_network_address_counts_as_local():
    from starlette.requests import Request
    from app.shared.net import is_local
    req = lambda client, server: Request({"type": "http", "client": (client, 5000), "server": (server, 8000),
                                          "headers": [], "path": "/", "query_string": b""})
    assert is_local(req("198.51.100.77", "198.51.100.77"))
    assert is_local(req("127.0.0.1", "127.0.0.1"))
    assert not is_local(req("198.51.100.21", "198.51.100.77"))


def test_device_link_puts_the_key_in_the_fragment(monkeypatch):
    # The fragment never reaches the server, so the key stays out of the access log.
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "phone-key")
    monkeypatch.setenv("PAYOTO_PUBLIC_URL", "https://payoto.example")
    laptop = TestClient(app, client=("127.0.0.1", 50000))
    d = laptop.get("/api/v1/auth/device-link").json()
    assert d["url"] == "https://payoto.example/ui/#unlock=phone-key" and "?" not in d["url"]
