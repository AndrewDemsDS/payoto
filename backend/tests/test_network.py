"""The supply chain map: one slice of the network per caller."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, MARKET, CITY, FARMER, BANK = "biz_bakery", "biz_mill", "biz_market", "biz_city", "biz_farmer", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def network(who):
    r = call("GET", "/network", who)
    assert r.status_code == 200, r.json()
    return r.json()


def edge_for(net, debtor, creditor):
    found = [e for e in net["edges"] if e["debtor_id"] == debtor and e["creditor_id"] == creditor]
    assert len(found) == 1, found
    return found[0]


def test_bank_sees_everything():
    call("POST", "/demo/scenario/funded", BANK)
    net = network(BANK)
    assert sorted(e["face_cents"] for e in net["edges"]) == [300_000, 800_000]
    assert net["totals"]["paid_early_cents"] == 495_890 + 297_534
    assert all("totals" in n for n in net["nodes"])


def test_company_sees_only_its_part():
    call("POST", "/demo/scenario/circle", BANK)
    net = network(MILL)
    pairs = {(e["debtor_id"], e["creditor_id"]) for e in net["edges"]}
    assert pairs == {(BAKERY, MILL), (MILL, FARMER), (MILL, BAKERY)}
    assert (FARMER, BAKERY) not in pairs
    assert len(net["edges"]) == 3
    for n in net["nodes"]:
        assert ("totals" in n) == (n["org_id"] == MILL)
    assert set(net["totals"]) == {"owes_cents", "owed_cents", "holds_cents"}


def test_holder_sees_only_its_own_piece():
    data = call("POST", "/demo/scenario/approved", BANK).json()
    rcv, flour = data["receivable_id"], data["flour_bill"]["invoice_id"]
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 300_000, "pays_invoice_id": flour}).json()
    assert call("POST", f"/assignments/{a['id']}/accept", MILL).status_code == 200
    mill_edge = edge_for(network(MILL), MARKET, BAKERY)
    assert mill_edge["holders"] == [{"holder_id": MILL, "amount_cents": 300_000}]
    owner_edge = edge_for(network(BAKERY), MARKET, BAKERY)
    # Who holds which piece is the bank's to know: Eleni sees her own part only.
    assert owner_edge["holders"] == [{"holder_id": BAKERY, "amount_cents": 500_000}]
    assert mill_edge["number"] is None and mill_edge["face_cents"] == 300_000 and mill_edge["role"] == "holder"
    assert mill_edge["paid_with_pieces_cents"] == 0
    assert mill_edge["cleared_cents"] == 0 and mill_edge["jinius_ref"] is None
    assert edge_for(network(BAKERY), MARKET, BAKERY)["jinius_ref"] is not None
    assert edge_for(network(MILL), BAKERY, MILL)["paid_with_pieces_cents"] == 300_000


def test_unrelated_echeque_hidden():
    call("POST", "/demo/scenario/funded", BANK)
    net = network(MILL)
    assert all(e["debtor_id"] != MARKET for e in net["edges"])


def test_not_paid_status():
    call("POST", "/demo/scenario/funded", BANK)
    rcv = next(r for r in store.receivables.values() if r["face_cents"] == 800_000)
    store.clock = date.fromisoformat(rcv["due_date"]) + timedelta(days=5)
    assert call("POST", f"/bank/receivables/{rcv['id']}/not-paid", BANK).status_code == 200
    market = edge_for(network(BANK), MARKET, BAKERY)
    assert market["status"] == "not_paid"
    assert market["open_cents"] == 800_000


def test_paid_edge_kept():
    call("POST", "/demo/scenario/funded", BANK)
    rcv = next(r for r in store.receivables.values() if r["face_cents"] == 800_000)
    store.clock = date.fromisoformat(rcv["due_date"])
    r = call("POST", "/settlements", MARKET, {"receivable_id": rcv["id"], "amount_cents": 800_000})
    assert r.status_code in (200, 201), r.json()
    market = edge_for(network(BANK), MARKET, BAKERY)
    assert market["status"] == "paid"
    assert market["open_cents"] == 0


def test_empty_network():
    call("POST", "/demo/scenario/fresh", BANK)
    assert network(BANK)["edges"] == []


def test_company_does_not_see_others_rates():
    call("POST", "/demo/scenario/funded", BANK)
    store.programme[MARKET]["rate_bps"] = 400
    market = lambda net: next(n for n in net["nodes"] if n["org_id"] == MARKET)
    assert "rate_bps" not in market(network(BAKERY))
    assert market(network(BANK))["rate_bps"] == 400
    assert market(network(MARKET)).get("rate_bps") == 400


def test_owed_counts_only_active_parts_of_own_echeques():
    data = call("POST", "/demo/scenario/approved", BANK).json()
    rcv, flour = data["receivable_id"], data["flour_bill"]["invoice_id"]
    assert network(BAKERY)["totals"]["owed_cents"] == 800_000
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 300_000, "pays_invoice_id": flour}).json()
    assert call("POST", f"/assignments/{a['id']}/accept", MILL).status_code == 200
    assert network(BAKERY)["totals"]["owed_cents"] == 500_000
    mill = next(n for n in network(BANK)["nodes"] if n["org_id"] == MILL)
    assert mill["totals"]["holds_cents"] == 300_000
