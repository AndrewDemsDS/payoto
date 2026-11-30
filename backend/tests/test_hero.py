"""The hero story, end to end through the API, with the plan's exact numbers."""
from payhelp import open_pay
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MARKET, MILL, FARMER, BANK = "biz_bakery", "biz_market", "biz_mill", "biz_farmer", "bank"


def call(method, path, who, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()


def approved_invoice(amount=800_000):
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = call("POST", "/invoices", BAKERY,
               {"number": "PAYOTO-1", "buyer_id": MARKET, "amount_cents": amount, "due_date": due}).json()
    inv = call("POST", f"/invoices/{inv['id']}/approve", MARKET).json()
    return inv["receivable_id"]


def owe(debtor, creditor, cents):
    """A real debt: the creditor invoices the debtor, the debtor approves it."""
    due = (date.today() + timedelta(days=30)).isoformat()
    bill = call("POST", "/invoices", creditor, {"number": f"BILL-{creditor}-{len(store.invoices)}",
                                               "buyer_id": debtor, "amount_cents": cents, "due_date": due}).json()
    return call("POST", f"/invoices/{bill['id']}/approve", debtor).json()


def finance(who, rcv, amount):
    q = call("POST", f"/receivables/{rcv}/quote", who, {"amount_cents": amount}).json()
    assert call("POST", f"/quotes/{q['id']}/confirm", who).status_code == 200
    return call("POST", f"/funding/{q['id']}/approve", BANK).json()


@pytest.mark.parametrize("mode,intercept,expected", [
    ("shadow", 0, "ELIGIBLE"),
    ("veto", 0, "REJECT"),
    ("veto", -2, "ELIGIBLE"),
    ("veto", None, "REVIEW_REQUIRED"),
])
def test_configured_rate_and_model_veto(monkeypatch, tmp_path, mode, intercept, expected):
    model = tmp_path / "lateness.json"
    if intercept is not None:
        weights = dict.fromkeys(("previous_count", "previous_late_rate", "previous_mean_late_days",
                                 "days_to_due", "due_on_weekend", "due_weekday_sin", "due_weekday_cos"), 0)
        model.write_text(json.dumps({"format": "payoto-history-calendar-logistic-v1",
                                     "intercept": intercept, "no_history_intercept": intercept,
                                     "weights": weights}))
    monkeypatch.setenv("PAYOTO_ANNUAL_RATE_BPS", "850")
    monkeypatch.setenv("PAYOTO_ML_MODEL", str(model))
    monkeypatch.setenv("PAYOTO_ML_VETO_THRESHOLD", "0.5")
    monkeypatch.setenv("PAYOTO_ML_MODE", mode)
    rcv = approved_invoice()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}).json()
    assert q["verdict"] == expected
    if expected == "ELIGIBLE":
        assert (q["rate_bps"], q["discount_cents"]) == (850, 6986)
    else:
        assert q["proceeds_cents"] == 0
        assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).status_code == 422
        assert call("GET", f"/buyers/{MARKET}/exposure", BANK).json()["reserved_cents"] == 0


def test_hero_story():
    rcv = approved_invoice()

    q = finance(BAKERY, rcv, 500_000)
    assert (q["discount_cents"], q["proceeds_cents"]) == (4_110, 495_890)

    owe(BAKERY, MILL, 300_000)
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY,
             {"to_id": MILL, "amount_cents": 300_000, "payable_ref": "flour bill"}).json()
    assert call("POST", f"/assignments/{a['id']}/accept", MILL).json()["status"] == "ACCEPTED"

    q = finance(MILL, rcv, 300_000)
    assert (q["discount_cents"], q["proceeds_cents"]) == (2_466, 297_534)

    # one euro more is refused
    r = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 100})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INSUFFICIENT_AVAILABLE_FACE"

    assert call("GET", f"/buyers/{MARKET}/exposure", BANK).json()["funded_cents"] == 800_000

    open_pay(rcv)
    stl = call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 800_000}).json()
    stl = store.settlements[stl["id"]]  # the buyer sees one payment; the split is the bank's
    assert stl["allocations"] == [{"holder_id": BANK, "amount_cents": 800_000}]


def test_mill_keeps_its_piece():
    rcv = approved_invoice()
    finance(BAKERY, rcv, 500_000)
    owe(BAKERY, MILL, 300_000)
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).json()
    call("POST", f"/assignments/{a['id']}/accept", MILL)
    open_pay(rcv)
    stl = call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 800_000}).json()
    stl = store.settlements[stl["id"]]  # the buyer sees one payment; the split is the bank's
    got = {x["holder_id"]: x["amount_cents"] for x in stl["allocations"]}
    assert got == {BANK: 500_000, MILL: 300_000}


def test_same_cents_cannot_be_used_twice():
    rcv = approved_invoice()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 800_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    r = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 100})
    assert r.json()["error"]["code"] == "INSUFFICIENT_AVAILABLE_FACE"


def test_declined_assignment_frees_the_amount():
    rcv = approved_invoice()
    owe(BAKERY, MILL, 800_000)
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 800_000}).json()
    call("POST", f"/assignments/{a['id']}/decline", MILL)
    assert call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 800_000}).status_code == 201


def test_a_piece_passes_on_at_most_two_levels():
    rcv = approved_invoice()
    owe(BAKERY, MILL, 300_000)
    owe(MILL, FARMER, 100_000)
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).json()
    call("POST", f"/assignments/{a['id']}/accept", MILL)
    a = call("POST", f"/receivables/{rcv}/assignments", MILL, {"to_id": FARMER, "amount_cents": 100_000}).json()
    call("POST", f"/assignments/{a['id']}/accept", FARMER)
    r = call("POST", f"/receivables/{rcv}/assignments", FARMER, {"to_id": BAKERY, "amount_cents": 50_000})
    assert r.json()["error"]["code"] == "MAX_LEVELS_REACHED"


def test_permissions():
    rcv = approved_invoice()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 100_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    assert call("POST", f"/funding/{q['id']}/approve", BAKERY).status_code == 403   # not the bank
    open_pay(rcv)
    assert call("POST", "/settlements", BAKERY, {"receivable_id": rcv, "amount_cents": 800_000}).status_code == 403
    assert call("GET", "/me", "nobody").status_code == 401


def test_settlement_is_exact_full_payment():
    rcv = approved_invoice()
    open_pay(rcv)
    r = call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 799_999})
    assert r.json()["error"]["code"] == "INVARIANT_VIOLATION"


def test_buyer_limit():
    store.buyer_limits[MARKET] = 400_000
    rcv = approved_invoice()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}).json()
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).json()["error"]["code"] == "BUYER_LIMIT_EXCEEDED"


def test_idempotency_key():
    rcv = approved_invoice()
    body = {"amount_cents": 100_000}
    first = call("POST", f"/receivables/{rcv}/quote", BAKERY, body, key="k1").json()
    again = call("POST", f"/receivables/{rcv}/quote", BAKERY, body, key="k1").json()
    assert first["id"] == again["id"]
    r = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 200_000}, key="k1")
    assert r.status_code == 409


def test_events_feed():
    approved_invoice()
    events = call("GET", "/events", BANK).json()
    assert [e["type"] for e in events] == ["invoice.issued", "invoice.approved"]
    # the story guide reads the parties to tell the flour bill from other invoices
    issued = events[0]["payload"]
    assert issued["seller_id"] == BAKERY and issued["buyer_id"] == MARKET and issued["amount_cents"] > 0


# ---- passing needs a real debt ----

def test_no_debt_no_pass():
    rcv = approved_invoice()
    r = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "NO_DEBT"


def test_cannot_pass_more_than_owed():
    rcv = approved_invoice()
    owe(BAKERY, MILL, 300_000)
    r = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_001})
    assert r.json()["error"]["code"] == "MORE_THAN_OWED"
    assert r.json()["error"]["details"]["owed_cents"] == 300_000


def test_offers_count_against_the_debt():
    rcv = approved_invoice()
    owe(BAKERY, MILL, 300_000)
    assert call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 200_000}).status_code == 201
    r = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 200_000})
    assert r.json()["error"]["code"] == "MORE_THAN_OWED"


def test_debt_must_be_owed_to_the_receiver():
    rcv = approved_invoice()
    owe(BAKERY, FARMER, 300_000)          # owes the farmer, not the mill
    r = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 100_000})
    assert r.json()["error"]["code"] == "NO_DEBT"


def test_accepting_pays_the_bill():
    rcv = approved_invoice()
    bill = owe(BAKERY, MILL, 300_000)
    # The bill is an e-cheque too, but not from a trusted big company, so the bank won't pay it early.
    assert bill["status"] == "APPROVED" and bill["receivable_id"]
    q = call("POST", f"/receivables/{bill['receivable_id']}/quote", MILL, {"amount_cents": 100_000})
    assert q.json()["error"]["code"] == "BUYER_NOT_IN_PROGRAMME"
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).json()
    assert a["pays_invoice_id"] == bill["id"]
    call("POST", f"/assignments/{a['id']}/accept", MILL)
    assert store.invoices[bill["id"]]["status"] == "PAID"
    assert store.receivables[bill["receivable_id"]]["status"] == "SETTLED"   # the flour e-cheque is used up
    assert any(e["type"] == "debt.paid" and e["payload"]["fully_paid"] for e in store.events)


def test_declining_frees_the_debt_again():
    rcv = approved_invoice()
    owe(BAKERY, MILL, 300_000)
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).json()
    call("POST", f"/assignments/{a['id']}/decline", MILL)
    assert call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).status_code == 201
