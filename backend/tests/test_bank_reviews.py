"""The bank's two review actions: let a buyer pay an overdue promise, and release or reject a held delivery."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import service
from app.core.store import store
from app.main import app
from app.shared.errors import AppError
from tests.test_receipt import call, delivery, receive

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def bank_post(path):
    return client.post("/api/v1" + path, headers={"X-Acting-As": "bank"})


def overdue_invoice():
    inv = service.issue_invoice("biz_bakery", "LATE-1", "biz_market", 80_000, store.today() + timedelta(days=30))
    inv = service.approve_invoice("biz_market", inv["id"])
    store.clock = store.today() + timedelta(days=35)
    return inv


def test_overdue_payment_waits_for_the_bank_then_goes_through():
    inv = overdue_invoice()
    with pytest.raises(AppError) as exc:
        service.settle("biz_market", inv["receivable_id"], 80_000)
    assert exc.value.code == "LATE_SETTLEMENT_REVIEW"
    r = bank_post(f"/bank/receivables/{inv['receivable_id']}/allow-late")
    assert r.status_code == 200 and r.json()["late_allowed"] is True
    listed = call("GET", "/invoices", "biz_market").json()
    assert any(i["id"] == inv["id"] and i["late_allowed"] for i in listed)
    service.settle("biz_market", inv["receivable_id"], 80_000)
    assert store.receivables[inv["receivable_id"]]["status"] != "OPEN"


def test_allow_late_needs_an_overdue_promise():
    inv = service.approve_invoice("biz_market", service.issue_invoice("biz_bakery", "ON-TIME", "biz_market", 80_000,
                                                                      store.today() + timedelta(days=30))["id"])
    assert bank_post(f"/bank/receivables/{inv['receivable_id']}/allow-late").status_code == 422


def test_held_delivery_can_be_released_into_an_invoice():
    did, ref = delivery(age=0)                      # tapped straight away: held for review
    assert receive(did, ref, [52]).json()["status"] == "REVIEW_REQUIRED"
    r = bank_post(f"/bank/deliveries/{did}/release")
    assert r.status_code == 200 and r.json()["status"] == "RECEIVED"
    invoices = call("GET", "/invoices", "biz_bakery").json()
    assert any(i["amount_cents"] == 52 * 16_000 for i in invoices)
    assert bank_post(f"/bank/deliveries/{did}/release").status_code == 422   # once only


def test_held_delivery_can_be_rejected_without_an_invoice():
    did, ref = delivery(age=0)
    receive(did, ref, [52])
    assert bank_post(f"/bank/deliveries/{did}/reject").json()["status"] == "REJECTED"
    assert call("GET", "/invoices", "biz_bakery").json() == []


def test_only_the_bank_reviews():
    did, ref = delivery(age=0)
    receive(did, ref, [52])
    r = client.post(f"/api/v1/bank/deliveries/{did}/release", headers={"X-Acting-As": "biz_bakery"})
    assert r.status_code == 403
