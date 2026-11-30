"""When the bank buys a piece of an e-cheque, the business paid, the big buyer and the original seller are told."""
from payhelp import open_pay
import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)


def call(method, path, who=None, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who} if who else {}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")  # the model has its own tests
    store.reset()


def fund(holder, rcv, cents):
    q = call("POST", f"/receivables/{rcv}/quote", holder, {"amount_cents": cents}).json()
    call("POST", f"/quotes/{q['id']}/confirm", holder)
    assert call("POST", f"/funding/{q['id']}/approve", "bank").json()["status"] == "FUNDED"


MONEY = "money"  # every note except the plain "invoice sent / approved" ones


def notes(who, kind=MONEY):
    r = call("GET", "/notifications", who)
    assert r.status_code == 200
    if kind == MONEY:
        return [n for n in r.json() if not n["kind"].startswith("invoice.")]
    return [n for n in r.json() if kind is None or n["kind"] == kind]


def test_nothing_before_the_bank_buys():
    call("POST", "/demo/scenario/approved", "bank")
    assert notes("biz_bakery") == [] and notes("biz_market") == []


def test_sending_and_approving_an_invoice_tells_the_other_side():
    inv = call("POST", "/invoices", "biz_bakery", {"buyer_id": "biz_market", "amount_cents": 120_000,
                                                  "due_date": "2027-01-28", "number": "T-ARRIVE-1"})
    assert inv.status_code in (200, 201), inv.json()
    got = notes("biz_market", "invoice.issued")
    assert len(got) == 1 and "New invoice from Eleni's Bakery: €1,200.00" == got[0]["title"]
    assert notes("biz_bakery", "invoice.issued") == [] and notes("biz_city", None) == []
    call("POST", f"/invoices/{inv.json()['id']}/approve", "biz_market")
    ok = notes("biz_bakery", "invoice.approved")
    assert len(ok) == 1 and "approved your €1,200.00 invoice" in ok[0]["title"]


def test_bank_buying_elenis_piece_tells_eleni_and_the_supermarket():
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    fund("biz_bakery", rcv, 500_000)
    eleni, market = notes("biz_bakery"), notes("biz_market")
    assert len(eleni) == 1 and "paid you €4,958.90" in eleni[0]["title"] and "€5,000.00" in eleni[0]["text"]
    # The buyer learns only whom to pay, how much and when: not who was paid early or for what.
    assert len(market) == 1 and "pay Bank of Cyprus" in market[0]["title"] and "€8,000.00" in market[0]["text"]
    assert "Eleni" not in market[0]["title"] and "€5,000.00" not in market[0]["text"]
    assert "4,958.90" not in market[0]["text"]
    assert notes("biz_city") == [] and notes("biz_mill") == []


def pass_piece(rcv, accept=True):
    bill = next(i for i in call("GET", "/invoices", "biz_bakery").json()
                if i["seller_id"] == "biz_mill" and i["status"] == "APPROVED")
    a = call("POST", f"/receivables/{rcv}/assignments", "biz_bakery",
             {"to_id": "biz_mill", "amount_cents": 300_000, "pays_invoice_id": bill["id"]}).json()
    call("POST", f"/assignments/{a['id']}/{'accept' if accept else 'decline'}", "biz_mill")
    return a


def test_a_passed_on_piece_tells_the_sender_it_was_accepted_but_not_the_receivers_price():
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    pass_piece(rcv)
    fund("biz_mill", rcv, 300_000)
    mill, eleni, market = notes("biz_mill"), notes("biz_bakery"), notes("biz_market")
    assert "paid you €2,975.34" in mill[0]["title"]
    assert any(n["title"] == "Stonegrind Flour accepted your €3,000.00 piece" for n in eleni)
    assert not any("2,975.34" in n["title"] + n["text"] for n in eleni)       # the mill's proceeds stay private
    assert any("offered you" in n["title"] for n in mill)
    assert len(market) == 1 and "Stonegrind" not in market[0]["text"] and "3,000" not in market[0]["text"]


def test_declined_piece_and_declined_funding_tell_the_sender():
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    pass_piece(rcv, accept=False)
    assert any(n["title"] == "Stonegrind Flour declined your €3,000.00 piece" for n in notes("biz_bakery"))
    q = call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": 100_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery")
    r = call("POST", f"/bank/funding/{q['id']}/decline", "bank", {"reason": "Limit under review"})
    assert r.status_code == 200, r.json()
    n = next(n for n in notes("biz_bakery") if n["kind"] == "bank.declined")
    assert "declined your early-payment request" in n["title"] and "Limit under review" in n["text"]
    assert not any(n["kind"] == "bank.declined" for n in notes("biz_market"))


def test_due_date_payment_tells_each_holder_the_seller_and_the_buyer():
    call("POST", "/demo/scenario/approved", "bank")
    inv = next(i for i in store.invoices.values() if i["seller_id"] == "biz_bakery")
    rcv = inv["receivable_id"]
    pass_piece(rcv)
    open_pay(rcv)
    r = call("POST", "/settlements", "biz_market", {"receivable_id": rcv, "amount_cents": 800_000})
    assert r.status_code == 201, r.json()
    eleni, mill, market = notes("biz_bakery"), notes("biz_mill"), notes("biz_market")
    assert any(n["title"] == "Magics Fresh Market paid: you received €5,000.00"
               and "paid in full" in n["text"] for n in eleni)
    assert any(n["title"].startswith("Magics Fresh Market paid: you received €3,000.00") for n in mill)
    assert not any("5,000" in n["title"] + n["text"] for n in mill)         # not Eleni's amount
    receipt = next(n for n in market if n["kind"] == "settlement.receipt")
    assert "€8,000.00" in receipt["title"] and "Stonegrind" not in receipt["text"]
    assert not any("stl_" in n["title"] + n["text"] for n in eleni + mill + market)   # no internal ids
    assert notes("biz_city") == []


def test_late_allowed_and_not_paid_reach_the_buyer_and_the_holders_only():
    from datetime import date, timedelta
    rcv = call("POST", "/demo/scenario/approved", "bank").json()["receivable_id"]
    pass_piece(rcv)
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=3)
    assert call("POST", f"/bank/receivables/{rcv}/allow-late", "bank").status_code == 200
    assert any(n["kind"] == "late.allowed" for n in notes("biz_market"))
    assert any(n["kind"] == "late.allowed" for n in notes("biz_mill"))
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", "bank").status_code == 200
    m = [n for n in notes("biz_market") if n["kind"] == "not_paid"]
    assert m and "marked as not paid" in m[0]["title"]
    mill = [n for n in notes("biz_mill") if n["kind"] == "not_paid"]
    assert mill and "€3,000.00 is still owed" in mill[0]["text"]
    assert not any(n["kind"] == "not_paid" for n in notes("biz_city"))


def test_needs_a_login():
    assert call("GET", "/notifications").status_code == 401
