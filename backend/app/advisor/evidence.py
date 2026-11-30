"""Payment record between one seller and one customer, from the SYNTHETIC history fixture.

Source: backend/fixtures/history.json (see fixtures/README.md). Every number the advisor shows comes
from here, so the chatbot can always point at the invoices behind its advice.
"""
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from app.core.history import load_history

MATERIAL_LATE_DAYS = 7  # "late" for the score: paid more than a week after the due date
RECENT_DAYS = 90


def as_of() -> date:
    return date.fromisoformat(load_history()["as_of"])


def companies() -> dict[str, str]:
    """org id -> name for every company in the fixture."""
    return {c["orgId"]: c["name"] for c in load_history()["companies"]}


def name(org_id: str) -> str:
    return companies().get(org_id, org_id)


def _day(stamp: str) -> date:
    return date.fromisoformat(stamp[:10])


def _cents(amount) -> int:
    return int(Decimal(str(amount)) * 100)


def invoice_rows(seller: str | None = None, buyer: str | None = None) -> list[dict]:
    """One row per invoice, oldest issue date first, with its payment outcome worked out."""
    cutoff = as_of()
    rows = []
    for inv in load_history()["invoices"]:
        if seller and inv["issuerOrgId"] != seller:
            continue
        if buyer and inv["recipientOrgId"] != buyer:
            continue
        total = _cents(inv["totalAmount"])
        pays = sorted((p for p in inv["payments"] if p["status"] == "Completed"),
                      key=lambda p: p["invoicePaymentDate"])
        paid_cents = sum(_cents(p["amount"]) for p in pays)
        issue, due = _day(inv["issueDate"]), _day(inv["dueDate"])
        fully_paid = paid_cents >= total and pays
        paid_on = _day(pays[-1]["invoicePaymentDate"]) if fully_paid else None
        rows.append({
            "number": inv["documentNumber"], "seller_id": inv["issuerOrgId"], "buyer_id": inv["recipientOrgId"],
            "issue_date": issue.isoformat(), "due_date": due.isoformat(), "terms_days": (due - issue).days,
            "amount_cents": total, "paid_cents": paid_cents, "status": inv["status"],
            "paid_date": paid_on.isoformat() if paid_on else None,
            "days_late": (paid_on - due).days if paid_on else None,  # negative = paid early
            "overdue_days": (cutoff - due).days if not fully_paid and due < cutoff else 0,
            "part_payments": len(pays) > 1,
        })
    rows.sort(key=lambda r: (r["issue_date"], r["number"]))
    return rows


def relationships(seller: str) -> list[dict]:
    """Customers this seller has invoiced, biggest first, with a one-line summary each."""
    by_buyer: dict[str, list[dict]] = {}
    for r in invoice_rows(seller=seller):
        by_buyer.setdefault(r["buyer_id"], []).append(r)
    out = []
    for buyer, rows in by_buyer.items():
        s = summarize(rows)
        out.append({"buyer_id": buyer, "buyer_name": name(buyer), **{k: s[k] for k in (
            "invoices", "billed_cents", "on_time_share", "avg_days_late", "recent_avg_days_late",
            "open_cents", "overdue_cents")}})
    return sorted(out, key=lambda r: -r["billed_cents"])


def all_pairs() -> list[dict]:
    """Every seller -> customer pair in the fixture (for the bank's view)."""
    pairs = sorted({(r["seller_id"], r["buyer_id"]) for r in invoice_rows()})
    return [{"seller_id": s, "seller_name": name(s), "buyer_id": b, "buyer_name": name(b)} for s, b in pairs]


def _avg(xs):
    return round(sum(xs) / len(xs), 1) if xs else None


def summarize(rows: list[dict]) -> dict:
    """Plain statistics over a list of invoice rows. Lateness is floored at 0 (early counts as on time)."""
    cutoff = as_of()
    paid = [r for r in rows if r["paid_date"]]
    late = [max(0, r["days_late"]) for r in paid]
    recent = [max(0, r["days_late"]) for r in paid
              if _day(r["paid_date"]) > cutoff - timedelta(days=RECENT_DAYS)]
    earlier = [max(0, r["days_late"]) for r in paid
               if _day(r["paid_date"]) <= cutoff - timedelta(days=RECENT_DAYS)]
    open_rows = [r for r in rows if not r["paid_date"]]
    overdue = [r for r in open_rows if r["overdue_days"] > 0]
    first = rows[0]["issue_date"] if rows else None
    return {
        "invoices": len(rows),
        "paid_invoices": len(paid),
        "billed_cents": sum(r["amount_cents"] for r in rows),
        "on_time_share": round(sum(d == 0 for d in late) / len(late), 3) if late else None,
        "late_over_7_share": round(sum(d > MATERIAL_LATE_DAYS for d in late) / len(late), 3) if late else None,
        "avg_days_late": _avg(late),
        "median_days_late": median(late) if late else None,
        "max_days_late": max(late) if late else None,
        "recent_avg_days_late": _avg(recent),
        "earlier_avg_days_late": _avg(earlier),
        "recent_paid_invoices": len(recent),
        "open_invoices": len(open_rows),
        "open_cents": sum(r["amount_cents"] - r["paid_cents"] for r in open_rows),
        "overdue_invoices": len(overdue),
        "overdue_cents": sum(r["amount_cents"] - r["paid_cents"] for r in overdue),
        "max_overdue_days": max((r["overdue_days"] for r in overdue), default=0),
        "part_paid_invoices": sum(r["part_payments"] for r in rows),
        "typical_terms_days": int(median([r["terms_days"] for r in rows])) if rows else None,
        "first_invoice": first,
        "months_trading": round((cutoff - _day(first)).days / 30.4, 1) if first else 0,
    }


def monthly(rows: list[dict], months: int = 12) -> list[dict]:
    """Average days late per payment month, for the last `months` months (a small trend chart)."""
    buckets: dict[str, list[int]] = {}
    for r in rows:
        if r["paid_date"]:
            buckets.setdefault(r["paid_date"][:7], []).append(max(0, r["days_late"]))
    keys = sorted(buckets)[-months:]
    return [{"month": k, "paid": len(buckets[k]), "avg_days_late": _avg(buckets[k]),
             "late_share": round(sum(d > 0 for d in buckets[k]) / len(buckets[k]), 2)} for k in keys]


def prior_delays(rows: list[dict], assessed: date) -> list[int]:
    """Days late of invoices both due and paid before `assessed`: what was known at that time."""
    return [r["days_late"] for r in rows
            if r["paid_date"] and _day(r["paid_date"]) < assessed and _day(r["due_date"]) < assessed]
