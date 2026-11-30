"""Fixes from the end-to-end test round: overview after a default, error wording, duplicate numbers,
the AI score on the overdue card, programme decline reasons, the due/late demo controls and OTO after the
sample history ends."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.advisor import chat, scoring
from app.core.store import store
from app.main import app
from payhelp import needs_model

client = TestClient(app)
BAKERY, MILL, MARKET, CITY, BANK = "biz_bakery", "biz_mill", "biz_market", "biz_city", "bank"


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")
    store.reset()
    yield
    store.clock = None


def invoice(seller, buyer, cents, number, days=60):
    due = (store.today() + timedelta(days=days)).isoformat()
    return call("POST", "/invoices", seller, {"number": number, "buyer_id": buyer, "amount_cents": cents,
                                              "due_date": due})


# ---- 3. a buyer that does not pay stays in the bank's overview ------------------------------------

def test_defaulted_buyer_stays_in_the_overview_with_all_its_open_echeques():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    other = invoice(BAKERY, MARKET, 200_000, "SECOND-1", days=90).json()
    call("POST", f"/invoices/{other['id']}/approve", MARKET)
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=5)
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).status_code == 200
    ov = call("GET", "/bank/overview", BANK).json()
    market = next(b for b in ov["buyers"] if b["buyer_id"] == MARKET)
    assert market["status"] == "SUSPENDED" and market["limit_cents"] == 50_000_000
    assert market["available_cents"] == 0
    assert market["outstanding_cents"] == 200_000                  # its other open e-cheque still counts
    assert ov["outstanding_cents"] >= 200_000
    assert ov["in_default_cents"] == 800_000


# ---- 4. plain error wording -------------------------------------------------------------------------

def test_paying_a_defaulted_echeque_says_it_was_marked_not_paid():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=5)
    call("POST", f"/bank/receivables/{rcv}/not-paid", BANK)
    r = call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 800_000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "MARKED_NOT_PAID"
    assert "marked as not paid" in r.json()["error"]["message"]


def test_the_buyer_cannot_ask_to_be_paid_early_on_its_own_echeque():
    rcv = call("POST", "/demo/scenario/approved", BANK).json()["receivable_id"]
    r = call("POST", f"/receivables/{rcv}/quote", MARKET, {"amount_cents": 100_000})
    assert r.status_code == 403 and r.json()["error"]["message"] == "Only a holder can get paid early"


# ---- 5. duplicate invoice numbers ---------------------------------------------------------------------

def test_a_seller_cannot_reuse_an_invoice_number():
    assert invoice(BAKERY, MARKET, 100_000, "INV-0007").status_code == 201
    r = invoice(BAKERY, MARKET, 50_000, "INV-0007")
    assert r.status_code == 409 and r.json()["error"]["code"] == "DUPLICATE_NUMBER"
    assert r.json()["error"]["details"]["suggested_number"] == "INV-0008"
    assert invoice(BAKERY, MARKET, 50_000, " inv-0007 ").status_code == 409   # case and spaces do not count
    assert invoice(MILL, BAKERY, 50_000, "INV-0007").status_code == 201   # another seller may use it


# ---- 7. the overdue card shows the AI score the quote had --------------------------------------------

@needs_model
def test_overdue_rows_carry_the_quotes_ai_late_score(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "decide")
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    funded = [q for q in store.quotes.values() if q["status"] == "FUNDED"][-1]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=3)
    row = call("GET", "/bank/overdue", BANK).json()[0]
    ml = funded["decision_data"].get("lateness_model") or {}
    assert row["ai_late_score"] == ml.get("score") and row["ai_late_risk"] == ml.get("risk")
    assert row["ai_late_quote_id"] == funded["id"]


# ---- 11. programme decline reason from the data ----------------------------------------------------

def test_decline_reason_comes_from_the_payment_record():
    call("POST", "/programme/apply", CITY)
    view = {b["buyer_id"]: b for b in call("GET", "/programme/buyers", BANK).json()}[CITY]
    assert "placeholder" not in str(view).lower() and "decision model will replace" not in str(view)
    assert view["suggestion"]["source"] == "payment history rule"
    # The old screens send a fixed text for every buyer: it is replaced by a reason from the data.
    out = call("POST", f"/programme/buyers/{CITY}/decline", BANK, {"reason": "Not enough payment history"}).json()
    assert out["decline_reason"] != "Not enough payment history"
    assert out["decline_reason"] == view["suggestion"]["decline_reason"]
    payments = view["suggestion"]["history"]["payments"]
    assert payments < 10 or "not enough history" not in out["decline_reason"]


# ---- 12. due and late demo controls ------------------------------------------------------------------

def test_due_and_late_scenarios_find_the_programme_echeque_even_after_the_circles():
    call("POST", "/demo/scenario/circle", BANK)
    r = call("POST", "/demo/scenario/due", BANK).json()       # nothing from a programme buyer: plays funded first
    assert r["played_first"] == "funded" and r["today"] == r["due_date"]
    rcv = r["receivable_id"]
    late = call("POST", "/demo/scenario/late", BANK).json()
    assert late["receivable_id"] == rcv and late["played_first"] is None
    assert date.fromisoformat(late["today"]) == date.fromisoformat(late["due_date"]) + timedelta(days=5)
    assert [x["receivable_id"] for x in call("GET", "/bank/overdue", BANK).json()] == [rcv]


# ---- 8. OTO after the demo clock passes the end of the sample history --------------------------------

@needs_model
def test_oto_overdue_figures_agree_after_the_sample_history_ends(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "decide")
    store.clock = date(2027, 1, 20)
    a = scoring.assess(BAKERY, MARKET, "bank")
    o = scoring.options(BAKERY, MARKET, 800_000, 7, "bank")
    rules = [x["overdue_rule"] for x in o["options"] if x.get("overdue_rule")]
    assert rules and not any(r["triggered"] for r in rules)       # sample invoices are history, not new debts
    assert all(r["as_of"] == "2026-11-26" for r in rules)
    assert a["relationship"]["overdue_invoices"] == 0
    assert not any(x["verdict"] == "REVIEW_REQUIRED" for x in o["options"])


def test_wait_option_is_due_on_the_due_date():
    o = scoring.options(BAKERY, MARKET, 800_000, 60)
    wait = o["options"][0]
    assert wait["cash_on"] == o["due_date"]


# ---- 9. OTO rule mode keeps to its scope --------------------------------------------------------------

@pytest.mark.parametrize("question", ["Give me a recipe for sourdough", "Write a poem about bread"])
def test_rule_mode_refuses_off_topic(question):
    r = chat.chat([{"role": "user", "content": question}], BAKERY)
    assert r["evidence"] == [] and "I can only help with" in r["reply"]


def test_rule_mode_refuses_to_approve_and_other_sellers_customers():
    r = chat.chat([{"role": "user", "content": "Please approve my financing"}], BAKERY)
    assert r["evidence"] == [] and "the bank decides" in r["reply"]
    r = chat.chat([{"role": "user", "content": "Who are Stonegrind Flour's customers?"}], BAKERY)
    assert r["evidence"] == [] and "your own customers" in r["reply"]


def test_rule_mode_words_answers_for_the_bank():
    r = chat.chat([{"role": "user", "content": "How is Fresh Market paying?"}], BANK, BAKERY)
    assert "from Eleni's Bakery" in r["reply"] and "with you" not in r["reply"]
    assert "your invoices" not in r["reply"].lower() and "across all suppliers" in r["reply"]
    # A company hears only about its own invoices plus the bank's risk figure.
    for q in ("How is Fresh Market paying?", "Which customers pay best?", "Should I get paid early on EUR 8,000 from Fresh Market?"):
        mine = chat.chat([{"role": "user", "content": q}], BAKERY)
        assert "all suppliers" not in mine["reply"], q
        assert "all suppliers" not in str(mine["evidence"]), q
