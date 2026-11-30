"""The team's v2 late-payment model: part of the decision (Low = normal price, Medium = dearer, High = refused)."""
import shutil

import pytest
from fastapi.testclient import TestClient

from app.core.store import store
from app.decisioning import v2_score
from app.main import app

client = TestClient(app)

# Tests that need the trained model are skipped when it is absent; the rules-only and tamper tests always run.
_ALWAYS = {"test_tampered_model_file_is_refused", "test_absent_model_means_rules_only", "test_the_older_configured_check_wins"}


@pytest.fixture(autouse=True)
def _skip_without_model(request):
    if request.node.name not in _ALWAYS:
        from payhelp import _MODEL
        import importlib.util
        if not _MODEL.is_file() or importlib.util.find_spec("lightgbm") is None:
            pytest.skip("AI late-payment model not included in this copy (train it with payoto_ml, see README)")


def call(method, path, who, json=None):
    return client.request(method, "/api/v1" + path, headers={"X-Acting-As": who}, json=json)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for k in ("PAYOTO_ML_MODE", "PAYOTO_ML_V2", "PAYOTO_ML_V2_MODEL", "PAYOTO_ANNUAL_RATE_BPS",
              "PAYOTO_ML_V2_MEDIUM", "PAYOTO_ML_V2_HIGH", "PAYOTO_ML_V2_EXTRA_BPS"):
        monkeypatch.delenv(k, raising=False)
    store.reset()


def quote():
    st = call("POST", "/demo/scenario/approved", "bank").json()
    q = call("POST", f"/receivables/{st['receivable_id']}/quote", "biz_bakery", {"amount_cents": 500_000}).json()
    return store.quotes[q["id"]]  # the bank's full record (the holder sees less, test_confidentiality.py)


def test_low_risk_keeps_the_hero_price():
    q = quote()
    ml = q["decision_data"]["lateness_model"]
    assert ml["mode"] == "decide" and ml["source"] == "v2" and ml["model"] == "material_30d"
    assert ml["score"] < v2_score.REVIEW_AT and ml["history_count"] > 100 and ml["risk"] == "low"
    assert ml["history_source"] == "demo" and not q["decision_data"]["overdue_rule"]["triggered"]
    assert (q["verdict"], q["proceeds_cents"]) == ("ELIGIBLE", 495_890)   # hero numbers unchanged
    assert "LOW_LATE_PAYMENT_RISK" in q["reason_codes"]


def test_medium_risk_raises_the_price(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM", "0.0")   # every score counts as at least medium
    monkeypatch.setenv("PAYOTO_ML_V2_HIGH", "1.0")
    q = quote()
    assert q["decision_data"]["lateness_model"]["risk"] == "medium"
    assert q["verdict"] == "ELIGIBLE" and q["rate_bps"] == 700
    assert q["proceeds_cents"] < 495_890 and "MEDIUM_LATE_PAYMENT_RISK" in q["reason_codes"]


def test_high_risk_is_refused(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM", "0.0")
    monkeypatch.setenv("PAYOTO_ML_V2_HIGH", "0.0")
    q = quote()
    assert q["decision_data"]["lateness_model"]["risk"] == "high"
    assert (q["verdict"], q["status"], q["reason_codes"]) == ("REJECT", "REJECTED", ["HIGH_LATE_PAYMENT_RISK"])


def test_watch_only_never_changes_the_decision(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")
    monkeypatch.setenv("PAYOTO_ML_V2_HIGH", "0.0")
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM", "0.0")
    q = quote()
    assert q["decision_data"]["lateness_model"]["mode"] == "shadow"
    assert (q["verdict"], q["proceeds_cents"]) == ("ELIGIBLE", 495_890)


def test_switched_off_shows_nothing(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "off")
    assert "lateness_model" not in quote()["decision_data"]


def test_tampered_model_file_is_refused(monkeypatch, tmp_path):
    bad = tmp_path / "material_30d.joblib"
    bad.write_bytes(b"not the model that was hashed")
    (tmp_path / "MANIFEST.json").write_text('{"material_30d.joblib": "' + "0" * 64 + '"}', encoding="utf-8")
    monkeypatch.setenv("PAYOTO_ML_V2_MODEL", str(bad))
    q = quote()
    assert q["decision_data"]["lateness_model"]["error"] == "ML_SCORE_UNAVAILABLE"
    assert (q["verdict"], q["reason_codes"]) == ("REVIEW_REQUIRED", ["RISK_CHECK_UNAVAILABLE"])


def test_absent_model_means_rules_only(monkeypatch, tmp_path):
    monkeypatch.setenv("PAYOTO_ML_V2_MODEL", str(tmp_path / "nope.joblib"))
    q = quote()
    ml = q["decision_data"]["lateness_model"]
    assert ml["mode"] == "off" and ml["reason"] == "MODEL_NOT_INCLUDED" and "score" not in ml
    assert (q["verdict"], q["proceeds_cents"]) == ("ELIGIBLE", 495_890)   # hero number, rules only
    r = v2_score.late_risk("biz_market", "biz_bakery", "INV-1", 500_000, store.today(), store.today())
    assert r["score"] is None and r["error"] == "MODEL_NOT_INCLUDED"


def test_the_older_configured_check_wins(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_MODE", "shadow")   # older check on, without a model file: it reports its own error
    ml = quote()["decision_data"]["lateness_model"]
    assert ml.get("source") != "v2"


def test_snapshot_puts_the_financed_invoice_last():
    from datetime import date
    row = v2_score.snapshot("biz_market", "biz_bakery", "INV-9", 500_000, date(2027, 1, 27), date(2026, 11, 28))
    last = row["jinius"]["payables"][-1]
    assert (last["amount_cents"], last["due_date"], last["fully_paid_date"]) == (500_000, "2027-01-27", None)
    assert all(e["fully_paid_date"] is None or e["fully_paid_date"] <= "2026-11-28" for e in row["jinius"]["payables"])


# ---- the material-lateness model, the overdue rule and a badly paying buyer ----

def quote_for(buyer, days, amount=500_000):
    from datetime import timedelta
    due = (store.today() + timedelta(days=days)).isoformat()
    inv = call("POST", "/invoices", "biz_bakery", {"number": f"ML-{buyer}-{days}", "buyer_id": buyer,
                                                   "amount_cents": 800_000, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", buyer).json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", "biz_bakery", {"amount_cents": amount}).json()
    return store.quotes[q["id"]]  # the bank's full record


def test_badly_paying_buyer_waits_for_review_with_no_offer():
    """Seaview Bay Hotel (synthetic): four invoices more than 30 days overdue. No automatic offer."""
    q = quote_for("biz_hotel", 30)
    rule = q["decision_data"]["overdue_rule"]
    assert (q["verdict"], q["reason_codes"], q["proceeds_cents"]) == ("REVIEW_REQUIRED", ["BUYER_OVERDUE_NOW"], 0)
    assert rule["triggered"] and rule["over_limit"] >= 1 and rule["oldest_days"] > 30
    assert "more than 30 days overdue" in q["reasons"][0]
    assert call("POST", f"/quotes/{q['id']}/confirm", "biz_bakery").status_code == 422   # cannot be reserved


def test_buyer_with_recent_overdue_invoices_waits_for_review():
    store.programme["biz_city"] = {"status": "ACTIVE", "limit_cents": 15_000_000, "rate_bps": 850}
    store.buyer_limits["biz_city"] = 15_000_000
    q = quote_for("biz_city", 30)
    assert (q["verdict"], q["reason_codes"]) == ("REVIEW_REQUIRED", ["BUYER_OVERDUE_NOW"])


def test_watch_only_leaves_the_bad_buyer_alone(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2", "shadow")
    q = quote_for("biz_hotel", 30)
    assert q["verdict"] == "ELIGIBLE" and q["decision_data"]["overdue_rule"]["triggered"]


def test_model_alone_rates_an_unusual_invoice_medium():
    """Fresh Market pays 60-day invoices on time; a 30-day one is outside its record, so the score is higher."""
    q = quote_for("biz_market", 30)
    ml = q["decision_data"]["lateness_model"]
    assert not q["decision_data"]["overdue_rule"]["triggered"] and ml["risk"] == "medium"
    assert q["verdict"] == "ELIGIBLE" and q["rate_bps"] == 700 and "MEDIUM_LATE_PAYMENT_RISK" in q["reason_codes"]


def test_medium_can_wait_for_review_instead_of_costing_more(monkeypatch):
    monkeypatch.setenv("PAYOTO_ML_V2_MEDIUM_ACTION", "review")
    q = quote_for("biz_market", 30)
    assert (q["verdict"], q["reason_codes"], q["proceeds_cents"]) == ("REVIEW_REQUIRED", ["MEDIUM_LATE_PAYMENT_RISK"], 0)


def test_score_does_not_depend_on_the_weekday():
    from datetime import date, timedelta
    scores = []
    for shift in range(7):
        ev, as_of = {}, date(2026, 11, 28) + timedelta(days=shift)
        v2_score.annotate(ev, "biz_market", "biz_bakery", "W", 500_000, as_of + timedelta(days=60), as_of)
        scores.append(ev["lateness_model"]["score"])
    assert max(scores) < v2_score.REVIEW_AT and max(scores) - min(scores) < 0.02


def test_same_supplier_history_reaches_the_model():
    """The financed invoice names the supplier the way history does (VAT number), so the features match."""
    from datetime import date
    row = v2_score.snapshot("biz_market", "biz_bakery", "INV-9", 500_000, date(2027, 1, 27), date(2026, 11, 28))
    target = row["jinius"]["payables"][-1]["counterparty_id"]
    assert sum(e["counterparty_id"] == target for e in row["jinius"]["payables"][:-1]) > 10
