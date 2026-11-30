"""Everyone can make an e-cheque; the bank is in the middle only behind a trusted big company."""
from datetime import date, timedelta

from payhelp import open_pay
import pytest
from fastapi.testclient import TestClient

from app.core import clearing
from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, FARMER, CITY, MARKET, BANK = "biz_bakery", "biz_mill", "biz_farmer", "biz_city", "biz_market", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def echeque(seller, buyer, cents, days=30):
    due = (date.today() + timedelta(days=days)).isoformat()
    inv = call("POST", "/invoices", seller, {"number": f"E-{len(store.invoices)}", "buyer_id": buyer,
                                            "amount_cents": cents, "due_date": due}).json()
    return call("POST", f"/invoices/{inv['id']}/approve", buyer).json()


def test_a_small_business_bill_is_an_echeque_held_by_its_seller():
    bill = echeque(MILL, BAKERY, 300_000)
    rcv = store.receivables[bill["receivable_id"]]
    assert (rcv["face_cents"], rcv["bank_backed"]) == (300_000, False)
    mine = call("GET", "/positions", MILL).json()
    assert [(p["amount_cents"], p["buyer_id"], p["bank_backed"]) for p in mine] == [(300_000, BAKERY, False)]


def test_the_bank_does_not_pay_early_without_a_trusted_big_company():
    bill = echeque(MILL, BAKERY, 300_000)
    r = call("POST", f"/receivables/{bill['receivable_id']}/quote", MILL, {"amount_cents": 100_000})
    assert r.json()["error"]["code"] == "BUYER_NOT_IN_PROGRAMME"


def test_a_small_business_echeque_can_be_split_and_passed_on():
    flour = echeque(MILL, BAKERY, 300_000)      # Eleni owes Stonegrind: Stonegrind holds the e-cheque
    echeque(FARMER, MILL, 100_000)              # Stonegrind owes the farm for wheat
    a = call("POST", f"/receivables/{flour['receivable_id']}/assignments", MILL, {"to_id": FARMER, "amount_cents": 100_000})
    assert a.status_code == 201, a.json()
    assert call("POST", f"/assignments/{a.json()['id']}/accept", FARMER).status_code == 200
    holders = {p["holder"]: p["amount_cents"] for p in store.positions.values()
               if p["receivable_id"] == flour["receivable_id"] and p["status"] == "ACTIVE"}
    assert holders == {MILL: 200_000, FARMER: 100_000}


def test_without_the_bank_the_buyer_pays_each_holder_directly():
    flour = echeque(MILL, BAKERY, 300_000)
    echeque(FARMER, MILL, 100_000)
    a = call("POST", f"/receivables/{flour['receivable_id']}/assignments", MILL, {"to_id": FARMER, "amount_cents": 100_000}).json()
    call("POST", f"/assignments/{a['id']}/accept", FARMER)
    open_pay(flour["receivable_id"])
    s = call("POST", "/settlements", BAKERY, {"receivable_id": flour["receivable_id"], "amount_cents": 300_000})
    assert s.status_code == 201, s.json()
    s = s.json()
    assert s["payment"]["direct"] is True and s["payment"]["ref"].startswith("PAYOTO-DIRECT-")
    assert {x["holder_id"]: x["amount_cents"] for x in s["allocations"]} == {MILL: 200_000, FARMER: 100_000}
    assert store.invoices[flour["id"]]["status"] == "PAID"
    assert store.receivables[flour["receivable_id"]]["status"] == "SETTLED"


def test_a_big_company_outside_the_programme_also_pays_directly():
    inv = echeque(BAKERY, CITY, 200_000)
    open_pay(inv["receivable_id"])
    s = call("POST", "/settlements", CITY, {"receivable_id": inv["receivable_id"], "amount_cents": 200_000}).json()
    assert s["payment"]["direct"] is True


def test_a_trusted_big_company_still_pays_through_the_bank():
    inv = echeque(BAKERY, MARKET, 800_000)
    open_pay(inv["receivable_id"])
    s = call("POST", "/settlements", MARKET, {"receivable_id": inv["receivable_id"], "amount_cents": 800_000}).json()
    s = store.settlements[s["id"]]
    assert not s["payment"].get("direct")


def test_paying_a_bill_with_a_piece_shrinks_the_bills_echeque():
    market = echeque(BAKERY, MARKET, 800_000, days=60)
    flour = echeque(MILL, BAKERY, 300_000)
    a = call("POST", f"/receivables/{market['receivable_id']}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 120_000, "pays_invoice_id": flour["id"]}).json()
    call("POST", f"/assignments/{a['id']}/accept", MILL)
    rcv = store.receivables[flour["receivable_id"]]
    assert (rcv["face_cents"], rcv["status"], store.invoices[flour["id"]]["status"]) == (180_000, "OPEN", "APPROVED")


def test_only_what_the_seller_still_holds_can_be_paid_with_a_piece():
    market = echeque(BAKERY, MARKET, 800_000, days=60)
    flour = echeque(MILL, BAKERY, 300_000)
    echeque(FARMER, MILL, 100_000)
    a = call("POST", f"/receivables/{flour['receivable_id']}/assignments", MILL, {"to_id": FARMER, "amount_cents": 100_000}).json()
    call("POST", f"/assignments/{a['id']}/accept", FARMER)          # the farm now holds 1,000 of the flour e-cheque
    r = call("POST", f"/receivables/{market['receivable_id']}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 250_000, "pays_invoice_id": flour["id"]})
    assert r.json()["error"]["code"] == "MORE_THAN_OWED"            # Stonegrind holds only 2,000 of it


def test_debt_circle_shrinks_the_echeques():
    a = echeque(MILL, BAKERY, 300_000)
    b = echeque(CITY, MILL, 150_000)
    c = echeque(BAKERY, CITY, 200_000)
    call("POST", "/bank/clearing", BANK)
    faces = [store.receivables[x["receivable_id"]]["face_cents"] for x in (a, b, c)]
    assert faces == [150_000, 0, 50_000]
    assert store.receivables[b["receivable_id"]]["status"] == "SETTLED"
    assert clearing.plan() == []
