"""Payment opens 5 days before the due date: move the demo clock there before a test pays."""
from datetime import date, timedelta

from app.core.store import store


def open_pay(receivable_id: str) -> None:
    due = date.fromisoformat(store.receivables[receivable_id]["due_date"])
    if store.today() < due - timedelta(days=5):
        store.clock = due - timedelta(days=5)


import importlib.util
from pathlib import Path

import pytest

_MODEL = Path(__file__).resolve().parents[2] / "payoto_ml" / "models" / "public" / "material_30d.joblib"
needs_model = pytest.mark.skipif(
    not _MODEL.is_file() or importlib.util.find_spec("lightgbm") is None,
    reason="AI late-payment model not included in this copy (train it with payoto_ml, see README) or lightgbm missing")
