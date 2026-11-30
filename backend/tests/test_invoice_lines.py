"""Invoice lines with VAT, the invoice PDF, saved invoice formats and the Jinius payload. Mock Jinius only."""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.adapters import boc, jinius
from app.core import invoice_lines, service
from app.core.store import store
from app.main import app
from app.receipt import service as receipt
from app.shared.auth import DEMO_USERS, issue_token

client = TestClient(app)
BAKERY, MILL, MARKET, CITY, BANK = "biz_bakery", "biz_mill", "biz_market", "biz_city", "bank"
DUE = (date.today() + timedelta(days=60)).isoformat()


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def call(method, path, who, json=None, headers=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who, **(headers or {})}, json=json)


def line(description="Bread crates", quantity=50, unit="Boxes", unit_price_cents=16_000, vat="None", **extra):
    return {"description": description, "quantity": quantity, "unit": unit,
            "unit_price_cents": unit_price_cents, "vat": vat, **extra}


def issue(lines=None, amount=None, number="INV-L1", who=BAKERY, buyer=MARKET):
    body = {"number": number, "buyer_id": buyer, "due_date": DUE}
    if lines is not None:
        body["lines"] = lines
    if amount is not None:
        body["amount_cents"] = amount
    return call("POST", "/invoices", who, body)


# ---- the math -------------------------------------------------------------

def test_vat_rounds_half_up_per_line():
    priced, net, vat = invoice_lines.price([
        line(quantity=1, unit_price_cents=150, vat="19"),       # 28.5 -> 29 (banker's rounding would give 28)
        line(quantity="2.5", unit_price_cents=333, vat="5"),    # net 832.5 -> 833, VAT 41.65 -> 42
        line(quantity="0.125", unit_price_cents=100, vat="3"),  # net 12.5 -> 13, VAT 0.39 -> 0
        line(quantity=3, unit_price_cents=1000, vat="Exempted"),
    ])
    assert [(p["line_net_cents"], p["line_vat_cents"]) for p in priced] == [(150, 29), (833, 42), (13, 0), (3000, 0)]
    assert (net, vat) == (3996, 71)
    assert priced[1]["quantity"] == 2.5 and priced[0]["quantity"] == 1 and priced[0]["code"] == "ITEM"


def test_issue_by_lines_sets_total_net_and_vat():
    r = issue([line(), line("Croissants", quantity=200, unit="Pieces", unit_price_cents=95, vat="9", code="CRS")])
    assert r.status_code == 201, r.text
    inv = r.json()
    assert (inv["net_cents"], inv["vat_cents"], inv["amount_cents"]) == (819_000, 1_710, 820_710)
    assert inv["lines"][1] == {"description": "Croissants", "code": "CRS", "quantity": 200, "unit": "Pieces",
                               "unit_price_cents": 95, "vat": "9", "line_net_cents": 19_000, "line_vat_cents": 1_710}
    assert inv["pdf_url"] == f"/api/v1/invoices/{inv['id']}/pdf"
    assert inv["pdf_file_id"].startswith("mock-pdf-")


def test_amount_matching_the_lines_is_accepted_and_a_different_one_refused():
    assert issue([line(vat="19")], amount=952_000).status_code == 201
    r = issue([line(vat="19")], amount=800_000, number="INV-L2")
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "AMOUNT_MISMATCH" and err["details"]["total_cents"] == 952_000
    assert len(store.invoices) == 1


def test_lines_or_amount_required_and_lines_validated():
    assert issue().json()["error"]["code"] == "INVALID_INVOICE"
    assert issue([line(unit="Crates")]).status_code == 422
    assert issue([line(vat="20")]).status_code == 422
    assert issue([line(quantity=0)]).status_code == 422
    assert issue([line(quantity=1.2345)]).status_code == 422
    assert issue([line(description="")]).status_code == 422
    assert issue([line()] * 51).status_code == 422
    assert issue([line(unit_price_cents=0)]).json()["error"]["code"] == "INVALID_INVOICE"  # total must be positive
    assert store.invoices == {}


def test_amount_only_invoice_keeps_the_old_shape():
    r = issue(amount=800_000)
    assert r.status_code == 201
    inv = r.json()
    assert (inv["net_cents"], inv["vat_cents"], inv["amount_cents"]) == (800_000, 0, 800_000)
    assert inv["lines"] == [invoice_lines.legacy_line(800_000)]
    listed = call("GET", "/invoices", BAKERY).json()
    assert listed[0]["lines"] == inv["lines"] and listed[0]["pdf_url"] == inv["pdf_url"]


def test_invoice_total_limit_covers_amounts_lines_and_vat(monkeypatch):
    submitted = []
    monkeypatch.setattr(jinius, "submit_invoice", lambda *args, **kwargs: submitted.append(args[3]) or "mock-invoice")
    maximum = invoice_lines.MAX_TOTAL_CENTS
    oversized = [
        issue(amount=10**30),
        issue([line(quantity=2, unit_price_cents=maximum)]),
        issue([line(quantity=1, unit_price_cents=maximum, vat="19")]),
        issue([line(quantity=1, unit_price_cents=maximum // 2 + 1)] * 2),
    ]
    for response in oversized:
        assert response.status_code == 422
        assert "at most €1,000,000" in response.json()["error"]["message"]
    assert not submitted and not store.invoices
    assert issue([line(quantity=1, unit_price_cents=maximum)]).status_code == 201
    assert submitted == [maximum]


def test_old_saved_invoice_without_lines_gets_a_view():
    store.invoices["inv_9999"] = {"id": "inv_9999", "number": "OLD-1", "seller_id": BAKERY, "buyer_id": MARKET,
                                  "amount_cents": 50_000, "due_date": DUE, "status": "ISSUED",
                                  "external_ref": "mock-old", "receivable_id": None}
    inv = call("GET", "/invoices", MARKET).json()[0]
    assert (inv["net_cents"], inv["vat_cents"], len(inv["lines"])) == (50_000, 0, 1)
    assert call("GET", "/invoices/inv_9999/pdf", MARKET).status_code == 200


def test_approve_returns_the_view():
    inv = issue([line(vat="5")]).json()
    r = call("POST", f"/invoices/{inv['id']}/approve", MARKET)
    assert r.status_code == 200 and r.json()["vat_cents"] == 40_000 and r.json()["receivable_id"]
    # the e-cheque is for the total the buyer owes, VAT included
    assert store.receivables[r.json()["receivable_id"]]["face_cents"] == 840_000


@pytest.mark.parametrize("buyer,user_id", [("biz_farmer", "u_farmer"), ("biz_hotel", "u_hotel_approver")])
def test_unmapped_companies_can_receive_and_pay_demo_invoices(buyer, user_id, monkeypatch):
    monkeypatch.setenv("PAYOTO_DEMO_BANK", "1")  # bank-staff demo login is off by default outside mock mode
    for name, value in {"JINIUS_MODE": "sandbox", "BOC_MODE": "sandbox", "PAYOTO_OPEN_DEMO": "1",
                        "PAYOTO_SECRET_KEY": "invoice-test-signing-key"}.items():
        monkeypatch.setenv(name, value)

    def external_call(*args, **kwargs):
        pytest.fail("A PAYOTO demo invoice must not call Jinius or Bank of Cyprus")

    monkeypatch.setattr(jinius, "_send", external_call)
    monkeypatch.setattr(boc, "pay", external_call)

    def demo_headers(user):
        result = client.post("/api/v1/auth/demo-login", json={"user_id": user})
        assert result.status_code == 200
        return {"Authorization": f"Bearer {result.json()['token']}"}

    seller = demo_headers("u_bakery_owner")
    buyer_headers = demo_headers(user_id)
    real_seller = {"Authorization": f"Bearer {issue_token(DEMO_USERS['u_bakery_owner'])}"}
    body = {"number": "DEMO-1", "buyer_id": buyer, "lines": [line()], "due_date": DUE}
    r = client.post("/api/v1/invoices", headers=real_seller, json={**body, "demo": True})
    assert r.json()["error"]["code"] == "JINIUS_COMPANY_UNAVAILABLE"
    assert not store.invoices

    channels = {o["org_id"]: o.get("invoice_channel") for o in client.get("/api/v1/orgs", headers=seller).json()}
    assert channels[buyer] == "demo" and channels[MARKET] == "jinius"
    r = client.post("/api/v1/invoices", headers=seller, json=body)
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["demo_only"] and inv["external_ref"] is None and "pdf_file_id" not in inv
    assert b"PAYOTO demo invoice" in client.get(inv["pdf_url"], headers=buyer_headers).content
    approved = client.post(f"/api/v1/invoices/{inv['id']}/approve", headers=buyer_headers).json()
    assert approved["status"] == "APPROVED" and not approved["bank_backed"]
    rid = approved["receivable_id"]
    bank = demo_headers("u_bank_operator")
    assert client.get("/api/v1/bank/overview", headers=bank).json()["open_receivables"] == 0
    assert client.get("/api/v1/bank/claims", headers=bank).json() == []
    r = client.post(f"/api/v1/receivables/{rid}/quote", headers=seller, json={"amount_cents": inv["amount_cents"]})
    assert r.json()["error"]["code"] == "DEMO_INVOICE"

    history = len(store.buyer_history.get(buyer, []))
    store.clock = date.fromisoformat(DUE)
    r = client.post("/api/v1/settlements", headers=buyer_headers,
                    json={"receivable_id": rid, "amount_cents": inv["amount_cents"]})
    assert r.status_code == 201 and r.json()["payment"]["demo_only"]
    assert store.invoices[inv["id"]]["status"] == "PAID"
    assert len(store.buyer_history.get(buyer, [])) == history


# ---- PDF ------------------------------------------------------------------

def test_pdf_for_seller_buyer_and_bank_only():
    inv = issue([line(), line("Rye loaves", quantity=12, unit="Pieces", unit_price_cents=350, vat="19")]).json()
    path = f"/invoices/{inv['id']}/pdf"
    for who in (BAKERY, MARKET, BANK):
        r = call("GET", path, who)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert r.content.startswith(b"%PDF-1.4") and r.content.rstrip().endswith(b"%%EOF")
        assert b"Invoice INV-L1" in r.content and b"Rye loaves" in r.content and b"8,049.98" in r.content
    assert call("GET", path, MILL).status_code == 403
    assert call("GET", "/invoices/inv_nope/pdf", BAKERY).status_code == 404
    assert client.get("/api/v1" + path).status_code == 401


def test_fifty_lines_fit_on_the_page():
    inv = issue([line(f"Item {i}", quantity=1, unit_price_cents=100) for i in range(50)]).json()
    content = call("GET", f"/invoices/{inv['id']}/pdf", BAKERY).content
    assert b"Item 49" in content and b"Total due" in content


def test_pdf_attach_failure_does_not_fail_the_invoice(monkeypatch):
    def broken(*_a, **_k):
        raise jinius.AppError(502, "EXTERNAL_SERVICE_ERROR", "Jinius attachPdf failed")
    monkeypatch.setattr(jinius, "attach_pdf", broken)
    r = issue([line()])
    assert r.status_code == 201 and r.json()["pdf_error"] == "Jinius attachPdf failed"
    assert store.events[-1]["type"] == "jinius.mirror_failed"
    assert call("GET", f"/invoices/{r.json()['id']}/pdf", BAKERY).status_code == 200


# ---- Jinius payload -------------------------------------------------------

def _capture(monkeypatch):
    sent = []
    monkeypatch.setattr(jinius, "mode", lambda: "sandbox")
    monkeypatch.setattr(jinius, "_token", lambda org: "t")

    def fake_send(method, path, token=None, body=None, content_type="application/json"):
        sent.append({"path": path, "body": body, "content_type": content_type})
        return {"id": "11111111-2222-3333-4444-555555555555"} if path == "/v3/invoices" else {"fileId": "f-1"}
    monkeypatch.setattr(jinius, "_send", fake_send)
    return sent


def test_jinius_gets_real_line_items_with_vat(monkeypatch):
    sent = _capture(monkeypatch)
    inv = service.issue_invoice(BAKERY, "INV-J1", MARKET, None, date.today() + timedelta(days=30), [
        line(), line("Flour", quantity="2.5", unit="Kilos", unit_price_cents=120, vat="19", code="FLR")])
    payload = json.loads(sent[0]["body"])
    assert sent[0]["path"] == "/v3/invoices"
    assert payload["lineItems"] == [
        {"code": "ITEM", "description": "Bread crates", "quantity": 50, "unit": "Boxes", "price": 160.0,
         "discountPercentage": 0, "discount": 0, "taxPercentage": "None", "taxAmount": 0.0, "lineTotal": 8000.0},
        {"code": "FLR", "description": "Flour", "quantity": 2.5, "unit": "Kilos", "price": 1.2,
         "discountPercentage": 0, "discount": 0, "taxPercentage": "NineteenPercent", "taxAmount": 0.57,
         "lineTotal": 3.57}]   # Jinius: lineTotal includes the line's VAT (checked in the sandbox)
    assert (payload["net"], payload["vatAmount"], payload["totalAmount"], payload["initial"]) == (
        8003.0, 0.57, 8003.57, 8003.0)   # initial is the total before VAT
    assert inv["amount_cents"] == 800_357
    # then the PDF goes to attachPdf as the seller
    assert sent[1]["path"] == "/v3/invoices/11111111-2222-3333-4444-555555555555/attachPdf"
    assert sent[1]["content_type"].startswith("multipart/form-data") and b"%PDF-1.4" in sent[1]["body"]
    assert inv["pdf_file_id"] == "f-1"


def test_amount_only_payload_is_unchanged(monkeypatch):
    sent = _capture(monkeypatch)
    service.issue_invoice(BAKERY, "INV-J2", MARKET, 800_000, date.today() + timedelta(days=30))
    payload = json.loads(sent[0]["body"])
    assert payload["lineItems"] == [{"code": "GOODS", "description": "Delivered goods", "quantity": 1,
                                     "unit": "Pieces", "price": 8000.0, "discountPercentage": 0, "discount": 0,
                                     "taxPercentage": "None", "taxAmount": 0, "lineTotal": 8000.0}]
    assert (payload["net"], payload["vatAmount"], payload["totalAmount"]) == (8000.0, 0, 8000.0)


# The Jinius LineItem enums as published in the vendor's API docs (not shipped here).
JINIUS_TAX_ENUM = {"None", "Exempted", "ThreePercent", "FivePercent", "NinePercent", "NineteenPercent"}
JINIUS_UNIT_ENUM = {"Boxes", "Kilos", "Pieces", "Litres", "Activity", "Months", "Days", "Hours"}


def test_every_vat_code_maps_to_a_jinius_tax_value():
    assert set(invoice_lines.JINIUS_TAX.values()) == JINIUS_TAX_ENUM
    assert set(invoice_lines.UNITS) == JINIUS_UNIT_ENUM


# ---- templates ------------------------------------------------------------

def test_templates_crud_and_isolation():
    body = {"name": "Weekly bread", "buyer_id": MARKET, "terms_days": 60,
            "lines": [line(), line("Croissants", quantity="1.5", unit="Kilos", unit_price_cents=900, vat="9")]}
    r = call("POST", "/invoice-templates", BAKERY, body)
    assert r.status_code == 201, r.text
    t = r.json()
    assert set(t) == {"id", "name", "buyer_id", "terms_days", "lines"}
    assert t["lines"][0] == {"description": "Bread crates", "code": "ITEM", "quantity": 50, "unit": "Boxes",
                             "unit_price_cents": 16_000, "vat": "None"}
    assert t["lines"][1]["quantity"] == 1.5
    minimal = call("POST", "/invoice-templates", BAKERY, {"name": "Any", "lines": [line()]}).json()
    assert (minimal["buyer_id"], minimal["terms_days"]) == (None, None)

    assert [x["id"] for x in call("GET", "/invoice-templates", BAKERY).json()] == [t["id"], minimal["id"]]
    assert call("GET", "/invoice-templates", MILL).json() == []
    assert call("GET", "/invoice-templates", BANK).json() == []
    assert call("DELETE", f"/invoice-templates/{t['id']}", MILL).status_code == 404   # not yours
    assert call("DELETE", f"/invoice-templates/{t['id']}", BAKERY).json() == {"ok": True, "id": t["id"]}
    assert call("DELETE", f"/invoice-templates/{t['id']}", BAKERY).status_code == 404
    assert [x["id"] for x in call("GET", "/invoice-templates", BAKERY).json()] == [minimal["id"]]


def test_template_validation_and_who_may_write():
    ok = {"name": "X", "lines": [line()]}
    assert call("POST", "/invoice-templates", BAKERY, {**ok, "lines": []}).status_code == 422
    assert call("POST", "/invoice-templates", BAKERY, {**ok, "terms_days": 0}).status_code == 422
    assert call("POST", "/invoice-templates", BAKERY, {**ok, "buyer_id": BAKERY}).json()["error"]["code"] == "INVALID_BUYER"
    assert call("POST", "/invoice-templates", BANK, ok).status_code == 403
    token = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bank_analyst"}).json()["token"]
    r = client.post("/api/v1/invoice-templates", json=ok, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert client.get("/api/v1/invoice-templates", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_templates_survive_a_snapshot(tmp_path, monkeypatch):
    from app.core import persist
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(tmp_path / "state.sqlite"))
    t = call("POST", "/invoice-templates", BAKERY, {"name": "Kept", "lines": [line()]}).json()
    persist.save(store)
    store.reset()
    assert call("GET", "/invoice-templates", BAKERY).json() == []
    persist.load(store)
    assert call("GET", "/invoice-templates", BAKERY).json() == [t]


# ---- receipt flow ---------------------------------------------------------

def test_receipt_invoice_carries_the_accepted_lines():
    d = call("POST", "/deliveries", BAKERY, {
        "order_ref": "PO-9", "buyer_id": MARKET, "due_days": 60, "from_city": "Limassol", "to_city": "Nicosia",
        "lines": [{"description": "Bread crates", "quantity_ordered": 52, "unit_price_cents": 16_000},
                  {"description": "Baguettes", "quantity_ordered": 10, "unit_price_cents": 250},
                  {"description": "Cake boxes", "quantity_ordered": 1, "unit_price_cents": 1_000}]}).json()
    d = call("POST", f"/deliveries/{d['id']}/activate", BAKERY).json()
    receipt.age_delivery(d["id"], 60)
    ref = d["tag_url"].rsplit("/", 1)[1]
    r = call("POST", f"/deliveries/{d['id']}/receipt", MARKET, {"tag_ref": ref, "accepted": [50, 10, 0]})
    assert r.status_code == 200, r.text
    assert r.json()["accepted_total_cents"] == 802_500
    inv = service.invoice_view(store.invoices[r.json()["invoice_id"]])
    assert inv["amount_cents"] == inv["net_cents"] == 802_500 and inv["vat_cents"] == 0
    assert [(ln["description"], ln["quantity"], ln["unit"], ln["unit_price_cents"], ln["vat"]) for ln in inv["lines"]] == [
        ("Bread crates", 50, "Boxes", 16_000, "None"), ("Baguettes", 10, "Pieces", 250, "None")]


def test_released_receipt_also_carries_lines():
    d = call("POST", "/deliveries", BAKERY, {
        "order_ref": "PO-10", "buyer_id": MARKET, "due_days": 30, "from_city": "Limassol", "to_city": "Nicosia",
        "lines": [{"description": "Bread crates", "quantity_ordered": 52, "unit_price_cents": 16_000}]}).json()
    d = call("POST", f"/deliveries/{d['id']}/activate", BAKERY).json()
    ref = d["tag_url"].rsplit("/", 1)[1]
    held = call("POST", f"/deliveries/{d['id']}/receipt", MARKET, {"tag_ref": ref, "accepted": [40]}).json()
    assert held["status"] == "REVIEW_REQUIRED"
    out = receipt.review_delivery(d["id"], True)
    inv = store.invoices[out["invoice_id"]]
    assert inv["amount_cents"] == 640_000 and inv["lines"][0]["quantity"] == 40 and inv["lines"][0]["unit"] == "Boxes"
