"""Debt circles clear by themselves as soon as an approval closes one."""
from datetime import timedelta

import pytest

from app.core import service
from app.core.store import store


@pytest.fixture(autouse=True)
def auto_on(monkeypatch):
    monkeypatch.setenv("PAYOTO_AUTO_CLEARING", "on")
    store.reset()
    yield
    store.reset()


def bill(seller, buyer, cents):
    inv = service.issue_invoice(seller, f"B-{seller}-{buyer}-{cents}", buyer, cents, store.today() + timedelta(days=30))
    return service.approve_invoice(buyer, inv["id"])


def test_the_approval_that_closes_a_circle_clears_it():
    a = bill("biz_mill", "biz_bakery", 284_000)      # Eleni owes Stonegrind
    b = bill("biz_city", "biz_mill", 146_000)        # Stonegrind owes City Services
    assert not any(e["type"] == "clearing.done" for e in store.events)
    c = bill("biz_bakery", "biz_city", 197_500)      # City Services owes Eleni: the circle closes
    done = [e for e in store.events if e["type"] == "clearing.done"]
    assert len(done) == 1 and done[0]["payload"]["amount_cents"] == 146_000
    assert done[0]["payload"]["by"] == "payoto-auto"
    assert store.invoices[b["id"]]["cleared_cents"] == 146_000
    assert store.invoices[a["id"]]["cleared_cents"] == 146_000
    assert store.invoices[c["id"]]["cleared_cents"] == 146_000


def test_no_circle_no_clearing():
    bill("biz_mill", "biz_bakery", 100_000)
    bill("biz_city", "biz_mill", 50_000)
    assert not any(e["type"] == "clearing.done" for e in store.events)


def test_switch_off(monkeypatch):
    monkeypatch.setenv("PAYOTO_AUTO_CLEARING", "off")
    bill("biz_mill", "biz_bakery", 100_000)
    bill("biz_city", "biz_mill", 100_000)
    bill("biz_bakery", "biz_city", 100_000)
    assert not any(e["type"] == "clearing.done" for e in store.events)


def test_everyone_in_the_circle_is_told():
    from app.core import notifications
    bill("biz_mill", "biz_bakery", 284_000)
    bill("biz_city", "biz_mill", 146_000)
    bill("biz_bakery", "biz_city", 197_500)
    for org in ("biz_bakery", "biz_mill", "biz_city"):
        notes = [n for n in notifications.for_org(org) if n["kind"] == "clearing.done"]
        assert len(notes) == 1 and "€1,460.00" in notes[0]["title"] and "no cash moved" in notes[0]["text"]
    assert not [n for n in notifications.for_org("biz_market") if n["kind"] == "clearing.done"]
