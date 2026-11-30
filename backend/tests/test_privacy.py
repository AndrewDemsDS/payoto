"""Review items #13, #14, #15: who may see the activity feed, holders and limits; who may age a delivery."""
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


def call(method, path, who=None, json=None):
    headers = {"X-Acting-As": who} if who else {}
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


def story():
    store.reset()
    return call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]


# ---- #13 activity feed ----------------------------------------------------

def test_events_need_a_login():
    story()
    assert call("GET", "/events").status_code == 401


def test_bank_sees_every_event_and_a_company_only_its_own():
    story()
    every = call("GET", "/events", "bank").json()
    bakery = call("GET", "/events", "biz_bakery").json()
    city = call("GET", "/events", "biz_city").json()
    assert every and len(city) < len(every) and len(bakery) <= len(every)
    assert any(e["type"] == "invoice.approved" for e in bakery)          # Eleni's own e-cheque
    assert not any(e["type"] == "invoice.approved" for e in city)        # City Services is not on it


def test_a_holder_sees_events_of_the_echeque_it_holds_a_piece_of():
    rcv = story()
    bill = next(i for i in call("GET", "/invoices", "biz_bakery").json()
                if i["seller_id"] == "biz_mill" and i["status"] == "APPROVED")
    a = call("POST", f"/receivables/{rcv}/assignments", "biz_bakery",
             {"to_id": "biz_mill", "amount_cents": 300_000, "pays_invoice_id": bill["id"]}).json()
    call("POST", f"/assignments/{a['id']}/accept", "biz_mill")
    mill = call("GET", "/events", "biz_mill").json()
    assert any(e["type"] == "invoice.approved" and e["payload"].get("receivable_id") == rcv for e in mill)


# ---- #14 holders and limits -----------------------------------------------

def test_holders_of_an_echeque_are_private():
    rcv = story()
    assert call("GET", f"/receivables/{rcv}/positions", "bank").status_code == 200
    assert call("GET", f"/receivables/{rcv}/positions", "biz_bakery").status_code == 200   # seller
    assert call("GET", f"/receivables/{rcv}/positions", "biz_market").status_code == 200   # buyer
    assert call("GET", f"/receivables/{rcv}/positions", "biz_city").status_code == 403
    assert call("GET", f"/receivables/{rcv}/positions", "biz_mill").status_code == 403     # no piece yet


def test_a_buyers_limit_is_private():
    story()
    assert call("GET", "/buyers/biz_market/exposure", "bank").status_code == 200
    assert call("GET", "/buyers/biz_market/exposure", "biz_market").status_code == 200
    assert call("GET", "/buyers/biz_market/exposure", "biz_bakery").status_code == 403
    assert call("GET", "/buyers/biz_market/exposure", "biz_city").status_code == 403


# ---- #15 the "truck arrived" shortcut ---------------------------------------

def test_ageing_a_delivery_needs_the_bank_operator():
    story()
    for who, code in ((None, 401), ("biz_bakery", 403), ("biz_market", 403)):
        assert call("POST", "/demo/deliveries/dlv_missing/age", who, {"minutes": 60}).status_code == code
    assert call("POST", "/demo/deliveries/dlv_missing/age", "bank", {"minutes": 60}).status_code == 404
