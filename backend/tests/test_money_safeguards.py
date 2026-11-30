"""Safeguards found in the 29 Nov review: a bill is never paid twice, a suspended buyer is never financed,
the after-due window holds at every step, "not paid" is only for bank-backed promises, and a request that
came through a proxy is never treated as the demo laptop itself."""
from datetime import date, timedelta

from payhelp import open_pay
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.store import store
from app.main import app
from app.shared.net import is_local

client = TestClient(app)
BAKERY, MILL, MARKET, BANK = "biz_bakery", "biz_mill", "biz_market", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()
    yield
    store.reset()


def echeque(seller, buyer, cents, days=30):
    due = (store.today() + timedelta(days=days)).isoformat()
    inv = call("POST", "/invoices", seller, {"number": f"S-{len(store.invoices)}", "buyer_id": buyer,
                                            "amount_cents": cents, "due_date": due}).json()
    return call("POST", f"/invoices/{inv['id']}/approve", buyer).json()


def holders(rcv_id):
    out = {}
    for p in store.positions.values():
        if p["receivable_id"] == rcv_id and p["status"] == "ACTIVE":
            out[p["holder"]] = out.get(p["holder"], 0) + p["amount_cents"]
    return out


def go_to(d):
    store.clock = d


# ---- 1. a bill is never paid twice ---------------------------------------------------------------

def test_a_piece_offered_for_a_bill_cannot_be_accepted_once_the_bill_is_paid():
    market = echeque(BAKERY, MARKET, 800_000, days=60)
    flour = echeque(MILL, BAKERY, 300_000)
    a = call("POST", f"/receivables/{market['receivable_id']}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 50_000, "pays_invoice_id": flour["id"]}).json()
    # Eleni then pays the whole flour bill directly.
    open_pay(flour["receivable_id"])
    s = call("POST", "/settlements", BAKERY, {"receivable_id": flour["receivable_id"], "amount_cents": 300_000})
    assert s.status_code == 201, s.json()

    r = call("POST", f"/assignments/{a['id']}/accept", MILL)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BILL_ALREADY_PAID", r.json()
    # Eleni keeps her whole piece of the supermarket's promise; the offer is closed.
    assert holders(market["receivable_id"]) == {BAKERY: 800_000}
    assert store.assignments[a["id"]]["status"] == "EXPIRED"


def test_a_piece_cannot_pay_more_than_is_still_owed_on_the_bill():
    market = echeque(BAKERY, MARKET, 800_000, days=60)
    flour = echeque(MILL, BAKERY, 300_000)
    a = call("POST", f"/receivables/{market['receivable_id']}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 200_000, "pays_invoice_id": flour["id"]}).json()
    # Before accepting, Stonegrind passes most of the flour e-cheque on, so less is owed to it.
    echeque("biz_farmer", MILL, 250_000)
    p = call("POST", f"/receivables/{flour['receivable_id']}/assignments", MILL,
             {"to_id": "biz_farmer", "amount_cents": 250_000}).json()
    assert call("POST", f"/assignments/{p['id']}/accept", "biz_farmer").status_code == 200

    r = call("POST", f"/assignments/{a['id']}/accept", MILL)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BILL_ALREADY_PAID", r.json()
    assert holders(market["receivable_id"]) == {BAKERY: 800_000}


# ---- 2. a suspended buyer is never financed ------------------------------------------------------

def test_the_bank_cannot_fund_a_reserved_quote_once_the_buyer_is_suspended():
    first = echeque(BAKERY, MARKET, 300_000, days=30)
    second = echeque(BAKERY, MARKET, 500_000, days=60)
    q = call("POST", f"/receivables/{second['receivable_id']}/quote", BAKERY, {"amount_cents": 200_000}).json()
    assert q["verdict"] == "ELIGIBLE", q
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).json()["status"] == "RESERVED"

    go_to(date.fromisoformat(store.receivables[first["receivable_id"]]["due_date"]) + timedelta(days=5))
    assert call("POST", f"/bank/receivables/{first['receivable_id']}/not-paid", BANK).status_code == 200

    r = call("POST", f"/funding/{q['id']}/approve", BANK)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BUYER_NOT_IN_PROGRAMME", r.json()
    assert store.quotes[q["id"]]["status"] != "FUNDED"
    assert not any(e["type"] == "funding.confirmed" for e in store.events)


# ---- 3. the after-due window holds at confirm and at funding --------------------------------------

def overdue_quote(days_late):
    assert call("POST", "/demo/scenario/approved", BANK).status_code == 200
    rcv = next(r for r in store.receivables.values() if r["buyer_id"] == MARKET)
    due = date.fromisoformat(rcv["due_date"])
    go_to(due + timedelta(days=days_late))
    q = call("POST", f"/receivables/{rcv['id']}/quote", BAKERY, {"amount_cents": 100_000}).json()
    assert q.get("after_due") is True and q["verdict"] == "ELIGIBLE", q
    return q, due


def test_an_overdue_quote_cannot_be_confirmed_after_the_window():
    q, due = overdue_quote(59)
    go_to(due + timedelta(days=61))
    store.quotes[q["id"]]["created_on"] = store.today().isoformat()  # a same-day quote: only the window applies
    r = call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_LATE_TO_FINANCE", r.json()


def test_an_overdue_quote_cannot_be_funded_after_the_window():
    q, due = overdue_quote(59)
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).json()["status"] == "RESERVED"
    go_to(due + timedelta(days=61))
    r = call("POST", f"/funding/{q['id']}/approve", BANK)
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_LATE_TO_FINANCE", r.json()


def test_an_overdue_quote_inside_the_window_still_works():
    q, due = overdue_quote(10)
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).json()["status"] == "RESERVED"
    assert call("POST", f"/funding/{q['id']}/approve", BANK).json()["status"] == "FUNDED"


# ---- 4. "not paid" is for bank-backed promises only ------------------------------------------------

def test_not_paid_is_refused_on_a_promise_the_bank_is_not_part_of():
    flour = echeque(MILL, BAKERY, 300_000, days=30)
    go_to(date.fromisoformat(store.receivables[flour["receivable_id"]]["due_date"]) + timedelta(days=5))
    r = call("POST", f"/bank/receivables/{flour['receivable_id']}/not-paid", BANK)
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_BANK_BACKED", r.json()
    assert store.receivables[flour["receivable_id"]]["status"] == "OPEN"
    assert store.programme.get(BAKERY, {}).get("status") != "SUSPENDED"


# ---- 5. a proxied request is never "the laptop itself" ---------------------------------------------

def fake_request(client_host, headers=()):
    scope = {"type": "http", "method": "GET", "path": "/", "client": (client_host, 5555),
             "server": ("127.0.0.1", 8000), "headers": [(k.lower().encode(), v.encode()) for k, v in headers]}
    return Request(scope)


def test_loopback_without_a_proxy_is_local():
    assert is_local(fake_request("127.0.0.1")) is True


@pytest.mark.parametrize("header", ["X-Forwarded-For", "Forwarded", "X-Real-IP"])
def test_a_request_that_came_through_a_proxy_is_not_local(header):
    # Behind --forwarded-allow-ips='*' uvicorn copies the first X-Forwarded-For entry, which the
    # visitor writes, into client.host. Any proxy header means the caller is not on this machine.
    assert is_local(fake_request("127.0.0.1", [(header, "127.0.0.1")])) is False
