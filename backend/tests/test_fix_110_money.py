"""Issue #110 items 1, 3, 4, 5: stuck settlements, buyer-credit payout retry, quote expiry, loan on the current face."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.adapters import boc, jinius
from app.core import clearing, service
from app.core.store import store
from app.main import app
from app.shared.errors import AppError

client = TestClient(app)
MARKET, BAKERY, MILL, BANK = "biz_market", "biz_bakery", "biz_mill", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")
    store.reset()
    assert call("POST", "/demo/scenario/approved", BANK).status_code == 200
    yield
    store.reset()


def hero():
    return next(r for r in store.receivables.values() if r["buyer_id"] == MARKET)


def go_to(d):
    assert call("POST", "/demo/clock", BANK, {"today": d.isoformat()}).status_code == 200


def held(org, rid):
    return sum(p["amount_cents"] for p in store.positions.values()
               if p["receivable_id"] == rid and p["holder"] == org and p["status"] == "ACTIVE")


def events(kind):
    return [e for e in store.events if e["type"] == kind]


# ---- 1. stuck settlements ---------------------------------------------------

def test_a_rejected_settlement_clears_the_lock_and_can_be_retried(monkeypatch):
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]))
    monkeypatch.setattr(boc, "pay", lambda *a: {"status": "RJCT", "ref": "", "payment_id": "x"})
    with pytest.raises(AppError) as e:
        service.settle(MARKET, rcv["id"], rcv["face_cents"])
    assert e.value.code == "BANK_PAYMENT_REJECTED"
    assert "settlement_attempt" not in rcv and "bank_payment" not in rcv
    assert events("settlement.failed")[-1]["payload"]["buyer_id"] == MARKET
    service.require_no_pending_payments()
    monkeypatch.setattr(boc, "pay", lambda payer, payouts, reference: {"status": "CPLT", "ref": "R1", "payment_id": "p"})
    assert service.settle(MARKET, rcv["id"], rcv["face_cents"])["payment"]["status"] == "CPLT"


def test_resume_sends_mark_as_paid_when_the_first_one_never_landed(monkeypatch):
    monkeypatch.setenv("JINIUS_MODE", "sandbox")
    sent = []
    state = {"payments": []}
    monkeypatch.setattr(jinius, "get_invoice", lambda *a, **k: {"payments": state["payments"]})
    monkeypatch.setattr(jinius, "_token", lambda *a: "t")

    def send(method, path, token, body=None):
        sent.append(path)
        state["payments"] = [{"referenceNumber": "bank-ref", "currency": "EUR", "amount": 800,
                              "status": "PendingApproval", "id": "pay1"}]
    monkeypatch.setattr(jinius, "_send", send)
    assert jinius.mark_paid("ext", MARKET, 80_000, reference="bank-ref", resume=True) == "pay1"
    assert len(sent) == 1
    # Already recorded: resume finds it and does not send again.
    assert jinius.mark_paid("ext", MARKET, 80_000, reference="bank-ref", resume=True) == "pay1"
    assert len(sent) == 1


def test_settle_retry_after_a_jinius_timeout_finishes_without_paying_the_bank_twice(monkeypatch):
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]))
    paid = []
    monkeypatch.setattr(boc, "pay", lambda payer, payouts, reference: paid.append(reference)
                        or {"status": "CPLT", "ref": "R1", "payment_id": "p"})

    def timeout(*a, **k):
        raise AppError(502, "EXTERNAL_ERROR", "Jinius timed out")
    monkeypatch.setattr(jinius, "mark_paid", timeout)
    with pytest.raises(AppError):
        service.settle(MARKET, rcv["id"], rcv["face_cents"])
    assert rcv["bank_payment"]["status"] == "CPLT"
    monkeypatch.setattr(jinius, "mark_paid", lambda *a, **k: "")
    assert service.settle(MARKET, rcv["id"], rcv["face_cents"])["payment"]["ref"] == "R1"
    assert len(paid) == 1 and rcv["status"] == "SETTLED"


# ---- 3. buyer-credit payout retry -------------------------------------------

def _ask_for_time():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]) - timedelta(days=2))
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "time", "days": 30}).json()
    return rcv, req


def test_payout_retry_reuses_the_frozen_holders_and_the_ledger_stays_frozen(monkeypatch):
    rcv, req = _ask_for_time()
    sent = []
    monkeypatch.setattr(boc, "pay", lambda payer, payouts, reference: sent.append(list(payouts))
                        or {"status": "PDNG", "ref": "", "payment_id": "x"})
    r = call("POST", f"/bank/credit-requests/{req['id']}/approve", BANK)
    assert r.status_code == 409
    record = store.credit_requests[req["id"]]
    assert record["payout_plan"][0]["amount_cents"] == 800_000
    assert held(BAKERY, rcv["id"]) == 800_000          # nobody lost a piece unpaid
    # Frozen: Eleni cannot get a quote, and the bank cannot decline a payout already sent.
    q = call("POST", f"/receivables/{rcv['id']}/quote", BAKERY, {"amount_cents": 100_000})
    assert q.status_code == 409 and q.json()["error"]["code"] == "PAYOUT_IN_PROGRESS"
    d = call("POST", f"/bank/credit-requests/{req['id']}/decline", BANK, {"reason": "no"})
    assert d.status_code == 409 and d.json()["error"]["code"] == "PAYOUT_IN_PROGRESS"
    # The bank confirms the payment: the retry finishes with the same holders, no second payment.
    monkeypatch.setattr(boc, "group_payment_status", lambda ref: {"status": "CPLT", "ref": "R9", "payment_id": "x"})
    ok = call("POST", f"/bank/credit-requests/{req['id']}/approve", BANK).json()
    assert ok["status"] == "APPROVED" and ok["paid_now"][0]["amount_cents"] == 800_000
    assert len(sent) == 1
    assert held(BAKERY, rcv["id"]) == 0 and held("bank", rcv["id"]) == 800_000


def test_a_rejected_payout_unfreezes_and_can_be_declined(monkeypatch):
    rcv, req = _ask_for_time()
    monkeypatch.setattr(boc, "pay", lambda *a: {"status": "RJCT", "ref": "", "payment_id": "x"})
    assert call("POST", f"/bank/credit-requests/{req['id']}/approve", BANK).status_code == 409
    record = store.credit_requests[req["id"]]
    assert "payout_attempt" not in record and "payout_plan" not in record
    assert held(BAKERY, rcv["id"]) == 800_000
    assert call("POST", f"/bank/credit-requests/{req['id']}/decline", BANK, {"reason": "no"}).status_code == 200


# ---- 4. quotes expire --------------------------------------------------------

def _quote():
    q = call("POST", f"/receivables/{hero()['id']}/quote", BAKERY, {"amount_cents": 100_000}).json()
    assert q["verdict"] == "ELIGIBLE", q
    return q


def test_an_old_quote_is_refused_at_confirm():
    q = _quote()
    old = datetime.now(timezone.utc) - timedelta(minutes=service.QUOTE_TTL_MINUTES + 1)
    store.quotes[q["id"]]["created_at"] = old.isoformat()
    r = call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    assert r.status_code == 422 and r.json()["error"]["code"] == "QUOTE_EXPIRED"
    assert store.quotes[q["id"]]["status"] == "EXPIRED"


def test_a_quote_from_an_earlier_demo_day_is_refused_and_a_new_one_works():
    q = _quote()
    go_to(store.today() + timedelta(days=1))
    r = call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    assert r.status_code == 422 and r.json()["error"]["code"] == "QUOTE_EXPIRED"
    fresh_q = _quote()
    assert fresh_q["days"] == q["days"] - 1                 # the fee days are recomputed
    assert call("POST", f"/quotes/{fresh_q['id']}/confirm", BAKERY).json()["status"] == "RESERVED"


def test_a_fresh_quote_still_confirms():
    q = _quote()
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).json()["status"] == "RESERVED"


# ---- 5. loan after a debt circle ---------------------------------------------

def test_loan_is_priced_on_the_face_left_after_a_circle():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]) + timedelta(days=1))
    req = call("POST", f"/receivables/{rcv['id']}/buyer-credit", MARKET, {"kind": "loan", "months": 6}).json()
    old_monthly = req["monthly_cents"]
    rcv["face_cents"] = 500_000                       # a circle cut the bill since the request
    for p in store.positions.values():
        if p["receivable_id"] == rcv["id"] and p["holder"] == BAKERY:
            p["amount_cents"] = 500_000
    ok = call("POST", f"/bank/credit-requests/{req['id']}/approve", BANK).json()
    assert ok["face_cents"] == 500_000 and ok["monthly_cents"] < old_monthly
    assert ok["paid_now"][0]["amount_cents"] == 500_000


def test_programme_bills_are_not_skipped_by_clearing():
    # Decision for item 5: bank-backed bills stay in circles (test_circles_end_to_end relies on it);
    # only the part the seller still holds counts, so the bank's piece is never cancelled.
    assert hero().get("bank_backed") is True
    assert all(service.owed_cents(b) <= b["amount_cents"] for b in clearing._bills())


def test_settle_expiry_emits_assignment_expired():
    rcv = hero()
    go_to(date.fromisoformat(rcv["due_date"]))
    store.assignments["asg_x"] = {"id": "asg_x", "receivable_id": rcv["id"], "from_id": BAKERY, "to_id": MILL,
                                  "amount_cents": 1000, "status": "PROPOSED", "payable_ref": "P"}
    service.settle(MARKET, rcv["id"], rcv["face_cents"])
    ev = events("assignment.expired")
    assert ev and ev[-1]["payload"] == {"assignment_id": "asg_x", "receivable_id": rcv["id"], "from_id": BAKERY,
                                        "to_id": MILL, "amount_cents": 1000, "payable_ref": "P"}
