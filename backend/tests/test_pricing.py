"""The rate is worked out again on every quote: bank base + the buyer's payment record + the term."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.decisioning import pricing
from app.main import app
from payhelp import needs_model

client = TestClient(app)


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for k in ("PAYOTO_ANNUAL_RATE_BPS", "PAYOTO_BASE_RATE_BPS", "PAYOTO_RATE_MODE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")  # the model's surcharge has its own tests
    store.reset()


def quote(buyer="biz_market", days=60, amount=500_000):
    due = (store.today() + timedelta(days=days)).isoformat()
    inv = call("POST", "/invoices", "biz_bakery", {"number": f"PR-{buyer}-{days}-{len(store.invoices)}",
                                                   "buyer_id": buyer, "amount_cents": 800_000, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", buyer).json()["receivable_id"]
    return call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": amount}).json()


def test_record_part_follows_days_late():
    assert pricing.record_bps(0.6) == 200       # within the 5 day tolerance: pays on time
    assert pricing.record_bps(15) == 350        # same as the bank's 6.50% tier
    assert pricing.record_bps(29.4) == 565
    assert pricing.record_bps(100) == 600       # capped
    assert pricing.record_bps(None) == 400      # no history


def test_term_part_starts_after_60_days():
    assert [pricing.term_bps(d) for d in (30, 60, 61, 90, 91, 120)] == [0, 0, 25, 25, 50, 50]


def test_hero_quote_is_still_5_percent_with_its_parts_shown():
    q = quote()
    p = q["decision_data"]["pricing"]
    assert (q["rate_bps"], q["proceeds_cents"]) == (500, 495_890)
    assert (p["mode"], p["base_bps"], p["record_bps"], p["term_bps"], p["rate_bps"]) == ("dynamic", 300, 200, 0, 500)


def test_a_longer_term_costs_more():
    assert quote(days=90)["rate_bps"] == 525


def test_rate_rises_when_the_buyer_starts_paying_late():
    before = quote()["rate_bps"]
    store.buyer_history["biz_market"] += [{"amount_cents": 100_000, "days_late": 40}] * 60
    after = quote()
    assert before == 500 and after["rate_bps"] > 700
    assert store.quotes[after["id"]]["decision_data"]["pricing"]["recent_days_late"] > 15


def test_never_below_the_agreed_rate():
    store.programme["biz_market"]["rate_bps"] = 850
    q = quote()
    assert q["rate_bps"] == 850 and q["decision_data"]["pricing"]["held_at_agreed"]


def test_agreed_mode_uses_the_agreed_rate_as_it_is(monkeypatch):
    monkeypatch.setenv("PAYOTO_RATE_MODE", "agreed")
    q = quote(days=90)
    assert q["rate_bps"] == 500 and q["decision_data"]["pricing"]["mode"] == "agreed"


def test_one_configured_rate_still_wins(monkeypatch):
    monkeypatch.setenv("PAYOTO_ANNUAL_RATE_BPS", "900")
    q = quote(days=90)
    assert q["rate_bps"] == 900 and q["decision_data"]["pricing"]["mode"] == "fixed"


@needs_model
def test_medium_risk_quote_states_one_final_rate_everywhere(monkeypatch):
    # Every score counts as medium risk, so the model adds its 2% surcharge.
    monkeypatch.setenv("PAYOTO_ML_V2", "decide")
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM", "0")
    monkeypatch.setenv("PAYOTO_ML_V2_HIGH", "1")
    q = quote()
    if q["decision_data"]["lateness_model"].get("error"):
        pytest.skip("model not available here")
    p = q["decision_data"]["pricing"]
    assert q["verdict"] == "ELIGIBLE" and q["rate_bps"] == 700
    assert p["rate_bps"] == 700 and p["risk_bps"] == 200 and p["rate_before_risk_bps"] == 500
    assert sum(x["bps"] for x in p["parts"]) == 700
    assert q["reasons"][0] == ("The request passed the financing rules at a 7% annual rate: "
                               "3% bank base + 2% buyer's payment record + 2% late-payment risk.")
    assert not any("5% annual" in r for r in q["reasons"])


def test_low_risk_quote_parts_add_up_to_the_rate():
    q = quote(days=90)
    p = q["decision_data"]["pricing"]
    assert q["rate_bps"] == p["rate_bps"] == 525 and p["risk_bps"] == 0
    assert "5.25% annual rate" in q["reasons"][0]


def test_bank_base_rate_is_a_setting(monkeypatch):
    monkeypatch.setenv("PAYOTO_BASE_RATE_BPS", "350")
    assert quote()["rate_bps"] == 550
