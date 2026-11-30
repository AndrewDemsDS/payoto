from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from payhelp import open_pay
from app.adapters import boc, jinius
from app.core import external, persist, service
from app.core.store import store
from app.main import app
from app.shared.errors import AppError


@pytest.fixture(autouse=True)
def new_ledger(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")  # these tests cover other safeguards; the model has its own
    store.reset()
    yield
    store.reset()


def approved_invoice():
    invoice = service.issue_invoice("biz_bakery", "FINANCE-1", "biz_market", 80_000,
                                    store.today() + timedelta(days=30))
    return service.approve_invoice("biz_market", invoice["id"])


def create_quote(invoice, amount=60_000):
    return service.create_quote("biz_bakery", invoice["receivable_id"], amount)


def test_externally_paid_invoice_blocks_existing_and_new_quotes():
    invoice = approved_invoice()
    quote = create_quote(invoice)
    external.paid_in_jinius(invoice["id"])
    for action in (lambda: create_quote(invoice), lambda: service.confirm_quote("biz_bakery", quote["id"])):
        with pytest.raises(AppError) as exc:
            action()
        assert exc.value.code == "PAID_EXTERNALLY"


def test_concurrent_reservations_cannot_overbook():
    invoice = approved_invoice()
    quotes = [create_quote(invoice), create_quote(invoice)]

    def reserve(quote):
        try:
            return service.confirm_quote("biz_bakery", quote["id"])["status"]
        except AppError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, quotes)) == ["INSUFFICIENT_AVAILABLE_FACE", "RESERVED"]
    assert service.buyer_exposure("biz_market")["reserved_cents"] == 60_000


def test_pending_payout_is_reconciled_after_restore_without_resubmission(monkeypatch, tmp_path):
    invoice = approved_invoice()
    quote = create_quote(invoice)
    service.confirm_quote("biz_bakery", quote["id"])
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(tmp_path / "state.sqlite"))
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    monkeypatch.setattr(jinius, "get_invoice", lambda *args: {
        "status": "Approved", "totalAmount": 800, "currency": "EUR", "dueDate": invoice["due_date"],
    })
    attempts = []

    def submit(payer, payouts, reference):
        assert persist.info()["snapshot_count"] == 1
        attempts.append(reference)
        return {"status": "PDNG", "payment_id": "submitted", "ref": "bank-ref"}

    monkeypatch.setattr(boc, "pay", submit)
    with pytest.raises(AppError) as exc:
        service.approve_funding("bank", quote["id"])
    assert exc.value.code == "BANK_PAYMENT_UNCONFIRMED"
    assert store.quotes[quote["id"]]["status"] == "RESERVED"
    assert service.buyer_exposure("biz_market")["funded_cents"] == 0
    store.reset()
    persist.load(store)

    def completed(reference):
        assert reference == attempts[0]
        return {"status": "CPLT", "ref": "bank-ref"}

    monkeypatch.setattr(boc, "group_payment_status", completed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: service.approve_funding("bank", quote["id"]), range(2)))
    assert all(result["status"] == "FUNDED" for result in results)
    assert len(attempts) == 1
    assert service.buyer_exposure("biz_market")["funded_cents"] == 60_000


def test_pending_settlement_leaves_positions_active_and_does_not_update_jinius(monkeypatch):
    invoice = approved_invoice()
    called = []
    monkeypatch.setattr(boc, "pay", lambda *args: {"status": "AUTH"})
    monkeypatch.setattr(jinius, "mark_paid", lambda *args, **kwargs: called.append(args))
    with pytest.raises(AppError) as exc:
        open_pay(invoice["receivable_id"])
        service.settle("biz_market", invoice["receivable_id"], 80_000)
    assert exc.value.code == "BANK_PAYMENT_UNCONFIRMED"
    assert store.receivables[invoice["receivable_id"]]["status"] == "OPEN"
    assert not called


def test_matured_quote_cannot_fund_and_late_invoice_cannot_auto_settle():
    invoice = approved_invoice()
    quote = create_quote(invoice)
    service.confirm_quote("biz_bakery", quote["id"])
    store.clock = store.today() + timedelta(days=31)
    with pytest.raises(AppError) as exc:
        service.approve_funding("bank", quote["id"])
    assert exc.value.code == "QUOTE_EXPIRED"
    with pytest.raises(AppError) as exc:
        open_pay(invoice["receivable_id"])
        service.settle("biz_market", invoice["receivable_id"], 80_000)
    assert exc.value.code == "LATE_SETTLEMENT_REVIEW"


def test_sandbox_requires_keyed_demo_login_and_a_signed_token(monkeypatch):
    monkeypatch.setenv("PAYOTO_DEMO_BANK", "1")  # bank-staff demo login is off by default outside mock mode
    monkeypatch.delenv("PAYOTO_OPEN_DEMO", raising=False)
    monkeypatch.setenv("BOC_MODE", "sandbox")
    monkeypatch.setenv("PAYOTO_SECRET_KEY", "test-signing-key")
    monkeypatch.setenv("PAYOTO_DEMO_ACCESS_KEY", "test-demo-key")
    client = TestClient(app)
    path = "/api/v1/funding/missing/approve"
    assert client.post(path, headers={"X-Acting-As": "bank"}).status_code == 401
    login = "/api/v1/auth/demo-login"
    assert client.post(login, json={"user_id": "u_bank_operator"}).status_code == 401
    token = client.post(login, json={"user_id": "u_bank_operator", "access_key": "test-demo-key"}).json()["token"]
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}).status_code == 404
