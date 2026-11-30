"""Demo login, signed tokens and roles."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app
from app.shared.auth import DEMO_USERS, issue_token, verify_token
from app.shared.errors import AppError

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def login(user_id):
    r = client.post("/api/v1/auth/demo-login", json={"user_id": user_id})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def bearer(token, key=None):
    headers = {"Authorization": f"Bearer {token}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


def test_demo_users_lists_all_eight():
    users = client.get("/api/v1/auth/demo-users").json()
    assert len(users) == 8
    analyst = next(u for u in users if u["user_id"] == "u_bank_analyst")
    assert analyst["org_id"] == "bank" and analyst["roles"] == ["bank_analyst"]


def test_login_token_works_on_me_and_existing_route():
    body = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bakery_owner"}).json()
    assert body["user"]["org_id"] == "biz_bakery"
    token = body["token"]

    me = client.get("/api/v1/auth/me", headers=bearer(token)).json()
    assert me == {"user_id": "u_bakery_owner", "org_id": "biz_bakery", "roles": ["supplier"],
                  "name": "Bakery owner"}
    assert client.get("/api/v1/me", headers=bearer(token)).json()["org_id"] == "biz_bakery"

    due = (date.today() + timedelta(days=60)).isoformat()
    r = client.post("/api/v1/invoices", headers=bearer(token),
                    json={"number": "AUTH-1", "buyer_id": "biz_market", "amount_cents": 100_000, "due_date": due})
    assert r.status_code == 201, r.text


def test_token_wins_over_x_acting_as():
    headers = {**bearer(login("u_mill_owner")), "X-Acting-As": "biz_market"}
    assert client.get("/api/v1/me", headers=headers).json()["org_id"] == "biz_mill"


def test_tampered_token_is_401():
    token = login("u_bakery_owner")
    payload, sig = token.split(".")
    forged = issue_token(DEMO_USERS["u_bank_operator"]).split(".")[0] + "." + sig
    for bad in (forged, payload + "." + sig[:-2] + "AA", "garbage", payload):
        r = client.get("/api/v1/auth/me", headers=bearer(bad))
        assert r.status_code == 401, bad
        assert r.json()["error"]["code"] == "UNAUTHENTICATED"


def test_expired_token_is_401():
    token = issue_token(DEMO_USERS["u_bakery_owner"], ttl=-1)
    r = client.get("/api/v1/me", headers=bearer(token))
    assert r.status_code == 401
    assert r.json()["error"]["message"] == "Token expired"
    with pytest.raises(AppError):
        verify_token(issue_token(DEMO_USERS["u_farmer"], ttl=60, now=0), now=61)


def test_no_credentials_is_401():
    assert client.get("/api/v1/me").status_code == 401


def test_demo_login_unknown_user_and_prod(monkeypatch):
    assert client.post("/api/v1/auth/demo-login", json={"user_id": "nobody"}).status_code == 404
    monkeypatch.setenv("ENV", "prod")
    assert client.post("/api/v1/auth/demo-login", json={"user_id": "u_bakery_owner"}).status_code == 404


def reserved_quote():
    """Issue, approve, quote and confirm with tokens. Returns the reserved quote id."""
    bakery, market = login("u_bakery_owner"), login("u_market_approver")
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = client.post("/api/v1/invoices", headers=bearer(bakery),
                      json={"number": "AUTH-2", "buyer_id": "biz_market", "amount_cents": 800_000,
                            "due_date": due}).json()
    rcv = client.post(f"/api/v1/invoices/{inv['id']}/approve", headers=bearer(market)).json()["receivable_id"]
    q = client.post(f"/api/v1/receivables/{rcv}/quote", headers=bearer(bakery),
                    json={"amount_cents": 500_000}).json()
    assert client.post(f"/api/v1/quotes/{q['id']}/confirm", headers=bearer(bakery)).status_code == 200
    return q["id"]


def test_analyst_cannot_fund_but_operator_can():
    qid = reserved_quote()
    r = client.post(f"/api/v1/funding/{qid}/approve", headers=bearer(login("u_bank_analyst"), "k-analyst"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"
    # the analyst can still read
    assert client.get("/api/v1/buyers/biz_market/exposure",
                      headers=bearer(login("u_bank_analyst"))).status_code == 200

    r = client.post(f"/api/v1/funding/{qid}/approve", headers=bearer(login("u_bank_operator")))
    assert r.status_code == 200, r.text


def test_x_acting_as_bank_still_funds():
    qid = reserved_quote()
    assert client.post(f"/api/v1/funding/{qid}/approve", headers={"X-Acting-As": "biz_bakery"}).status_code == 403
    assert client.post(f"/api/v1/funding/{qid}/approve", headers={"X-Acting-As": "bank"}).status_code == 200


def test_swagger_has_bearer_scheme_and_header():
    spec = app.openapi()
    assert spec["components"]["securitySchemes"]["DemoToken"]["scheme"] == "bearer"
    params = spec["paths"]["/api/v1/invoices"]["post"]["parameters"]
    assert any(p["name"].lower() == "x-acting-as" for p in params)
    assert {"DemoToken": []} in spec["paths"]["/api/v1/invoices"]["post"]["security"]


def test_analyst_cannot_change_anything():
    client.post("/api/v1/demo/reset")
    token = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bank_analyst"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/bank/funding-queue", headers=h).status_code == 200
    r = client.post("/api/v1/bank/funding/qte_0001/decline", headers=h, json={})
    assert r.status_code == 403
    r = client.post("/api/v1/receivables/rcv_0001/assignments", headers=h, json={"to_id": "biz_mill", "amount_cents": 100})
    assert r.status_code == 403
