"""Jinius sync with a faked adapter: changes made in the Jinius portal flow into the ledger."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.adapters import jinius
from app.core.store import store
from app.integrations import sync
from app.main import app

client = TestClient(app)
BAKERY, MARKET = "biz_bakery", "biz_market"
NOW = datetime(2026, 11, 27, 10, 30, tzinfo=timezone.utc)


class FakeJinius:
    """Holds what changed_since returns, and records every call."""

    def __init__(self):
        self.docs: dict[tuple[str, str], list[dict]] = {}
        self.calls: list[tuple[str, str, str]] = []
        self.approve_calls: list[str] = []

    def changed_since(self, org_id, side, since_utc, page=1):
        self.calls.append((org_id, side, since_utc))
        docs = self.docs.get((org_id, side), [])
        return {"documents": docs, "pageResponse": {"currentPage": 1, "totalPages": 1, "totalItems": len(docs)}}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    store.reset()
    sync.reset()
    f = FakeJinius()
    monkeypatch.setattr(jinius, "configured", lambda org: org in (BAKERY, MARKET))
    monkeypatch.setattr(jinius, "changed_since", f.changed_since)
    real_approve = jinius.approve_invoice

    def approve(ref, buyer):
        if not jinius._local_only.get():  # a real Jinius write would happen here
            f.approve_calls.append(ref)
        return real_approve(ref, buyer)

    monkeypatch.setattr(jinius, "approve_invoice", approve)
    return f


def call(method, path, who=BAKERY, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


def issued(number="SYNC-1", amount=800_000):
    due = (date.today() + timedelta(days=60)).isoformat()
    r = call("POST", "/invoices", BAKERY, {"number": number, "buyer_id": MARKET, "amount_cents": amount,
                                           "due_date": due})
    assert r.status_code == 201
    return r.json()


def test_approval_in_jinius_approves_locally(fake):
    inv = issued()
    fake.docs[(MARKET, "payable")] = [{"id": inv["external_ref"], "status": "Approved"}]
    fake.docs[(BAKERY, "receivable")] = [{"id": inv["external_ref"], "status": "Approved"}]

    result = sync.sync_once(now=NOW)

    assert result["ok"] and result["counts"]["approved"] == 1 and result["counts"]["documents"] == 1
    local = store.invoices[inv["id"]]
    assert local["status"] == "APPROVED" and local["receivable_id"]
    held = call("GET", f"/receivables/{local['receivable_id']}/positions").json()
    assert [(p["holder"], p["amount_cents"]) for p in held] == [(BAKERY, 800_000)]
    assert fake.approve_calls == [], "already approved in Jinius: must not call approve again"
    assert any(e["type"] == "jinius.synced" for e in store.events)

    # a second run sees the same document and changes nothing
    again = sync.sync_once(now=NOW + timedelta(minutes=5))
    assert again["counts"]["approved"] == 0 and again["counts"]["unchanged"] == 1


def test_rejection_and_void_close_waiting_invoices(fake):
    rejected, voided = issued("SYNC-R"), issued("SYNC-V")
    fake.docs[(MARKET, "payable")] = [{"id": rejected["external_ref"], "status": "Rejected"}]
    fake.docs[(BAKERY, "receivable")] = [{"id": voided["external_ref"], "status": "Voided"}]

    result = sync.sync_once(now=NOW)

    assert result["counts"]["rejected"] == 1 and result["counts"]["voided"] == 1
    assert store.invoices[rejected["id"]]["status"] == "REJECTED"
    assert store.invoices[voided["id"]]["status"] == "VOIDED"
    assert not store.receivables
    r = call("POST", f"/invoices/{rejected['id']}/approve", MARKET)
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_ISSUED"


def test_paid_in_jinius_is_recorded_without_moving_money(fake):
    inv = issued()
    call("POST", f"/invoices/{inv['id']}/approve", MARKET)
    rcv = store.invoices[inv["id"]]["receivable_id"]
    fake.docs[(BAKERY, "receivable")] = [{"id": inv["external_ref"], "status": "Paid"}]

    result = sync.sync_once(now=NOW)

    assert result["counts"]["paid_externally"] == 1
    assert store.receivables[rcv]["status"] == "OPEN"
    assert [p["status"] for p in store.positions.values()] == ["ACTIVE"]
    assert [e["type"] for e in store.events].count("jinius.paid_externally") == 1
    sync.sync_once(now=NOW + timedelta(minutes=5))
    assert [e["type"] for e in store.events].count("jinius.paid_externally") == 1


def test_cursor_advances(fake):
    first = sync.sync_once(now=NOW)
    assert first["since"] == "2026-11-26 10:30"
    assert first["cursor"] == "2026-11-27 10:29"
    sync.sync_once(now=NOW + timedelta(minutes=10))
    assert {since for _, _, since in fake.calls[-4:]} == {"2026-11-27 10:29"}
    assert sync.state["cursor"] == "2026-11-27 10:39"
    assert {(org, side) for org, side, _ in fake.calls} == {
        (BAKERY, "receivable"), (BAKERY, "payable"), (MARKET, "receivable"), (MARKET, "payable")}


def test_cursor_holds_when_jinius_fails(fake, monkeypatch):
    sync.sync_once(now=NOW)

    def broken(*_args, **_kwargs):
        raise jinius._external_error("Jinius unreachable: test")

    monkeypatch.setattr(jinius, "changed_since", broken)
    result = sync.sync_once(now=NOW + timedelta(minutes=10))
    assert not result["ok"] and result["errors"]
    assert sync.state["cursor"] == "2026-11-27 10:29"
    assert sync.status()["last_error"]["errors"]


def test_unknown_external_ids_are_ignored(fake):
    inv = issued()
    fake.docs[(MARKET, "payable")] = [{"id": "not-ours-123", "status": "Approved"},
                                      {"id": "not-ours-456", "status": "Rejected"}]

    result = sync.sync_once(now=NOW)

    assert result["ok"] and result["counts"]["ignored"] == 2 and result["counts"]["approved"] == 0
    assert store.invoices[inv["id"]]["status"] == "ISSUED"


def test_routes(fake):
    inv = issued()
    fake.docs[(MARKET, "payable")] = [{"id": inv["external_ref"], "status": "Approved"}]

    # A company cannot start a sync of every company; the bank can.
    assert call("POST", "/integrations/jinius/sync", MARKET).status_code == 403
    r = call("POST", "/integrations/jinius/sync", "bank", key="sync-1")
    assert r.status_code == 200 and r.json()["counts"]["approved"] == 1
    assert call("POST", "/integrations/jinius/sync", "bank", key="sync-1").json() == r.json()

    s = call("GET", "/integrations/status", "bank").json()
    assert s["jinius_mode"] == "mock"
    assert s["configured_companies"] == [MARKET, BAKERY]
    assert s["last_sync_at"] and s["last_result"]["ok"] and s["last_error"] is None
    assert s["poll_seconds"] is None
    # A company sees only its own row; without a login only the modes and the last sync time.
    mine = call("GET", "/integrations/status", BAKERY).json()
    assert mine["configured_companies"] == [BAKERY] and "last_result" not in mine and "cursor" not in mine
    anon = client.get("/api/v1/integrations/status").json()
    assert anon["last_sync_at"] and "configured_companies" not in anon and "last_result" not in anon

    assert call("POST", "/integrations/jinius/sync", "nobody").status_code == 401


def test_polling_is_off_outside_sandbox(monkeypatch):
    monkeypatch.setenv("PAYOTO_JINIUS_POLL_SECONDS", "30")
    assert sync.poll_seconds() is None
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    assert sync.poll_seconds() == 30


def test_local_only_skips_the_jinius_write(monkeypatch):
    monkeypatch.setenv("JINIUS_MODE", "sandbox")

    def no_network(*_args, **_kwargs):
        raise AssertionError("Jinius must not be called")

    monkeypatch.setattr(jinius, "_send", no_network)
    monkeypatch.setattr(jinius, "_token", lambda org: "test-token")
    with jinius.local_only():
        jinius.approve_invoice("abc", MARKET)
    with pytest.raises(AssertionError):
        jinius.approve_invoice("abc", MARKET)


def test_app_starts_with_the_integrations_lifespan(fake):
    with TestClient(app) as c:
        assert c.get("/health").json()["ok"]


def test_in_review_in_jinius_counts_as_approved(fake):
    inv = issued()
    fake.docs[(MARKET, "payable")] = [{"id": inv["external_ref"], "status": "InReview"}]
    result = sync.sync_once(now=NOW)
    assert result["counts"]["approved"] == 1
    assert store.invoices[inv["id"]]["status"] == "APPROVED"


def test_missing_jinius_setup_names_the_company(monkeypatch):
    # The dashboard shows this message as it is, so it names the company, not the org id.
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    monkeypatch.delenv("JINIUS_MILL_CLIENT_ID", raising=False)
    monkeypatch.delenv("JINIUS_MILL_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(jinius, "_tokens", {})

    def no_network(*_args, **_kwargs):
        raise AssertionError("Jinius must not be called")

    monkeypatch.setattr(jinius, "_send", no_network)
    with pytest.raises(jinius.AppError) as e:
        jinius.submit_invoice("FLOUR-1", "biz_mill", BAKERY, 300_000, "2027-01-01", "flour")
    assert e.value.status == 502 and e.value.message.startswith("Jinius is not set up for Stonegrind Flour")
    with pytest.raises(jinius.AppError) as e:
        jinius._company("biz_farmer")
    assert e.value.message.startswith("Jinius is not set up for Hillside Farm")
