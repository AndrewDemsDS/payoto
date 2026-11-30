"""Receipt module: delivery, NFC tag, tap, receipt and the anomaly rules. Mock Jinius only."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app
from app.receipt import service as receipt

client = TestClient(app)
BAKERY, MARKET, CITY, BANK = "biz_bakery", "biz_market", "biz_city", "bank"


def call(method, path, who, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def delivery(qty=52, price=16_000, from_city="Limassol", to_city="Nicosia", age=60):
    """Create and activate a delivery, then age it so the transit rule passes."""
    d = call("POST", "/deliveries", BAKERY, {
        "order_ref": "PO-118", "buyer_id": MARKET, "due_days": 60, "from_city": from_city, "to_city": to_city,
        "lines": [{"description": "Bread crates", "quantity_ordered": qty, "unit_price_cents": price}]}).json()
    assert d["tag_state"] == "UNASSIGNED"
    d = call("POST", f"/deliveries/{d['id']}/activate", BAKERY).json()
    assert d["tag_state"] == "ACTIVATED"
    if age:
        client.post(f"/api/v1/demo/deliveries/{d['id']}/age", json={"minutes": age}, headers={"X-Acting-As": "bank"})
    return d["id"], d["tag_url"].rsplit("/", 1)[1]


def receive(did, ref, accepted, who=MARKET):
    return call("POST", f"/deliveries/{did}/receipt", who, {"tag_ref": ref, "accepted": accepted})


def test_hero_delivery_issues_invoice_for_accepted_total(monkeypatch):
    sent = {}
    monkeypatch.setattr(receipt.jinius, "attach_file",
                        lambda ref, seller, name, data, mime: sent.update(ref=ref, seller=seller, name=name,
                                                                          data=data, mime=mime) or "file-1")
    did, ref = delivery()
    assert call("GET", f"/tap/{ref}", MARKET).status_code == 200

    r = receive(did, ref, [50])
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["status"], d["tag_state"], d["accepted_total_cents"]) == ("RECEIVED", "CONSUMED", 800_000)
    assert d["invoice_id"] and d["external_ref"] and d["attachment_id"] == "file-1"
    assert "tag_ref" not in d and d["tag_url"] is None   # the buyer never sees the ref back

    inv = store.invoices[d["invoice_id"]]
    assert inv["amount_cents"] == 800_000 and inv["number"] == "INV-PO-118"   # named after the order, no ids
    assert inv["seller_id"] == BAKERY and inv["buyer_id"] == MARKET
    assert inv["due_date"] == (date.today() + timedelta(days=60)).isoformat()

    assert (sent["ref"], sent["seller"], sent["name"], sent["mime"]) == (
        d["external_ref"], BAKERY, f"delivery-{did}.csv", "text/csv")
    assert b"Bread crates,52,50,16000,800000" in sent["data"]

    types = [e["type"] for e in store.events]
    assert types[-2:] == ["invoice.issued", "receipt.confirmed"]

    # the invoice continues through the normal core flow
    assert call("POST", f"/invoices/{d['invoice_id']}/approve", MARKET).json()["status"] == "APPROVED"


def test_tag_ref_is_opaque_and_unique():
    _, a = delivery()
    _, b = delivery()
    assert a != b and len(a) >= 20


def test_wrong_party_is_refused_and_tag_stays_usable():
    did, ref = delivery()
    for who in (CITY, BAKERY, BANK):
        r = call("GET", f"/tap/{ref}", who)
        assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_PARTY"
    r = receive(did, ref, [50], who=CITY)
    assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_PARTY"
    assert call("GET", f"/tap/{ref}", MARKET).json()["tag_state"] == "ACTIVATED"
    assert receive(did, ref, [50]).json()["status"] == "RECEIVED"


def test_receipt_needs_the_tapped_ref():
    did, _ = delivery()
    r = receive(did, "guessed", [50])
    assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_PARTY"


def test_replay_is_refused():
    did, ref = delivery()
    assert receive(did, ref, [50]).status_code == 200
    r = receive(did, ref, [50])
    assert r.status_code == 409 and r.json()["error"]["code"] == "TAG_REPLAY"
    assert len(store.invoices) == 1


def test_same_idempotency_key_returns_first_answer():
    did, ref = delivery()
    body = {"tag_ref": ref, "accepted": [50]}
    first = call("POST", f"/deliveries/{did}/receipt", MARKET, body, key="rc-1").json()
    again = call("POST", f"/deliveries/{did}/receipt", MARKET, body, key="rc-1").json()
    assert first == again and len(store.invoices) == 1


def test_big_rejection_is_flagged_and_creates_no_invoice():
    did, ref = delivery()
    d = receive(did, ref, [40]).json()   # 12 of 52 rejected, about 23%
    assert d["status"] == "REVIEW_REQUIRED" and d["tag_state"] == "CONSUMED"
    assert [f["code"] for f in d["flags"]] == ["QTY_MISMATCH"]
    assert d["invoice_id"] is None and store.invoices == {}
    assert store.events[-1]["type"] == "receipt.flagged"


def test_ten_percent_rejection_is_still_clean():
    did, ref = delivery(qty=50)
    assert receive(did, ref, [45]).json()["status"] == "RECEIVED"


def test_too_fast_transit_is_flagged():
    did, ref = delivery(age=None)   # Limassol to Nicosia needs 45 min
    d = receive(did, ref, [52]).json()
    assert [f["code"] for f in d["flags"]] == ["IMPLAUSIBLE_TRANSIT"]
    did, ref = delivery(from_city="Nicosia", to_city="Nicosia", age=20)
    assert receive(did, ref, [52]).json()["status"] == "RECEIVED"
    did, ref = delivery(age=30)
    assert receive(did, ref, [52]).json()["flags"][0]["code"] == "IMPLAUSIBLE_TRANSIT"


def test_amount_outlier_is_flagged():
    for _ in range(3):
        did, ref = delivery(qty=10, price=10_000)   # 100000 cents each
        assert receive(did, ref, [10]).json()["status"] == "RECEIVED"
    did, ref = delivery(qty=40, price=10_000)       # 400000 > 3 x 100000
    d = receive(did, ref, [40]).json()
    assert [f["code"] for f in d["flags"]] == ["AMOUNT_OUTLIER"]
    assert len(store.invoices) == 3


def test_only_supplier_creates_and_activates():
    body = {"order_ref": "PO-1", "buyer_id": MARKET, "from_city": "Nicosia", "to_city": "Nicosia",
            "lines": [{"description": "x", "quantity_ordered": 1, "unit_price_cents": 100}]}
    assert call("POST", "/deliveries", MARKET, body).status_code == 403
    did = call("POST", "/deliveries", BAKERY, body).json()["id"]
    assert call("POST", f"/deliveries/{did}/activate", MARKET).status_code == 403
    assert call("POST", f"/deliveries/{did}/activate", BAKERY).status_code == 200
    assert call("POST", f"/deliveries/{did}/activate", BAKERY).status_code == 409


def test_receipt_before_activation_is_refused():
    body = {"order_ref": "PO-1", "buyer_id": MARKET, "from_city": "Nicosia", "to_city": "Nicosia",
            "lines": [{"description": "x", "quantity_ordered": 1, "unit_price_cents": 100}]}
    did = call("POST", "/deliveries", BAKERY, body).json()["id"]
    assert receive(did, "x", [1]).json()["error"]["code"] == "TAG_NOT_ACTIVE"


def test_reset_clears_deliveries():
    delivery()
    assert len(call("GET", "/deliveries", BAKERY).json()) == 1
    store.reset()
    assert call("GET", "/deliveries", BAKERY).json() == []


def test_non_ascii_tag_ref_is_refused_not_a_crash():
    store.reset()
    did, ref = delivery()
    assert receive(did, "\u00e9", [50]).status_code == 403
    assert receive(did, ref, [50]).status_code in (200, 201), "the real tag still works"
