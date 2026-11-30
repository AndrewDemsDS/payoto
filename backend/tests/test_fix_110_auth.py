"""Issue #110 items 2 and 7: demo bank access, X-Acting-As, input limits, advisor rate limit."""
import pytest
from fastapi.testclient import TestClient

from app.advisor import api as advisor_api
from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY = {"X-Acting-As": "biz_bakery"}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    store.reset()
    advisor_api._chat_calls.clear()
    monkeypatch.delenv("PAYOTO_DEMO_BANK", raising=False)


def login(uid):
    return client.post("/api/v1/auth/demo-login", json={"user_id": uid})


def tok(uid="u_bakery_owner"):
    return {"Authorization": f"Bearer {login(uid).json()['token']}"}


def test_demo_bank_on_by_default():
    assert login("u_bank_operator").status_code == 200


@pytest.mark.parametrize("env", [{"JINIUS_MODE": "sandbox"}, {"BOC_MODE": "sandbox"}, {"ENV": "prod"}])
def test_demo_bank_defaults_off_outside_mock_development(monkeypatch, env):
    from app.shared.auth import demo_bank_enabled
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert demo_bank_enabled() is False
    monkeypatch.setenv("PAYOTO_DEMO_BANK", "1")
    assert demo_bank_enabled() is True


@pytest.mark.parametrize("uid", ["u_bank_operator", "u_bank_analyst"])
def test_demo_bank_off_refuses_bank_users(monkeypatch, uid):
    monkeypatch.setenv("PAYOTO_DEMO_BANK", "0")
    assert login(uid).status_code == 403
    assert login("u_bakery_owner").status_code == 200


def test_demo_login_off_refuses_everyone(monkeypatch):
    monkeypatch.setenv("PAYOTO_DEMO_LOGIN", "off")
    assert login("u_bank_operator").status_code == 404


def test_acting_as_needs_explicit_open_demo(monkeypatch):
    assert client.get("/api/v1/me", headers=BAKERY).status_code == 200  # PAYOTO_OPEN_DEMO=1 (conftest)
    monkeypatch.delenv("PAYOTO_OPEN_DEMO")
    assert client.get("/api/v1/me", headers=BAKERY).status_code == 401
    assert client.get("/api/v1/me", headers=tok()).status_code == 200


def test_acting_as_refused_in_sandbox_even_when_open(monkeypatch):
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "k" * 32)
    assert client.get("/api/v1/me", headers=BAKERY).status_code == 401


def test_bank_only_routes_need_a_token_without_open_demo(monkeypatch):
    monkeypatch.delenv("PAYOTO_OPEN_DEMO")
    assert client.post("/api/v1/demo/reset", headers={"X-Acting-As": "bank"}).status_code == 401


def test_invoice_to_bank_refused():
    r = client.post("/api/v1/invoices", headers=BAKERY,
                    json={"number": "X-1", "buyer_id": "bank", "amount_cents": 1000, "due_date": "2999-01-01"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_BUYER"


def test_text_fields_have_max_lengths():
    long = "x" * 5000
    r = client.post("/api/v1/invoices", headers=BAKERY,
                    json={"number": long, "buyer_id": "biz_market", "amount_cents": 1000, "due_date": "2999-01-01"})
    assert r.status_code == 422
    r = client.post("/api/v1/receivables/rcv_0001/assignments", headers=BAKERY,
                    json={"to_id": "biz_mill", "amount_cents": 100, "payable_ref": long})
    assert r.status_code == 422


def test_chat_rate_limit_per_user():
    body = {"messages": [{"role": "user", "content": "hello"}]}
    h = tok()
    codes = [client.post("/api/v1/advisor/chat", json=body, headers=h).status_code
             for _ in range(advisor_api.CHAT_LIMIT + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}
    assert client.post("/api/v1/advisor/chat", json=body, headers=tok("u_mill_owner")).status_code == 200


def test_used_args_are_capped():
    out = advisor_api.cap_used([{"tool": "t", "args": {"q": "y" * 5000, "n": 3}}])
    assert len(out[0]["args"]["q"]) == advisor_api.ARG_MAX and out[0]["args"]["n"] == 3
