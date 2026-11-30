"""Advisor: scores follow the synthetic story, options use the decision model, privacy holds.
The chat runs in rule mode (no OPENROUTER_API_KEY), so these tests never call the network."""
import pytest
from fastapi.testclient import TestClient

from app.advisor import model, scoring
from app.main import app
from payhelp import needs_model


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    return TestClient(app)


def h(org):
    return {"X-Acting-As": org, "Idempotency-Key": f"adv-{org}"}


@needs_model
def test_scores_follow_the_story():
    market = scoring.assess("biz_bakery", "biz_market")
    city = scoring.assess("biz_bakery", "biz_city")
    hotel = scoring.assess("biz_bakery", "biz_hotel")
    assert market["band"] == "strong"
    assert hotel["score"] < city["score"] < market["score"]
    assert market["late_model"]["score"] < city["late_model"]["score"]


def test_model_file_matches_decisioning_format():
    m = model.load()
    assert m["format"] == "payoto-history-calendar-logistic-v1"
    assert tuple(m["weights"]) == model.FEATURES


def test_options_use_the_hero_price():
    o = scoring.options("biz_bakery", "biz_market", 800_000, 60)
    full = next(x for x in o["options"] if x["option"].endswith("100%"))
    assert full["verdict"] == "ELIGIBLE" and full["fee_cents"] == 6_575  # 8,000 x 5% x 60/365


def test_untrusted_buyer_has_no_bank_option():
    o = scoring.options("biz_bakery", "biz_city", 300_000, 30)  # City Services is not a programme member
    assert any(x["verdict"] == "NOT_AVAILABLE" for x in o["options"])
    assert o["advice"]["pick"] == "Be careful giving more credit"


@needs_model
def test_bad_payer_in_programme_is_not_paid_early():
    # The hotel is a member on main, but the v2 model / overdue rule stop early payment on its invoices.
    o = scoring.options("biz_bakery", "biz_hotel", 300_000, 30)
    early = [x for x in o["options"] if x["option"].startswith("Get paid today")]
    assert early and all(x["verdict"] != "ELIGIBLE" for x in early)


def test_company_sees_only_its_own_customers(client):
    assert client.get("/api/v1/advisor/customers?seller_id=biz_mill", headers=h("biz_bakery")).status_code == 403
    names = {c["buyer_id"] for c in client.get("/api/v1/advisor/customers", headers=h("biz_bakery")).json()["customers"]}
    assert names == {"biz_market", "biz_city", "biz_hotel", "biz_canteen"}
    assert client.get("/api/v1/advisor/customers?seller_id=biz_mill", headers=h("bank")).status_code == 200


def test_llm_sees_euros_not_cents_and_no_price_for_reviews():
    from app.advisor.chat import _compact
    o = scoring.options("biz_bakery", "biz_market", 800_000, 60)
    text = _compact(o)
    assert '"EUR 7,934.25"' in text and "_cents" not in text
    hotel = scoring.options("biz_bakery", "biz_hotel", 300_000, 30)
    assert all(x["fee_cents"] is None for x in hotel["options"] if x["verdict"] == "REVIEW_REQUIRED")


def test_chat_rule_mode_cites_evidence(client):
    r = client.post("/api/v1/advisor/chat", headers=h("biz_bakery"),
                    json={"messages": [{"role": "user", "content": "Fresh Market owes me 8000 in 60 days"}]})
    d = r.json()
    assert r.status_code == 200 and d["mode"] == "rules"
    assert [e["tool"] for e in d["evidence"]] == ["assess_customer", "score_options"]
    assert "Advice:" in d["reply"]


def test_faq_answers_how_it_works(client):
    from app.advisor import faq
    assert len(faq.entries()) >= 15
    assert faq.search("what are debt circles")[0]["question"] == "What are debt circles?"
    r = client.post("/api/v1/advisor/chat", headers=h("biz_bakery"),
                    json={"messages": [{"role": "user", "content": "How does getting paid early work?"}]})
    d = r.json()
    assert [e["tool"] for e in d["evidence"]] == ["how_payoto_works"]
    assert "See the price" in d["reply"]


def test_follow_up_keeps_the_customer(client):
    msgs = [{"role": "user", "content": "How reliable is Seaview Bay Hotel?"},
            {"role": "assistant", "content": "Weak payer.",
             "used": [{"tool": "assess_customer", "args": {"buyer_id": "biz_hotel"}}]},
            {"role": "user", "content": "What about 5000 for them in 30 days?"}]
    d = client.post("/api/v1/advisor/chat", headers=h("biz_bakery"), json={"messages": msgs}).json()
    assert d["evidence"][0]["args"]["buyer_id"] == "biz_hotel"


def test_llm_history_carries_what_was_looked_up(monkeypatch):
    from app.advisor import chat
    seen = {}
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(chat, "_llm", lambda history, *a: seen.setdefault("h", history) and {"reply": "", "evidence": []})
    chat.chat([{"role": "user", "content": "hi"},
               {"role": "assistant", "content": "ok", "used": [{"tool": "score_options", "args": {"buyer_id": "biz_market", "amount_eur": 8000, "days_to_due": 60}}]},
               {"role": "user", "content": "and 50%?"}], "biz_bakery")
    assert "[Looked up: score_options buyer_id=biz_market, amount_eur=8000, days_to_due=60]" in seen["h"][1]["content"]


def test_earlier_circles_are_the_companys_own(client):
    mine = client.get("/api/v1/circles/earlier", headers=h("biz_market")).json()
    assert mine and all(any("biz_market" in (b["debtor_id"], b["creditor_id"]) for b in c["bills"]) for c in mine)
    every = client.get("/api/v1/circles/earlier", headers=h("bank")).json()
    assert len(every) > len(mine) and every[0]["date"] > every[-1]["date"]
    for c in every:  # the smallest bill clears from every bill in the loop
        assert c["amount_cents"] == min(b["owed_before_cents"] for b in c["bills"])


def test_a_looping_model_answer_falls_back_to_the_rules(monkeypatch):
    from app.advisor import chat as bot
    loop = "You have 53 invoices with them. " + "I'm sorry, " * 80

    class R:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"finish_reason": "stop", "message": {"content": loop}}]}

    class C:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, *a, **k): return R()

    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(bot.httpx, "Client", C)
    out = bot.chat([{"role": "user", "content": "How reliable is Fresh Market?"}], "biz_bakery")
    assert out["mode"] == "rules" and "sorry, i'm sorry" not in out["reply"].lower()
    assert bot.degenerate(loop) and not bot.degenerate("Fresh Market pays on time. " * 3)
