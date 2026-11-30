"""Bank of Cyprus wiring. Mock by default; live reads with BOC_LIVE=1 (never pays)."""
from payhelp import open_pay
import os

import pytest
from fastapi.testclient import TestClient

from app.adapters import boc
from app.core.store import store
from app.main import app
from app.shared.env import load_env

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


def hero_to_funded():
    from datetime import date, timedelta
    store.reset()
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = call("POST", "/invoices", "biz_bakery", {"number": "PAYOTO-B1", "buyer_id": "biz_market",
                                                   "amount_cents": 800_000, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", "biz_market").json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": 500_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery")
    return rcv, call("POST", f"/funding/{q['id']}/approve", "bank").json()


def test_funding_pays_the_supplier_through_the_bank():
    _, q = hero_to_funded()
    assert q["status"] == "FUNDED"
    assert q["payout"]["status"] == "CPLT" and q["payout"]["payment_id"].startswith("mock-boc-")


def test_settlement_pays_holders_through_the_bank():
    rcv, _ = hero_to_funded()
    open_pay(rcv)
    stl = call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000}).json()
    assert "allocations" not in stl and stl["paid_to"] == "Bank of Cyprus"  # the buyer sees one payment
    stl = store.settlements[stl["id"]]  # the bank's record
    assert stl["payment"]["status"] == "CPLT"
    assert sorted((a["holder_id"], a["amount_cents"]) for a in stl["allocations"]) == [
        ("bank", 500_000), ("biz_bakery", 300_000)]


def test_bank_refusal_leaves_the_ledger_untouched(monkeypatch):
    rcv, _ = hero_to_funded()
    def refuse(*a, **k):
        raise boc._error("Bank POST /v1/payments/groupPayments returned 400")
    monkeypatch.setattr(boc, "pay", refuse)
    open_pay(rcv)
    r = call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000})
    assert r.status_code == 502
    assert store.receivables[rcv]["status"] == "OPEN"
    assert all(p["status"] == "ACTIVE" for p in store.positions.values() if p["receivable_id"] == rcv)


def test_bank_balances_route():
    rows = call("GET", "/bank/accounts", "bank").json()
    assert {r["org_id"] for r in rows} == set(boc.ACCOUNTS)
    assert call("GET", "/bank/accounts", "biz_bakery").status_code == 403


@pytest.mark.skipif(os.environ.get("BOC_LIVE") != "1", reason="live bank read")
def test_live_accounts_and_balance():
    load_env()
    os.environ["BOC_MODE"] = "sandbox"
    assert len(boc.accounts()) == 6
    assert boc.balance_cents("bank") > 0


def test_retry_after_a_jinius_failure_does_not_pay_twice(monkeypatch):
    from app.adapters import jinius
    rcv, _ = hero_to_funded()
    paid = []
    real_pay = boc.pay
    monkeypatch.setattr(boc, "pay", lambda *a, **k: paid.append(a) or real_pay(*a, **k))
    def fail(*a, **k):
        raise boc._error("Jinius markaspaid returned 400")
    monkeypatch.setattr(jinius, "mark_paid", fail)
    open_pay(rcv)
    assert call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000}).status_code == 502
    monkeypatch.undo()
    monkeypatch.setattr(boc, "pay", lambda *a, **k: paid.append(a) or real_pay(*a, **k))
    open_pay(rcv)
    assert call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000}).status_code == 201
    assert len(paid) == 1


def test_jinius_payment_carries_the_bank_reference(monkeypatch):
    """The Jinius 'paid' record points to the same payment as the bank: referenceNumber = bank ref."""
    from app.adapters import jinius
    rcv, _ = hero_to_funded()
    seen = {}
    real = jinius.mark_paid
    monkeypatch.setattr(jinius, "mark_paid",
                        lambda ref, buyer, cents, reference=None: seen.update(reference=reference) or real(ref, buyer, cents))
    open_pay(rcv)
    stl = call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000}).json()
    assert "allocations" not in stl and stl["paid_to"] == "Bank of Cyprus"  # the buyer sees one payment
    stl = store.settlements[stl["id"]]  # the bank's record
    assert seen["reference"] and seen["reference"] == stl["payment"]["ref"]
