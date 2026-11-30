"""Final backend fixes from the end-to-end testers: notifications, Jinius duplicates, a suspended buyer's
record, what is still owed on a defaulted e-cheque, plain texts and the advisor's role."""
import io
import urllib.error
import urllib.request
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.adapters import jinius
from app.core import notifications, service
from app.core.store import store
from app.main import app
from app.shared import outbound
from app.shared.errors import AppError

client = TestClient(app)
BAKERY, MILL, FARMER, MARKET, CITY, HOTEL, BANK = ("biz_bakery", "biz_mill", "biz_farmer", "biz_market",
                                                   "biz_city", "biz_hotel", "bank")


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh():
    store.reset()
    yield
    store.clock = None
    store.reset()


def bill(seller, buyer, cents, days=30):
    inv = service.issue_invoice(seller, f"B-{seller}-{buyer}-{cents}", buyer, cents, store.today() + timedelta(days=days))
    return service.approve_invoice(buyer, inv["id"])


def past_due(rcv, days=5):
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=days)


# ---- 2: a cleared debt circle names only the company's direct counterparties --------------------

def test_circle_notice_names_only_direct_counterparties():
    from app.core import clearing
    bill(MILL, BAKERY, 300_000)      # Eleni owes Stonegrind
    bill(CITY, MILL, 200_000)        # Stonegrind owes City Services
    bill(FARMER, CITY, 150_000)      # City Services owes Hillside Farm
    bill(BAKERY, FARMER, 100_000)    # Hillside Farm owes Eleni: a circle of four
    clearing.run("bank")
    note = next(n for n in notifications.for_org(BAKERY) if n["kind"] == "clearing.done")
    assert note["text"] == ("Your bills with Stonegrind Flour and Hillside Farm were cleared in a debt circle: "
                            "€1,000.00 less owed, no cash moved.")
    assert "City Services" not in note["title"] + note["text"]          # not Eleni's counterparty
    city = next(n for n in notifications.for_org(CITY) if n["kind"] == "clearing.done")
    assert "Stonegrind Flour" in city["text"] and "Hillside Farm" in city["text"]
    assert "Eleni" not in city["text"]
    assert not [n for n in notifications.for_org(MARKET) if n["kind"] == "clearing.done"]


# ---- 8: every seller of a piece hears that nothing more comes to it ----------------------------

def test_every_seller_of_a_piece_is_told_the_due_date_payment():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"])
    assert call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 800_000}).status_code == 201
    mill = [n for n in notifications.for_org(MILL) if n["kind"] == "settlement.paid_in_full"]
    assert len(mill) == 1 and "nothing more comes to you" in mill[0]["text"]
    assert "800" not in mill[0]["text"] and "Eleni" not in mill[0]["text"]       # its own piece only
    bakery = [n for n in notifications.for_org(BAKERY) if n["kind"] == "settlement.paid_in_full"]
    assert len(bakery) == 1
    receipt = next(n for n in notifications.for_org(MARKET) if n["kind"] == "settlement.receipt")
    assert "stl_" not in receipt["text"]                                        # no internal ids


# ---- 3: a number only Jinius knows is the same 409 DUPLICATE_NUMBER, never raw JSON -------------

def test_jinius_already_exists_maps_to_duplicate_number(monkeypatch):
    service.issue_invoice(BAKERY, "INV-0007", MARKET, 1000, store.today() + timedelta(days=30))
    monkeypatch.setattr(jinius, "mode", lambda: "sandbox")
    monkeypatch.setattr(jinius, "_token", lambda org: "t")

    def refuse(*a, **k):
        raise outbound.error("Jinius refused the request (error 409). Nothing was changed there.", True, 409,
                             '{"errors":[{"code":"AlreadyExists","message":"Document number exists"}]}')
    monkeypatch.setattr(jinius, "_send", refuse)
    r = call("POST", "/invoices", BAKERY, {"number": "INV-0006", "buyer_id": MARKET, "amount_cents": 1000,
                                           "due_date": (store.today() + timedelta(days=30)).isoformat()})
    assert r.status_code == 409, r.json()
    err = r.json()["error"]
    assert err["code"] == "DUPLICATE_NUMBER"
    assert err["details"]["suggested_number"] == "INV-0008"            # INV-0007 is taken in the app
    assert "{" not in err["message"] and "AlreadyExists" not in err["message"]


def test_upstream_errors_are_plain_sentences(monkeypatch):
    def boom(*a, **k):
        raise urllib.error.HTTPError("https://x/v3/invoices", 400, "no", {}, io.BytesIO(b'{"secret":"raw"}'))
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(AppError) as e:
        outbound.fetch(urllib.request.Request("https://x/v3/invoices"), 1, "Jinius")
    assert "raw" not in e.value.message and "{" not in e.value.message and "/v3/" not in e.value.message
    assert e.value.upstream_status == 400 and "raw" in e.value.upstream_detail   # kept server side


# ---- 4 and 5: a suspended buyer keeps its record; a defaulted e-cheque is still owed ------------

def test_suspended_buyer_keeps_its_exposure_record():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    past_due(rcv)
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).status_code == 200
    exp = call("GET", f"/buyers/{MARKET}/exposure", BANK)
    assert exp.status_code == 200, exp.json()
    exp = exp.json()
    assert (exp["status"], exp["available_cents"], exp["limit_cents"]) == ("SUSPENDED", 0, 50_000_000)
    own = call("GET", f"/buyers/{MARKET}/exposure", MARKET).json()
    assert own["status"] == "SUSPENDED" and own["available_cents"] == 0
    ov = call("GET", "/bank/overview", BANK).json()
    row = next(b for b in ov["buyers"] if b["buyer_id"] == MARKET)
    assert (row["status"], row["available_cents"], row["limit_cents"]) == ("SUSPENDED", 0, 50_000_000)
    assert ov["limit_scope"] == "active programme members only"
    assert ov["limit_cents"] == sum(b["limit_cents"] for b in ov["buyers"] if b["status"] == "ACTIVE")
    assert MARKET not in [b["buyer_id"] for b in ov["buyers"] if b["status"] == "ACTIVE"]


def test_a_defaulted_echeque_still_shows_what_is_owed():
    call("POST", "/demo/scenario/approved", BANK)
    inv = next(i for i in store.invoices.values() if i["seller_id"] == BAKERY and i["buyer_id"] == MARKET)
    rcv = inv["receivable_id"]
    past_due(rcv)
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).status_code == 200
    mine = [p for p in call("GET", "/positions", BAKERY).json() if p["receivable_id"] == rcv]
    assert mine and all(p["bank_backed"] for p in mine)
    row = next(i for i in call("GET", "/invoices", MARKET).json() if i["id"] == inv["id"])
    edge = next(e for e in call("GET", "/network", MARKET).json()["edges"] if e["invoice_id"] == inv["id"])
    assert row["open_cents"] == edge["open_cents"] == 800_000


# ---- 1: programme status is the bank's to know ---------------------------------------------------

def test_suspension_is_hidden_from_everyone_but_the_bank_and_the_buyer():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    past_due(rcv)
    call("POST", f"/bank/receivables/{rcv}/not-paid", BANK)
    for who in (BAKERY, MILL, FARMER, CITY, HOTEL):
        orgs = {o["org_id"]: o for o in call("GET", "/orgs", who).json()}
        nodes = {n["org_id"]: n for n in call("GET", "/network", who).json()["nodes"]}
        for view in (orgs, nodes):
            for org_id, o in view.items():
                if org_id != who:
                    assert "programme_status" not in o and "suspended_reason" not in o, (who, org_id)
    assert "bank_approved" not in {o["org_id"]: o for o in call("GET", "/orgs", FARMER).json()}[MARKET]
    assert {o["org_id"]: o for o in call("GET", "/orgs", BAKERY).json()}[MARKET]["bank_approved"] is False
    assert {o["org_id"]: o for o in call("GET", "/orgs", MARKET).json()}[MARKET]["programme_status"] == "SUSPENDED"
    assert "programme_status" not in {o["org_id"]: o for o in client.get("/api/v1/orgs").json()}[MARKET]


# ---- 7, 9, 12, holder labels ----------------------------------------------------------------------

def test_bank_decline_without_reason_stores_none():
    call("POST", "/demo/scenario/approved", BANK)
    rcv = next(i for i in store.invoices.values() if i["seller_id"] == BAKERY and i["buyer_id"] == MARKET)["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 100_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    assert call("POST", f"/bank/funding/{q['id']}/decline", BANK, {"reason": "Declined by the bank"}).status_code == 200
    assert store.quotes[q["id"]]["decline_reason"] is None
    note = next(n for n in notifications.for_org(BAKERY) if n["kind"] == "bank.declined")
    assert "Declined by the bank" not in note["text"]


def test_max_levels_message_says_how_much_can_pass():
    sale = bill(BAKERY, MARKET, 800_000, days=60)
    rcv = sale["receivable_id"]
    flour, canteen = bill(MILL, BAKERY, 300_000), bill(BAKERY, MILL, 100_000)
    a = service.propose_assignment(BAKERY, rcv, MILL, 300_000, "flour", flour["id"])
    service.answer_assignment(MILL, a["id"], accept=True)
    b = service.propose_assignment(MILL, rcv, BAKERY, 100_000, "canteen", canteen["id"])
    service.answer_assignment(BAKERY, b["id"], accept=True)
    loop = bill(MILL, BAKERY, 600_000)
    with pytest.raises(AppError) as e:
        service.propose_assignment(BAKERY, rcv, MILL, 600_000, "more flour", loop["id"])
    assert e.value.code == "MAX_LEVELS_REACHED"
    assert e.value.message.startswith("You can pass on up to EUR 5,000.00 of this e-cheque")


def test_holder_rate_line_says_rated_by_the_bank():
    call("POST", "/demo/scenario/approved", BANK)
    rcv = next(i for i in store.invoices.values() if i["seller_id"] == BAKERY and i["buyer_id"] == MARKET)["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 100_000}).json()
    pricing = q["decision_data"]["pricing"]
    if pricing.get("mode") == "dynamic":
        assert pricing["record_label"] == "Buyer's payment record, as rated by the bank"
        assert pricing["record_has_history"] is True
        assert "recent_days_late" not in pricing


def test_holder_events_carry_a_label_for_its_own_piece():
    call("POST", "/demo/scenario/funded", BANK)
    evs = call("GET", "/events", MILL).json()
    approved = [e for e in evs if e["type"] == "invoice.approved"]
    assert approved and all(e["payload"]["piece_label"].startswith("e-cheque from Magics Fresh Market due ")
                            and e["payload"]["piece_cents"] == 300_000 for e in approved)
    notices = [e for e in evs if e["type"] == "jinius.notice_attached"]
    assert all("piece_label" in e["payload"] and "invoice_number" not in e["payload"] for e in notices)


# ---- 6 and 10: no internal ids or stale hints ------------------------------------------------------

def test_delivery_invoice_numbers_and_circle_hint(monkeypatch):
    from app.receipt import service as receipt
    d = {"id": "dlv_0004", "order_ref": "PO-2026-118", "seller_id": BAKERY}
    assert next(receipt._numbers(d)) == "INV-PO-2026-118"
    assert receipt.next_order_ref(BAKERY) == "PO-2026-118"
    monkeypatch.setenv("PAYOTO_AUTO_CLEARING", "on")
    out = call("POST", "/demo/scenario/circle", BANK).json()
    assert out["cleared"] is True and "POST /api/v1/bank/clearing" not in out["next"]


# ---- 11: OTO answers about the caller's own role --------------------------------------------------

def test_oto_answers_a_buyer_about_its_own_payments():
    from app.advisor import chat
    call("POST", "/demo/scenario/approved", BANK)
    r = chat.chat([{"role": "user", "content": "Tell me about Eleni's Bakery invoices"}], MARKET)
    assert "no invoices with" not in r["reply"].lower()
    assert r["evidence"][0]["tool"] == "my_bills" and "Eleni's Bakery" in r["reply"]
    assert "Stonegrind" not in r["reply"]                         # never who holds a piece
    chips = call("GET", "/advisor/suggestions", MARKET).json()["suggestions"]
    assert chips and not any("get paid early" in c for c in chips)
    assert any("get paid early" in c for c in call("GET", "/advisor/suggestions", BAKERY).json()["suggestions"])


def test_circle_scenario_uses_companies_jinius_can_serve(monkeypatch):
    from app.core import demo_ops
    assert FARMER in {o for s, b, _, _ in demo_ops.circle_bills() for o in (s, b)}     # mock: the farm
    monkeypatch.setattr(jinius, "mode", lambda: "sandbox")
    monkeypatch.setattr(jinius, "configured", lambda org: org in jinius.COMPANIES)
    bills = demo_ops.circle_bills()
    used = {o for s, b, _, _ in bills for o in (s, b)}
    assert FARMER not in used and CITY in used and used <= set(jinius.COMPANIES)
    assert [c for _, _, c, _ in bills] == [c for _, _, c, _ in demo_ops.CIRCLE]      # same amounts
