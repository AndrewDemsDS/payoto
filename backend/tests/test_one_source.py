"""One source of truth: OTO, the funding quote and the bank screens agree on the same numbers.

- Late-payment risk: OTO quotes the decision model's "chance of paying 30+ days late" for the same buyer,
  amount and due date as the quote, so the two are equal.
- Days late: one figure (last 90 days, payments to all suppliers) on the quote, the Buyers page and OTO.
- Bank overview: cash paid out, face bought, owed to the bank, in default, limit used.
- Mock Bank of Cyprus balances move with payouts and settlements.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.adapters import boc
from app.advisor import chat, scoring
from app.core.store import store
from app.main import app
from payhelp import needs_model

client = TestClient(app)
BAKERY, MILL, MARKET, BANK = "biz_bakery", "biz_mill", "biz_market", "bank"
OPEN = boc.MOCK_OPENING_CENTS


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("PAYOTO_ML_V2", raising=False)  # the model decides, as in the demo
    store.reset()


def approved() -> str:
    r = call("POST", "/demo/scenario/approved", BANK)
    assert r.status_code == 200, r.json()
    return r.json()["receivable_id"]


def balances() -> dict:
    return {a["org_id"]: a["available_cents"] for a in call("GET", "/bank/accounts", BANK).json()}


# ---- late-payment risk and days late -------------------------------------------------------------

@needs_model
def test_oto_quotes_the_same_late_risk_as_the_quote():
    rcv = approved()
    days = (date.fromisoformat(store.receivables[rcv]["due_date"]) - store.today()).days
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 800_000}).json()
    quoted = q["decision_data"]["lateness_model"]["score"]

    o = scoring.options(BAKERY, MARKET, 800_000, days)
    a = scoring.assess(BAKERY, MARKET)
    assert o["late_risk"]["score"] == quoted == a["late_risk"]["score"]
    assert o["late_score_for_this_invoice"]["score"] == a["late_model"]["score"] == quoted  # old keys agree
    assert o["invoice"]["receivable_id"] == rcv
    number = store.invoices[store.receivables[rcv]["invoice_id"]]["number"]
    assert number in o["late_risk"]["scope"] and number in a["late_risk"]["scope"]
    shown = f"{quoted * 100:.1f}%"  # as the quote screen writes it
    assert o["late_risk"]["text"].startswith(f"{shown} chance of paying 30+ days late")


def test_a_different_amount_says_what_it_is_for():
    approved()
    o = scoring.options(BAKERY, MARKET, 300_000, 60)
    assert o["invoice"] is None
    assert o["late_risk"]["scope"].startswith("for this EUR 3,000.00 invoice due ")


def test_one_days_late_figure_everywhere():
    rcv = approved()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}).json()
    pricing = store.quotes[q["id"]]["decision_data"]["pricing"]  # the bank's record
    history = {r["org_id"]: r for r in call("GET", "/bank/counterparties", BANK).json()}[MARKET]["payment_history"]
    # The bank's view: the one all-suppliers figure the quote's rate uses.
    a = scoring.assess(BAKERY, MARKET, "bank")
    o = scoring.options(BAKERY, MARKET, 500_000, 60, "bank")
    figure = history["recent_avg_days_late"]
    assert figure == pricing["recent_days_late"] == a["late_days"]["avg_days_late"] == o["expected_delay_days"]
    assert pricing["recent_window"] == history["recent_window"] == a["late_days"]["window"] == "last 90 days"
    assert f"{figure} days late on average over the last 90 days, across all suppliers" in a["summary"]
    # A business sees only its own invoices with the customer: never the all-suppliers figure.
    mine = scoring.assess(BAKERY, MARKET)
    own = mine["relationship"]["recent_avg_days_late"]
    assert mine["late_days"]["avg_days_late"] == own and mine["late_days"]["scope"] == "your invoices to this customer"
    assert "all suppliers" not in mine["summary"] and "buyer_with_all_suppliers" not in mine
    assert scoring.options(BAKERY, MARKET, 500_000, 60)["expected_delay_days"] == own


@needs_model
def test_rule_answers_carry_only_the_shared_numbers():
    rcv = approved()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 800_000}).json()
    shown = f"{q['decision_data']['lateness_model']['score'] * 100:.1f}%"
    reply = chat.chat([{"role": "user", "content": "How is Fresh Market paying?"}], BAKERY)
    assert reply["mode"] == "rules"
    # No amount asked: OTO scores the open e-cheque, so its numbers are the quote's.
    assert [e["tool"] for e in reply["evidence"]] == ["assess_customer", "score_options"]
    assert f"{shown} chance of paying 30+ days late for invoice" in reply["reply"]
    assert "7 days late" not in reply["reply"] and "more than a week" not in reply["reply"]


def test_llm_payload_has_one_late_risk_and_no_seller_only_days_late():
    approved()
    import json
    slim = json.loads(chat._compact(scoring.assess(BAKERY, MARKET)))
    assert "late_risk" in slim and "late_model" not in slim
    assert "recent_avg_days_late" not in slim["relationship"] and "avg_days_late" not in slim["relationship"]
    assert slim["late_days"]["window"] == "last 90 days"


# ---- bank overview -------------------------------------------------------------------------------

def test_overview_shows_cash_face_owed_and_limit_used():
    call("POST", "/demo/scenario/funded", BANK)
    ov = call("GET", "/bank/overview", BANK).json()
    assert (ov["cash_paid_out_cents"], ov["face_bought_cents"], ov["owed_to_bank_cents"]) == (793_424, 800_000, 800_000)
    assert ov["in_default_cents"] == 0 and ov["funded_cents"] == 800_000  # old key kept
    market = next(b for b in ov["buyers"] if b["buyer_id"] == MARKET)
    assert market["limit_used_cents"] == 800_000 == market["limit_cents"] - market["available_cents"]
    assert market["limit_used_share"] == round(800_000 / market["limit_cents"], 4)
    impact = call("GET", "/bank/impact", BANK).json()
    assert impact["cash_paid_out_cents"] == impact["paid_early_cents"] == 793_424
    assert impact["face_bought_cents"] == 800_000


def test_owed_to_bank_counts_only_the_banks_pieces():
    rcv = approved()
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}).json()
    call("POST", f"/quotes/{q['id']}/confirm", BAKERY)
    call("POST", f"/funding/{q['id']}/approve", BANK)
    ov = call("GET", "/bank/overview", BANK).json()
    assert ov["outstanding_cents"] == 800_000 and ov["owed_to_bank_cents"] == 500_000


def test_not_paid_moves_the_bank_pieces_into_default():
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"]) + timedelta(days=5)
    assert call("POST", f"/bank/receivables/{rcv}/not-paid", BANK).status_code == 200
    ov = call("GET", "/bank/overview", BANK).json()
    assert (ov["in_default_cents"], ov["in_default_bank_cents"], ov["owed_to_bank_cents"]) == (800_000, 800_000, 0)
    assert ov["cash_paid_out_cents"] == 793_424


# ---- mock bank balances --------------------------------------------------------------------------

def test_mock_balances_move_with_payouts_and_settlement():
    assert set(balances().values()) == {OPEN}
    rcv = call("POST", "/demo/scenario/funded", BANK).json()["receivable_id"]
    b = balances()
    assert b[BANK] == OPEN - 793_424
    assert (b[BAKERY], b[MILL], b[MARKET]) == (OPEN + 495_890, OPEN + 297_534, OPEN)

    store.clock = date.fromisoformat(store.receivables[rcv]["due_date"])
    r = call("POST", "/settlements", MARKET, {"receivable_id": rcv, "amount_cents": 800_000})
    assert r.status_code == 201, r.json()
    b = balances()
    assert b[MARKET] == OPEN - 800_000 and b[BANK] == OPEN - 793_424 + 800_000  # the bank earned EUR 65.76
    assert sum(b.values()) == OPEN * len(b)  # money only moves between accounts

    call("POST", "/demo/reset", BANK)
    store.reset()
    assert set(balances().values()) == {OPEN}
