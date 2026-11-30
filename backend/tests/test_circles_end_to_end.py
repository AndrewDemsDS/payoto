"""Circular financing end to end: debt circles cleared by the bank, and pieces passed round."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from payhelp import open_pay
from app.adapters import jinius
from app.core import clearing, external, persist, service
from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, CITY, MARKET, FARMER = "biz_bakery", "biz_mill", "biz_city", "biz_market", "biz_farmer"


def call(method, path, who, json=None, headers=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who, **(headers or {})}, json=json)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(tmp_path / "state.sqlite"))
    store.reset()
    yield
    store.reset()


@pytest.fixture
def jinius_calls(monkeypatch):
    calls = []
    def mark_paid(ref, buyer, cents, reference=None, comments="", **kw):
        calls.append(("mark_paid", ref, buyer, cents, reference))
        return f"pay-{len(calls)}"
    def accept_payment(ref, seller, payment_id):
        calls.append(("accept", ref, seller, payment_id))
    monkeypatch.setattr(jinius, "mark_paid", mark_paid)
    monkeypatch.setattr(jinius, "accept_payment", accept_payment)
    return calls


def bill(seller, buyer, cents, days=30):
    inv = service.issue_invoice(seller, f"B-{len(store.invoices)}", buyer, cents, store.today() + timedelta(days=days))
    return service.approve_invoice(buyer, inv["id"])


def owed_total():
    return sum(max(0, service.owed_cents(i)) for i in store.invoices.values() if i["status"] == "APPROVED")


def tag(inv):
    return inv["number"].split("-")[0]


# ---- part 1: debt circles -------------------------------------------------

def test_demo_circle_clears_each_bill_and_mirrors_to_jinius(jinius_calls):
    assert call("POST", "/demo/scenario/circle", "bank").status_code == 200
    assert owed_total() == 689_500
    out = call("POST", "/bank/clearing", "bank").json()

    # Two overlapping circles: Eleni -> Stonegrind -> Hillside Farm -> Eleni (1,460), then Eleni <-> Stonegrind (620)
    assert [c["amount_cents"] for c in out["circles"]] == [146_000, 62_000]
    per_bill = {tag(store.invoices[x["invoice_id"]]): store.invoices[x["invoice_id"]]["cleared_cents"]
                for c in out["circles"] for x in c["bills"]}
    assert per_bill == {"FLOUR": 208_000, "WHEAT": 146_000, "BREAD": 146_000, "CANTEEN": 62_000}
    assert owed_total() == 127_500

    by_tag = {tag(i): i for i in store.invoices.values()}
    assert by_tag["WHEAT"]["status"] == by_tag["CANTEEN"]["status"] == "PAID"
    assert by_tag["FLOUR"]["status"] == by_tag["BREAD"]["status"] == "APPROVED"
    # the bill's e-cheque shrank by the cleared amount
    assert store.receivables[by_tag["FLOUR"]["receivable_id"]]["face_cents"] == 76_000
    assert store.receivables[by_tag["WHEAT"]["receivable_id"]]["status"] == "SETTLED"
    # the invoice list shows what was cleared and under which reference
    listed = {tag(i): i for i in call("GET", "/invoices", BAKERY).json()}
    assert listed["FLOUR"]["cleared_cents"] == 208_000
    assert listed["FLOUR"]["clearing_refs"] == [c["reference"] for c in out["circles"]]

    # Jinius: one payment per bill per circle, debtor records it with the circle's reference, creditor accepts it
    marks = [c for c in jinius_calls if c[0] == "mark_paid"]
    assert len(marks) == 5 and len([c for c in jinius_calls if c[0] == "accept"]) == 5
    flour = by_tag["FLOUR"]
    assert [(m[2], m[3], m[4]) for m in marks if m[1] == flour["external_ref"]] == [
        (BAKERY, 146_000, out["circles"][0]["reference"]), (BAKERY, 62_000, out["circles"][1]["reference"])]

    events = [e["payload"] for e in store.events if e["type"] == "clearing.done"]
    assert [e["reference"] for e in events] == [c["reference"] for c in out["circles"]]
    assert events[0]["names"] == ["Eleni's Bakery", "Stonegrind Flour", "Hillside Farm", "Eleni's Bakery"]
    assert events[0]["amount_cents"] == 146_000 and len(events[0]["bills"]) == 3
    assert all("owed_after_cents" in b for e in events for b in e["bills"])


def test_clearing_twice_clears_nothing_more(jinius_calls):
    call("POST", "/demo/scenario/circle", "bank")
    first = call("POST", "/bank/clearing", "bank", headers={"Idempotency-Key": "clr-1"}).json()
    again = call("POST", "/bank/clearing", "bank", headers={"Idempotency-Key": "clr-1"}).json()
    assert again == first  # same key: the first answer, nothing new
    n = len(jinius_calls)
    r = call("POST", "/bank/clearing", "bank")
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_CIRCLE"
    assert len(jinius_calls) == n and owed_total() == 127_500


def test_bank_analyst_cannot_clear_but_can_preview():
    call("POST", "/demo/scenario/circle", "bank")
    token = client.post("/api/v1/auth/demo-login", json={"user_id": "u_bank_analyst"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/v1/bank/clearing", headers=h).status_code == 403
    assert client.get("/api/v1/bank/clearing", headers=h).status_code == 200
    assert owed_total() == 689_500


def test_cleared_result_survives_restart():
    call("POST", "/demo/scenario/circle", "bank")
    call("POST", "/bank/clearing", "bank")
    before = {i["id"]: (i["status"], i.get("cleared_cents")) for i in store.invoices.values()}
    store.reset()
    assert persist.load(store) is not None
    assert {i["id"]: (i["status"], i.get("cleared_cents")) for i in store.invoices.values()} == before
    assert clearing.plan() == [] and owed_total() == 127_500


def test_bank_financed_part_is_never_cleared():
    # Market (programme) owes Eleni 8,000; she sells 5,000 of it to the bank. She owes Market 4,000.
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    rcv = sale["receivable_id"]
    q = service.create_quote(BAKERY, rcv, 500_000)
    service.confirm_quote(BAKERY, q["id"])
    service.approve_funding("bank", q["id"])
    back = bill(MARKET, BAKERY, 400_000)

    out = clearing.run("bank")
    assert [c["amount_cents"] for c in out["circles"]] == [300_000]  # only Eleni's own 3,000
    bank_piece = service._position(rcv, "bank")
    assert bank_piece["amount_cents"] == 500_000 and store.receivables[rcv]["face_cents"] == 500_000
    assert service.owed_cents(store.invoices[back["id"]]) == 100_000
    # on the due date Market pays 5,000 once, all of it to the bank
    open_pay(rcv)
    stl = service.settle(MARKET, rcv, 500_000)
    assert stl["allocations"] == [{"holder_id": "bank", "amount_cents": 500_000}]


def test_reserved_quote_and_offered_piece_stay_out():
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    q = service.create_quote(BAKERY, sale["receivable_id"], 500_000)
    service.confirm_quote(BAKERY, q["id"])          # 5,000 reserved for the bank
    bill(MARKET, BAKERY, 800_000)
    assert [c["amount_cents"] for c in clearing.plan()] == [300_000]

    store.reset()
    flour = bill(MILL, BAKERY, 300_000)
    canteen = bill(BAKERY, MILL, 100_000)
    other = bill(BAKERY, MARKET, 500_000, days=60)
    # Eleni offers Stonegrind 2,500 of Market's e-cheque for the flour, not yet accepted
    service.propose_assignment(BAKERY, other["receivable_id"], MILL, 250_000, "flour", flour["id"])
    assert [c["amount_cents"] for c in clearing.plan()] == [50_000]   # only the 500 not offered
    assert canteen["id"] in {b["invoice_id"] for b in clearing.plan()[0]["bills"]}


def test_piece_passed_on_belongs_to_its_holder():
    canteen = bill(BAKERY, MILL, 100_000)            # Stonegrind owes Eleni 1,000
    bill(MILL, BAKERY, 300_000)                       # Eleni owes Stonegrind 3,000
    farm = bill(FARMER, BAKERY, 60_000)               # Eleni owes the farm 600
    # Eleni pays the farm with 600 of Stonegrind's e-cheque
    a = service.propose_assignment(BAKERY, canteen["receivable_id"], FARMER, 60_000, "eggs", farm["id"])
    service.answer_assignment(FARMER, a["id"], accept=True)
    out = clearing.run("bank")
    assert [c["amount_cents"] for c in out["circles"]] == [40_000]
    assert service._position(canteen["receivable_id"], FARMER)["amount_cents"] == 60_000
    open_pay(canteen["receivable_id"])
    stl = service.settle(MILL, canteen["receivable_id"], 60_000)
    assert stl["allocations"] == [{"holder_id": FARMER, "amount_cents": 60_000}]


def test_bill_paid_in_jinius_is_not_cleared():
    flour = bill(MILL, BAKERY, 300_000)
    bill(BAKERY, MILL, 100_000)
    external.paid_in_jinius(flour["id"])
    assert clearing.plan() == []


# ---- part 2: passing pieces round -----------------------------------------

def test_piece_cannot_go_to_the_company_that_owes_it():
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    bill(MARKET, BAKERY, 200_000)                     # Eleni owes Market 2,000
    r = call("POST", f"/receivables/{sale['receivable_id']}/assignments", BAKERY,
             {"to_id": MARKET, "amount_cents": 200_000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OWN_ECHEQUE"
    # the same debt is cancelled in a circle instead
    assert [c["amount_cents"] for c in clearing.plan()] == [200_000]


def test_piece_back_to_its_seller_is_paid_once_and_levels_stop_the_loop():
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    rcv = sale["receivable_id"]
    flour = bill(MILL, BAKERY, 300_000)
    canteen = bill(BAKERY, MILL, 100_000)
    farm = bill(FARMER, BAKERY, 50_000)
    a = service.propose_assignment(BAKERY, rcv, MILL, 300_000, "flour", flour["id"])
    service.answer_assignment(MILL, a["id"], accept=True)
    # Stonegrind pays its canteen bill to Eleni with 1,000 of the same e-cheque: it comes back to her
    b = service.propose_assignment(MILL, rcv, BAKERY, 100_000, "canteen", canteen["id"])
    service.answer_assignment(BAKERY, b["id"], accept=True)
    # Her own piece stays level 0; the piece that came back is a separate level-2 piece.
    mine = {p["level"]: p["amount_cents"] for p in service._pieces(rcv, BAKERY)}
    assert mine == {0: 500_000, 2: 100_000}
    # She can still pass on her own piece (taken from level 0 first) ...
    c = service.propose_assignment(BAKERY, rcv, FARMER, 50_000, "eggs", farm["id"])
    assert c["level"] == 1 and [x["level"] for x in c["parts"]] == [0]
    service.answer_assignment(FARMER, c["id"], accept=True)
    # ... but never the level-2 piece: it has been handed on twice.
    left = service.free_cents(rcv, BAKERY, below_level=2)
    assert left == 450_000
    loop = bill(MILL, BAKERY, 600_000)
    with pytest.raises(Exception) as e:
        service.propose_assignment(BAKERY, rcv, MILL, 500_000, "more flour", loop["id"])
    assert getattr(e.value, "code", None) == "MAX_LEVELS_REACHED"
    open_pay(rcv)
    stl = service.settle(MARKET, rcv, 800_000)
    paid = {x["holder_id"]: x["amount_cents"] for x in stl["allocations"]}
    assert paid == {BAKERY: 550_000, MILL: 200_000, FARMER: 50_000} and len(stl["allocations"]) == 3


def test_chain_a_b_c_stops_at_max_levels():
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    rcv = sale["receivable_id"]
    bill(MILL, BAKERY, 300_000)
    bill(FARMER, MILL, 200_000)
    bill(BAKERY, FARMER, 100_000)
    a = service.propose_assignment(BAKERY, rcv, MILL, 300_000, "")
    service.answer_assignment(MILL, a["id"], accept=True)
    b = service.propose_assignment(MILL, rcv, FARMER, 200_000, "")
    service.answer_assignment(FARMER, b["id"], accept=True)
    with pytest.raises(Exception) as e:
        service.propose_assignment(FARMER, rcv, BAKERY, 100_000, "")
    assert getattr(e.value, "code", None) == "MAX_LEVELS_REACHED"
    open_pay(rcv)
    stl = service.settle(MARKET, rcv, 800_000)
    assert sorted((x["holder_id"], x["amount_cents"]) for x in stl["allocations"]) == [
        (BAKERY, 500_000), (FARMER, 200_000), (MILL, 100_000)]
