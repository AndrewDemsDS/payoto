"""QA fixes: stale action notes, random signing key, mixed-case tap refs."""
import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def _bell(user):
    tok = client.post("/api/v1/auth/demo-login", json={"user_id": user}).json()["token"]
    r = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    j = r.json()
    return j.get("items", j) if isinstance(j, dict) else j


def test_approved_invoice_note_does_not_ask_for_approval():
    client.post("/api/v1/demo/scenario/start")
    inv = [n for n in _bell("u_bakery_owner") if n["kind"] == "invoice.issued"]
    assert inv
    for n in inv:
        assert "Approve it" not in n["text"] + n["title"]
        assert n["title"].startswith("You approved")


def test_waiting_invoice_note_still_asks():
    from app.core import notifications
    client.post("/api/v1/demo/scenario/approved")
    inv = next(iter(store.invoices.values()))
    inv["status"] = "ISSUED"
    out = notifications._for_invoice({"seq": 1, "type": "invoice.issued", "payload": {"invoice_id": inv["id"]}})
    assert "Approve it" in out[0]["text"]


def test_no_fixed_dev_key(monkeypatch):
    from app.shared import auth
    monkeypatch.delenv("PAYOTO_SECRET_KEY", raising=False)
    assert not hasattr(auth, "DEV_KEY")
    k = auth.secret_key()
    assert k == auth.secret_key() and len(k) >= 32


def test_tap_ref_case():
    r = client.get("/t/ab12cd34", follow_redirects=False)
    assert r.headers["location"].endswith("tap=AB12CD34")
    r = client.get("/t/Xy9kLmNoPqRsTuVw", follow_redirects=False)
    assert r.headers["location"].endswith("tap=Xy9kLmNoPqRsTuVw")
