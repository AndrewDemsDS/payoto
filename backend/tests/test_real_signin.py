"""Real app sign-in: Sign in with Jinius (Jinius calls faked here) and bank staff accounts."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.shared import jinius_login, staff
from app.shared.errors import AppError

client = TestClient(app)


def _pb_str(num, text):
    data = text.encode()
    return bytes([num << 3 | 2, len(data)]) + data


def _option(le_id, name, status=2):
    body = _pb_str(1, le_id) + _pb_str(2, name) + bytes([3 << 3, status])
    return bytes([1 << 3 | 2, len(body)]) + body


JINIUS_REPLY = (_option("le-1", "Eleni's Bakery") + _option("le-2", "Magics City Services")
                + _option("le-3", "Some Other Ltd") + _pb_str(2, "le-1"))


@pytest.fixture(autouse=True)
def fake_jinius(monkeypatch):
    jinius_login.reset_for_tests()

    def token(email, password):
        if password != "right-password":
            raise AppError(401, "JINIUS_LOGIN_FAILED", "Jinius did not accept this email and password")
        return "jinius-token"

    monkeypatch.setattr(jinius_login, "password_token", token)
    monkeypatch.setattr(jinius_login, "companies", lambda tok: jinius_login.parse_companies(JINIUS_REPLY))
    yield
    jinius_login.reset_for_tests()


def sign_in(password="right-password", email="owner@example.com"):
    return client.post("/api/v1/auth/jinius", json={"email": email, "password": password})


def test_parse_companies_reads_the_grpc_message():
    got = jinius_login.parse_companies(JINIUS_REPLY)
    assert [(c["id"], c["name"], c["status"]) for c in got] == [
        ("le-1", "Eleni's Bakery", 2), ("le-2", "Magics City Services", 2), ("le-3", "Some Other Ltd", 2)]


def test_jinius_sign_in_lists_only_the_companies_jinius_gives():
    r = sign_in()
    assert r.status_code == 200, r.text
    d = r.json()
    assert [(c["name"], c["org_id"], c["user_id"]) for c in d["companies"]] == [
        ("Eleni's Bakery", "biz_bakery", "u_bakery_owner"),
        ("Magics City Services", "biz_city", "u_city_approver"),
        ("Some Other Ltd", None, None)]
    assert "password" not in json.dumps(d)


def test_pick_a_company_gives_a_session_for_that_company_only():
    ticket = sign_in().json()["ticket"]
    r = client.post("/api/v1/auth/jinius/select", json={"ticket": ticket, "org_id": "biz_city"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["user"]["org_id"] == "biz_city" and s["via"] == "jinius" and s["login"] == "owner@example.com"
    me = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + s["token"]}).json()
    assert me["org_id"] == "biz_city"


def test_cannot_pick_a_company_jinius_did_not_list():
    ticket = sign_in().json()["ticket"]
    r = client.post("/api/v1/auth/jinius/select", json={"ticket": ticket, "org_id": "biz_market"})
    assert r.status_code == 403


def test_a_ticket_works_once():
    ticket = sign_in().json()["ticket"]
    assert client.post("/api/v1/auth/jinius/select", json={"ticket": ticket, "org_id": "biz_bakery"}).status_code == 200
    assert client.post("/api/v1/auth/jinius/select", json={"ticket": ticket, "org_id": "biz_bakery"}).status_code == 401


def test_wrong_password_is_refused_and_repeated_failures_are_locked_out():
    for _ in range(jinius_login.MAX_FAILS):
        assert sign_in("wrong").status_code == 401
    assert sign_in("right-password").status_code == 429


@pytest.fixture
def staff_file(tmp_path, monkeypatch):
    path = tmp_path / "staff.json"
    path.write_text(json.dumps({
        "maria": {"user_id": "u_bank_operator", "hash": staff.hash_password("operator-pass-123", iterations=1000)},
        "nikos": {"user_id": "u_bank_analyst", "hash": staff.hash_password("analyst-pass-123", iterations=1000)},
    }))
    monkeypatch.setenv("PAYOTO_STAFF_FILE", str(path))
    return path


def test_staff_sign_in_gives_the_right_bank_role(staff_file):
    r = client.post("/api/v1/auth/staff", json={"username": "Maria", "password": "operator-pass-123"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["user_id"] == "u_bank_operator"
    r = client.post("/api/v1/auth/staff", json={"username": "nikos", "password": "analyst-pass-123"})
    assert r.json()["user"]["user_id"] == "u_bank_analyst"


def test_staff_wrong_password_or_unknown_name_is_refused(staff_file):
    assert client.post("/api/v1/auth/staff", json={"username": "maria", "password": "nope"}).status_code == 401
    assert client.post("/api/v1/auth/staff", json={"username": "ghost", "password": "nope"}).status_code == 401


def test_staff_sign_in_off_without_accounts(monkeypatch):
    monkeypatch.delenv("PAYOTO_STAFF_FILE", raising=False)
    assert client.get("/api/v1/auth/staff/enabled").json() == {"enabled": False}
    assert client.post("/api/v1/auth/staff", json={"username": "a", "password": "b"}).status_code == 503


def test_demo_login_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("PAYOTO_DEMO_LOGIN", "off")
    assert client.post("/api/v1/auth/demo-login", json={"user_id": "u_bakery_owner"}).status_code == 404
