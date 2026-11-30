"""QA fixes: review quotes reach the bank, rate parts add up, one cleared total, no payment far before due."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import service
from app.core.store import store
from app.main import app
from payhelp import needs_model

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("PAYOTO_ANNUAL_RATE_BPS", raising=False)
    store.reset()
    yield
    store.reset()


def bill_quote(buyer, days, amount=500_000, number="QA-1"):
    due = (store.today() + timedelta(days=days)).isoformat()
    inv = call("POST", "/invoices", "biz_bakery", {"number": number, "buyer_id": buyer,
                                                   "amount_cents": 5_000_001, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", buyer).json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": amount}).json()
    return rcv, q


# ---- bug 3: a quote that needs review reaches the bank -----------------------------------------

@needs_model
def test_review_quote_goes_to_the_bank_and_can_be_approved():
    rcv, q = bill_quote("biz_hotel", 30)
    assert q["verdict"] == "REVIEW_REQUIRED"
    assert call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery").status_code == 422
    assert call("POST", f"/quotes/{q['id']}/review", "biz_market").status_code == 403   # holder only
    r = call("POST", f"/quotes/{q['id']}/review", "biz_bakery")
    assert r.status_code == 200 and r.json()["status"] == "REVIEW_REQUESTED"
    assert any(e["type"] == "funding.review_requested" for e in store.events)
    rows = call("GET", "/bank/funding-queue", "bank").json()
    row = next(x for x in rows if x["quote_id"] == q["id"])
    assert row["needs_review"] is True and row["review_reasons"]
    assert all(isinstance(x, str) for x in row["review_reasons"])
    assert row["proceeds_cents"] > 0
    assert call("POST", f"/funding/{q['id']}/approve", "biz_bakery").status_code == 403
    done = call("POST", f"/funding/{q['id']}/approve", "bank")
    assert done.status_code == 200 and done.json()["status"] == "FUNDED"


@needs_model
def test_review_quote_can_be_declined_with_a_reason():
    _, q = bill_quote("biz_hotel", 30)
    call("POST", f"/quotes/{q['id']}/review", "biz_bakery")
    r = call("POST", f"/bank/funding/{q['id']}/decline", "bank", {"reason": "Too risky"})
    assert r.status_code == 200 and r.json()["status"] == "DECLINED" and r.json()["decline_reason"] == "Too risky"
    assert not any(x["quote_id"] == q["id"] for x in call("GET", "/bank/funding-queue", "bank").json())


def test_eligible_quote_is_not_a_review_and_queue_rows_are_unflagged():
    st = call("POST", "/demo/scenario/approved", "bank").json()
    q = call("POST", f"/receivables/{st['receivable_id']}/quote", "biz_bakery", {"amount_cents": 500_000}).json()
    assert call("POST", f"/quotes/{q['id']}/review", "biz_bakery").status_code == 422   # eligible: just confirm
    call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery")
    row = call("GET", "/bank/funding-queue", "bank").json()[0]
    assert row["needs_review"] is False and row["review_reasons"] == []


# ---- bug 6: the rate parts always add up -------------------------------------------------------

def _sums(q):
    p = q["decision_data"]["pricing"]
    assert p["parts"] and sum(x["bps"] for x in p["parts"]) == p["rate_bps"], p
    assert all(x["label"] and x["name"] for x in p["parts"])
    return p


def test_parts_sum_to_the_rate_normal_medium_and_after_due(monkeypatch):
    st = call("POST", "/demo/scenario/approved", "bank").json()
    rid = st["receivable_id"]
    q = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 500_000}).json()
    assert q["verdict"] == "ELIGIBLE"
    _sums(q)
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM", "0.0")
    monkeypatch.setenv("PAYOTO_ML_V2_HIGH", "1.0")
    m = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 500_000}).json()
    if m["decision_data"].get("lateness_model", {}).get("risk") == "medium":
        assert m["verdict"] == "ELIGIBLE" and _sums(m)["risk_bps"] > 0
    monkeypatch.delenv("PAYOTO_ML_V2_MEDIUM")
    monkeypatch.delenv("PAYOTO_ML_V2_HIGH")
    due = date.fromisoformat(store.receivables[rid]["due_date"])
    call("POST", "/demo/clock", "bank", {"today": (due + timedelta(days=5)).isoformat()})
    a = call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 300_000}).json()
    p = _sums(a)
    assert a["rate_bps"] == p["rate_bps"] and any(x["label"] == "Late surcharge" and x["bps"] == 300 for x in p["parts"])


def test_parts_sum_in_agreed_rate_mode_after_due(monkeypatch):
    monkeypatch.setenv("PAYOTO_RATE_MODE", "agreed")
    st = call("POST", "/demo/scenario/approved", "bank").json()
    rid = st["receivable_id"]
    due = date.fromisoformat(store.receivables[rid]["due_date"])
    call("POST", "/demo/clock", "bank", {"today": (due + timedelta(days=5)).isoformat()})
    _sums(call("POST", f"/receivables/{rid}/quote", "biz_bakery", {"amount_cents": 300_000}).json())


@needs_model
def test_review_quote_pricing_parts_sum():
    _, q = bill_quote("biz_hotel", 30)
    assert q["verdict"] == "REVIEW_REQUIRED"
    _sums(q)


# ---- bug 7: one cleared total ------------------------------------------------------------------

def bill(seller, buyer, cents):
    inv = service.issue_invoice(seller, f"B-{seller}-{buyer}-{cents}", buyer, cents, store.today() + timedelta(days=30))
    return service.approve_invoice(buyer, inv["id"])


def test_one_cleared_total_everywhere(monkeypatch):
    monkeypatch.setenv("PAYOTO_AUTO_CLEARING", "off")
    bill("biz_mill", "biz_bakery", 284_000)
    bill("biz_city", "biz_mill", 146_000)
    bill("biz_bakery", "biz_city", 197_500)
    pre = call("GET", "/bank/clearing", "bank").json()
    assert pre["netted_cents"] == 146_000 and pre["debt_removed_cents"] == 438_000
    assert pre["total_cleared_cents"] == pre["debt_removed_cents"]
    assert pre["circles"][0]["debt_removed_cents"] == 438_000
    assert all(b["owed_after_cents"] == b["owed_before_cents"] - 146_000 for b in pre["circles"][0]["bills"])
    res = call("POST", "/bank/clearing", "bank").json()
    assert (res["debt_removed_cents"], res["netted_cents"], res["total_cleared_cents"]) == (438_000, 146_000, 438_000)
    ev = [e for e in store.events if e["type"] == "clearing.done"][-1]["payload"]
    assert ev["debt_removed_cents"] == 438_000 and ev["netted_cents"] == 146_000
    imp = call("GET", "/bank/impact", "bank").json()
    assert imp["cleared_cents"] == imp["debt_removed_cents"] == 438_000 and imp["netted_cents"] == 146_000
    assert call("GET", "/bank/clearing", "bank").json()["debt_removed_cents"] == 0
    for c in call("GET", "/circles/earlier", "bank").json():
        assert c["debt_removed_cents"] == c["netted_cents"] * len(c["bills"])


# ---- bug 10: payment opens 5 days before the due date ------------------------------------------

def test_paying_long_before_the_due_date_is_refused():
    st = call("POST", "/demo/scenario/approved", "bank").json()
    rid = st["receivable_id"]
    due = store.receivables[rid]["due_date"]
    r = call("POST", "/settlements", "biz_market", {"receivable_id": rid, "amount_cents": 800_000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_DUE" and due in r.json()["error"]["message"]
    d = date.fromisoformat(due)
    call("POST", "/demo/clock", "bank", {"today": (d - timedelta(days=service.PAY_EARLY_DAYS + 1)).isoformat()})
    assert call("POST", "/settlements", "biz_market", {"receivable_id": rid, "amount_cents": 800_000}).status_code == 422
    call("POST", "/demo/clock", "bank", {"today": (d - timedelta(days=service.PAY_EARLY_DAYS)).isoformat()})
    assert call("POST", "/settlements", "biz_market", {"receivable_id": rid, "amount_cents": 800_000}).status_code == 201
