"""SYNTHETIC payment history from backend/fixtures/history.json (see fixtures/README.md).

Invoices use the Jinius ERP field names. Amounts are euros; this module turns them into cents.
"""
import json
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

HISTORY_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "history.json"


@lru_cache(maxsize=1)
def load_history() -> dict:
    """The whole file, read once. Numbers are parsed as Decimal, never float."""
    with HISTORY_FILE.open(encoding="utf-8") as f:
        return json.load(f, parse_float=Decimal)


def _day(stamp: str) -> date:
    return date.fromisoformat(stamp[:10])


def buyer_history(org_id: str) -> list[dict]:
    """One record per completed payment where org_id is the buyer, oldest payment first.

    days_late is payment date minus due date, floored at 0. A new list on every call.
    """
    rows = []
    for inv in load_history()["invoices"]:
        if inv["recipientOrgId"] != org_id:
            continue
        due = _day(inv["dueDate"])
        for p in inv["payments"]:
            if p["status"] != "Completed":
                continue
            paid = _day(p["invoicePaymentDate"])
            rows.append((paid, {"amount_cents": int(Decimal(p["amount"]) * 100),
                                "days_late": max(0, (paid - due).days)}))
    rows.sort(key=lambda r: r[0])
    return [r for _, r in rows]
