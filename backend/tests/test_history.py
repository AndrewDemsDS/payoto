"""The SYNTHETIC history file: deterministic, consistent, and it tells the intended stories."""
import importlib.util
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app.core.history import HISTORY_FILE, buyer_history, load_history
from app.core.store import store

AS_OF = date(2026, 11, 26)


def _generator():
    path = Path(__file__).resolve().parents[1] / "fixtures" / "generate_history.py"
    spec = importlib.util.spec_from_file_location("generate_history", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _day(stamp):
    return date.fromisoformat(stamp[:10])


def _avg_late(buyer, start, end):
    """Average days late of completed payments made in [start, end]."""
    lates = []
    for inv in load_history()["invoices"]:
        if inv["recipientOrgId"] != buyer:
            continue
        for p in inv["payments"]:
            paid = _day(p["invoicePaymentDate"])
            if p["status"] == "Completed" and start <= paid <= end:
                lates.append(max(0, (paid - _day(inv["dueDate"])).days))
    assert lates, f"no payments for {buyer} between {start} and {end}"
    return sum(lates) / len(lates)


def test_file_is_deterministic():
    assert _generator().render().encode("utf-8") == HISTORY_FILE.read_bytes()


def test_header_marks_it_synthetic():
    data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    assert data["synthetic"] is True and data["seed"] == 42 and data["as_of"] == "2026-11-26"
    assert 400 <= len(data["invoices"]) <= 800


def test_amounts_add_up():
    for inv in load_history()["invoices"]:
        lines = inv["lineItems"]
        assert inv["net"] == sum(li["lineTotal"] for li in lines)
        assert inv["vatAmount"] == sum(li["taxAmount"] for li in lines)
        assert inv["totalAmount"] == inv["net"] + inv["vatAmount"]
        paid = sum((p["amount"] for p in inv["payments"]), Decimal(0))
        assert paid <= inv["totalAmount"]
        assert (paid == inv["totalAmount"]) == (inv["status"] == "Paid")
        for p in inv["payments"]:
            assert _day(p["invoicePaymentDate"]) <= AS_OF


def test_city_drifts_late():
    first_six_months = _avg_late("biz_city", date(2025, 11, 27), date(2026, 5, 26))
    last_90_days = _avg_late("biz_city", AS_OF - timedelta(days=90), AS_OF)
    assert first_six_months < 3
    assert last_90_days > first_six_months + 15


def test_market_stays_reliable():
    assert _avg_late("biz_market", date(2025, 11, 27), AS_OF) < 7
    assert _avg_late("biz_market", AS_OF - timedelta(days=90), AS_OF) < 7


def test_buyer_history_records():
    rows = buyer_history("biz_market")
    assert rows and all(set(r) == {"amount_cents", "days_late"} for r in rows)
    assert all(type(r["amount_cents"]) is int and r["days_late"] >= 0 for r in rows)
    assert buyer_history("biz_market") is not rows  # callers can append safely
    assert buyer_history("nobody") == []


def test_store_is_seeded_on_reset():
    store.reset()
    assert store.buyer_history["biz_market"] == buyer_history("biz_market")
    assert len(store.buyer_history["biz_city"]) > 20
