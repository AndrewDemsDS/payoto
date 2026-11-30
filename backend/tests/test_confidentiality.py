"""Each company sees only its own data and the minimum it needs about a counterparty for the deal in hand.

Story: Eleni is paid early for EUR 5,000 of her EUR 8,000 e-cheque from Fresh Market, passes EUR 3,000 to
Stonegrind for flour, Stonegrind is paid early for it, and Fresh Market pays on the due date. Then every
role calls every GET endpoint. Who holds which piece, who was paid early, for how much and at what price,
bank references and balances, and how a buyer pays other suppliers are for the bank only.
"""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MILL, FARMER, MARKET, CITY, HOTEL = "biz_bakery", "biz_mill", "biz_farmer", "biz_market", "biz_city", "biz_hotel"
COMPANIES = (BAKERY, MILL, FARMER, MARKET, CITY, HOTEL)
FINANCING_KEYS = {"proceeds_cents", "discount_cents", "fee_cents", "payout", "payout_attempt", "bank_payment",
                  "bank_fee_full_cents", "bank_late_cost_cents", "limit_used_cents", "funded_cents",
                  "buyer_limit_left_cents", "available_cents"}


def headers(who):
    if who in ("u_bank_analyst", "u_bank_operator"):
        token = client.post("/api/v1/auth/demo-login", json={"user_id": who}).json()["token"]
        return {"Authorization": f"Bearer {token}"}
    return {"X-Acting-As": who}


def get(path, who):
    return client.get("/api/v1" + path, headers=headers(who))


@pytest.fixture(scope="module")
def story():
    store.reset()
    r = client.post("/api/v1/demo/scenario/funded", headers={"X-Acting-As": "bank"}).json()
    rcv = r["receivable_id"]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"])
    stl = client.post("/api/v1/settlements", headers={"X-Acting-As": MARKET},
                      json={"receivable_id": rcv, "amount_cents": 800_000})
    assert stl.status_code == 201, stl.json()
    quotes = {q["holder_id"]: q for q in store.quotes.values() if q["status"] == "FUNDED"}
    yield {"rcv": rcv, "number": r["invoice_number"], "settle_reply": stl.json(), "quotes": quotes,
           "flour": r["flour_bill"]["number"]}
    store.clock = None


def paths(rcv):
    return ["/me", "/invoices", "/invoice-templates", "/positions", f"/receivables/{rcv}/positions",
            f"/buyers/{MARKET}/exposure", "/events", "/notifications", "/network",
            "/programme/me", "/programme/buyers", "/deliveries", "/stickers", "/integrations/status",
            "/advisor/sellers", "/advisor/customers", f"/advisor/assess/{MARKET}", "/advisor/history",
            "/bank/overview", "/bank/impact", "/bank/funding-queue", "/bank/overdue", "/bank/clearing",
            "/bank/claims", f"/bank/receivables/{rcv}", "/bank/counterparties", "/bank/accounts"]


def collect(who, rcv) -> dict:
    out = {}
    for p in paths(rcv):
        r = get(p, who)
        out[p] = (r.status_code, r.json() if r.headers.get("content-type", "").startswith("application/json") else None)
    return out


def walk(value, path=""):
    """Every (key, value) pair in a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, v
            yield from walk(v, f"{path}.{k}")
    elif isinstance(value, list):
        for v in value:
            yield from walk(v, path)


@pytest.mark.parametrize("who", COMPANIES)
def test_a_company_sees_no_one_elses_financing(story, who):
    seen = collect(who, story["rcv"])
    for p in seen:
        if p.startswith("/bank/") or p == "/programme/buyers":
            assert seen[p][0] == 403, (who, p)
    others = [q for h, q in story["quotes"].items() if h != who]
    for p, (status, body) in seen.items():
        if status != 200:
            continue
        text = json.dumps(body)
        for q in others:  # another holder's quote: its id, proceeds, discount and bank reference
            assert q["id"] not in text, (who, p)
            assert str(q["proceeds_cents"]) not in text, (who, p, "proceeds")
            assert (q.get("payout") or {}).get("ref", "never") not in text, (who, p, "bank ref")
        for k, v in walk(body):
            assert k != "grade", (who, p, "the grade is the bank's internal rating")
            own_terms = who in (MARKET, CITY, HOTEL) and p in ("/programme/me", "/network")  # a buyer's own agreed terms
            assert k not in ("rate_bps", "agreed_bps") or p.startswith("/advisor") or own_terms or v is None, (who, p, k)
            if k in FINANCING_KEYS and p not in ("/events", "/notifications"):  # own funding events: checked above
                assert p.startswith("/advisor"), (who, p, k)  # OTO previews of the company's own options only
            assert k != "buyer_with_all_suppliers", (who, p)
            assert k != "overdue_rule", (who, p)
            if k == "scope":
                assert v != "payments to all suppliers", (who, p, "a buyer's record with other suppliers")


def test_the_buyer_sees_only_whom_to_pay(story):
    seen = collect(MARKET, story["rcv"])
    text = json.dumps({p: b for p, (s, b) in seen.items() if s == 200 and p not in ("/advisor/history",)})
    assert "biz_mill" not in text and "Stonegrind" not in text        # who holds a piece
    assert all(p["holder"] == MARKET for p in seen[f"/receivables/{story['rcv']}/positions"][1] or [])
    assert seen[f"/receivables/{story['rcv']}/positions"][1] == []
    assert seen[f"/buyers/{MARKET}/exposure"][1] == {"buyer_id": MARKET, "limit_cents": 50_000_000}
    reply = story["settle_reply"]
    assert reply["paid_to"] == "Bank of Cyprus" and "allocations" not in reply and "payment" not in reply
    for e in seen["/events"][1]:
        assert "allocations" not in e["payload"] and "payment" not in e["payload"], e["type"]
        assert e["type"] not in ("funding.confirmed", "quote.created", "quote.reserved", "jinius.notice_attached")


def test_the_mill_sees_only_its_own_piece(story):
    seen = collect(MILL, story["rcv"])
    text = json.dumps({p: b for p, (s, b) in seen.items() if s == 200 and p != "/advisor/history"})
    assert story["number"] not in text                                 # Eleni's invoice number
    assert "495890" not in text and "800000" not in text               # Eleni's proceeds, the whole invoice
    pieces = seen[f"/receivables/{story['rcv']}/positions"][1]
    assert pieces and all(p["holder"] == MILL for p in pieces)
    own = story["quotes"][MILL]
    assert any(e["type"] == "funding.confirmed" and e["payload"]["proceeds_cents"] == own["proceeds_cents"]
               for e in seen["/events"][1])                           # its own early payment, yes
    # It sold its piece to the bank, so the due-date payment is none of its business.
    assert not [e for e in seen["/events"][1] if e["type"] == "settlement.done"]


def test_eleni_sees_her_pieces_and_that_stonegrind_accepted(story):
    seen = collect(BAKERY, story["rcv"])
    text = json.dumps({p: b for p, (s, b) in seen.items() if s == 200})
    assert "297534" not in text                                        # the mill's proceeds
    assert any(n["title"] == "Stonegrind Flour accepted your €3,000.00 piece" for n in seen["/notifications"][1])
    for e in seen["/network"][1]["edges"]:
        assert all(h["holder_id"] == BAKERY for h in e["holders"])


@pytest.mark.parametrize("who", (CITY, HOTEL, FARMER))
def test_bystanders_see_nothing_of_the_story(story, who):
    seen = collect(who, story["rcv"])
    text = json.dumps({p: b for p, (s, b) in seen.items() if s == 200 and p != "/advisor/history"})
    assert story["number"] not in text and story["flour"] not in text
    assert seen[f"/receivables/{story['rcv']}/positions"][0] == 403
    assert seen["/notifications"][1] == []
    assert seen["/events"][1] == []


@pytest.mark.parametrize("who", ("u_bank_analyst", "u_bank_operator"))
def test_bank_staff_see_everything(story, who):
    seen = collect(who, story["rcv"])
    for p in paths(story["rcv"]):
        if p in ("/programme/me",):
            continue
        assert seen[p][0] == 200, (who, p, seen[p])
    text = json.dumps({p: b for p, (s, b) in seen.items() if s == 200})
    for q in story["quotes"].values():
        assert q["id"] in text and str(q["proceeds_cents"]) in text
    assert any(k == "grade" for k, _ in walk(seen["/programme/buyers"][1]))


@pytest.mark.parametrize("who", COMPANIES)
def test_programme_status_is_the_banks_to_know(story, who):
    """No company sees another company's programme status, suspension or reason. For its own customers
    only it sees bank_approved; for any other buyer nothing. Its own status stays (/programme/me)."""
    from app.programme.service import customers_of
    mine = customers_of(who)
    orgs = {o["org_id"]: o for o in get("/orgs", who).json()}
    nodes = {n["org_id"]: n for n in get("/network", who).json()["nodes"]}
    for view in (orgs, nodes):
        for org_id, o in view.items():
            if org_id == who:
                continue
            assert not {"programme_status", "suspended_reason", "grade", "rate_bps"} & set(o), (who, org_id, o)
            if "bank_approved" in o:
                assert org_id in mine, (who, org_id, "bank_approved for a buyer that is not its customer")
    for org_id in mine:
        assert isinstance(orgs[org_id]["bank_approved"], bool), (who, org_id)
    if who in (MARKET, CITY, HOTEL):
        assert orgs[who]["programme_status"] == get("/programme/me", who).json()["status"]
    for p, (status, body) in collect(who, story["rcv"]).items():
        if status == 200 and p != "/programme/me":
            assert "SUSPENDED" not in json.dumps(body) and "suspended_reason" not in json.dumps(body), (who, p)


@pytest.mark.parametrize("who", ("u_bank_analyst", "u_bank_operator"))
def test_bank_staff_see_every_programme_status(story, who):
    orgs = {o["org_id"]: o for o in get("/orgs", who).json()}
    assert all("programme_status" in orgs[b] for b in (MARKET, CITY, HOTEL))


def test_errors_do_not_name_other_companies(story):
    r = client.get(f"/api/v1/receivables/{story['rcv']}/positions", headers={"X-Acting-As": CITY})
    assert r.status_code == 403 and "Eleni" not in r.text and "Fresh Market" not in r.text
    r = client.post(f"/api/v1/receivables/{story['rcv']}/quote", headers={"X-Acting-As": CITY},
                    json={"amount_cents": 100})
    assert r.status_code in (403, 422) and "Eleni" not in r.text and "Stonegrind" not in r.text



def test_not_paid_tells_each_holder_only_what_it_kept():
    """After 'not paid', Eleni and the mill each see the early payment they keep, never the other's."""
    store.reset()
    r = client.post("/api/v1/demo/scenario/funded", headers={"X-Acting-As": "bank"}).json()
    rcv = r["receivable_id"]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=5)
    try:
        res = client.post(f"/api/v1/bank/receivables/{rcv}/not-paid", headers=headers("u_bank_operator"))
        assert res.status_code == 200, res.json()
        for org, cents in ((BAKERY, 495_890), (MILL, 297_534)):
            evs = [e for e in get("/events?after=0", org).json() if e["type"] == "receivable.defaulted"]
            assert evs, org
            kept = evs[-1]["payload"]["paid_early"]
            assert [x["holder_id"] for x in kept] == [org]
            assert kept[0]["proceeds_cents"] == cents
        market = [e for e in get("/events?after=0", MARKET).json() if e["type"] == "receivable.defaulted"][-1]
        assert market["payload"]["paid_early"] == []
    finally:
        store.clock = None


def test_failed_payment_and_expired_offer_events_stay_private():
    store.reset()
    store.emit("settlement.failed", receivable_id="rcv_x", buyer_id=MARKET, amount_cents=500, reason="BANK_PAYMENT_REJECTED",
               message="The bank rejected the payment.")
    store.emit("assignment.expired", assignment_id="asg_x", receivable_id="rcv_x", from_id=BAKERY, to_id=MILL,
               amount_cents=700, payable_ref=None)
    seen = {o: {e["type"] for e in get("/events?after=0", o).json()} for o in COMPANIES}
    assert "settlement.failed" in seen[MARKET] and "assignment.expired" in seen[BAKERY]
    for o in COMPANIES:
        assert ("settlement.failed" in seen[o]) == (o == MARKET)
        assert ("assignment.expired" in seen[o]) == (o in (BAKERY, MILL))
    ev = [e for e in get("/events?after=0", MARKET).json() if e["type"] == "settlement.failed"][0]
    assert "reason" not in ev["payload"] and "buyer_id" not in ev["payload"]
    for who in ("u_bank_analyst", "u_bank_operator"):
        assert {"settlement.failed", "assignment.expired"} <= {e["type"] for e in get("/events?after=0", who).json()}
