"""Read models for the bank (Nexus) screens. Read-only: nothing here changes the store."""
from datetime import date, timedelta

from app.core import service as core
from app.core.history import buyer_history, load_history
from app.core.store import store
from app.shared.errors import not_found

RECENT_DAYS = 90


def _days_to_due(receivable: dict) -> int:
    return (date.fromisoformat(receivable["due_date"]) - store.today()).days


def _open_receivables(buyer_id: str | None = None) -> list[dict]:
    return [r for r in store.receivables.values()
            if r["status"] == "OPEN" and not store.invoices[r["invoice_id"]].get("demo_only")
            and (buyer_id is None or r["buyer_id"] == buyer_id)]


def _name(org_id: str) -> str:
    return store.orgs[org_id]["name"]


def _bank_book(buyer_id: str | None = None) -> dict:
    """What the bank bought and what it is still owed, from the ledger. Cents.

    cash_paid_out_cents: proceeds the bank actually paid to holders (funded quotes).
    face_bought_cents:   face value of the pieces it bought with that cash.
    owed_to_bank_cents:  the bank's own pieces on receivables still open (not other holders' pieces).
    in_default_cents:    face of receivables the bank marked as not paid (DEFAULTED), whoever holds them.
    in_default_bank_cents: the bank's own pieces on those receivables.
    """
    def ours(rcv_id: str) -> bool:
        return buyer_id is None or store.receivables[rcv_id]["buyer_id"] == buyer_id

    funded = [q for q in store.quotes.values() if q["status"] == "FUNDED" and ours(q["receivable_id"])]
    bank_pieces = [p for p in store.positions.values()
                   if p["holder"] == "bank" and p["status"] == "ACTIVE" and ours(p["receivable_id"])]
    defaulted = [r for r in store.receivables.values()
                 if r["status"] == "DEFAULTED" and (buyer_id is None or r["buyer_id"] == buyer_id)]
    return {
        "cash_paid_out_cents": sum(q["proceeds_cents"] for q in funded),
        "face_bought_cents": sum(q["face_cents"] for q in funded),
        "owed_to_bank_cents": sum(p["amount_cents"] for p in bank_pieces
                                  if store.receivables[p["receivable_id"]]["status"] == "OPEN"),
        "in_default_cents": sum(r["face_cents"] for r in defaulted),
        "in_default_bank_cents": sum(p["amount_cents"] for p in bank_pieces
                                     if store.receivables[p["receivable_id"]]["status"] == "DEFAULTED"),
    }


def _overview_buyers() -> list[str]:
    """Every big buyer the bank has a stake in: active members, and suspended or defaulted ones that
    still owe e-cheques the bank holds or was asked to finance. A buyer that stops paying stays visible."""
    ids = list(store.buyer_limits)
    for buyer_id, prog in store.programme.items():
        if buyer_id not in ids and prog.get("status") == "SUSPENDED":
            ids.append(buyer_id)
    for r in store.receivables.values():
        if r.get("bank_backed") and r["buyer_id"] not in ids and r["status"] in ("OPEN", "DEFAULTED"):
            ids.append(r["buyer_id"])
    return ids


def _exposure(buyer_id: str) -> dict:
    """core.buyer_exposure for an active or suspended member; any other buyer the bank still has a stake
    in (an old bank-backed e-cheque) gets the same figures with no limit."""
    try:
        return core.buyer_exposure(buyer_id)
    except Exception:  # not a member and not suspended
        prog = store.programme.get(buyer_id) or {}
        return {"buyer_id": buyer_id, "limit_cents": prog.get("limit_cents") or 0, "funded_cents": 0,
                "reserved_cents": 0, "available_cents": 0, "status": prog.get("status", "NONE")}


def overview() -> dict:
    """Totals for the bank. Old keys kept: funded_cents is the bank's open pieces (same as
    owed_to_bank_cents), outstanding_cents is the face of every open receivable (all holders)."""
    buyers = []
    for buyer_id in _overview_buyers():
        exp = _exposure(buyer_id)
        exp["name"] = _name(buyer_id)
        exp["outstanding_cents"] = sum(r["face_cents"] for r in _open_receivables(buyer_id))
        # Limit used = what the quote rules count against the limit: bank pieces + reserved quotes.
        exp["limit_used_cents"] = exp["funded_cents"] + exp["reserved_cents"]
        active = buyer_id in store.buyer_limits
        exp["limit_used_share"] = round(exp["limit_used_cents"] / exp["limit_cents"], 4) \
            if exp["limit_cents"] and active else None
        if not active:  # the row keeps the limit it had, with nothing left to use
            exp["limit_note"] = "Former limit: nothing can be financed while the buyer is out of the programme"
        exp.update(_bank_book(buyer_id))
        buyers.append(exp)
    return {
        "today": store.today().isoformat(),
        "funded_cents": sum(b["funded_cents"] for b in buyers),
        "reserved_cents": sum(b["reserved_cents"] for b in buyers),
        "outstanding_cents": sum(b["outstanding_cents"] for b in buyers),
        "open_receivables": len(_open_receivables()),
        "events": len(store.events),
        **_bank_book(),  # over every buyer, suspended ones included
        # The top-level limit is the sum over ACTIVE programme members only (so are its used and available
        # figures). A suspended buyer's row keeps its former limit_cents, with available_cents 0 and its status.
        "limit_cents": sum(b["limit_cents"] for b in buyers if b["buyer_id"] in store.buyer_limits),
        "limit_used_cents": sum(b["limit_used_cents"] for b in buyers if b["buyer_id"] in store.buyer_limits),
        "available_cents": sum(b["available_cents"] for b in buyers if b["buyer_id"] in store.buyer_limits),
        "limit_scope": "active programme members only",
        "buyers": buyers,
    }


def funding_queue() -> list[dict]:
    rows = []
    for q in store.quotes.values():
        if q["status"] not in ("RESERVED", "REVIEW_REQUESTED"):
            continue
        r = store.receivables[q["receivable_id"]]
        rows.append({
            "quote_id": q["id"], "receivable_id": r["id"], "invoice_id": r["invoice_id"],
            "holder_id": q["holder_id"], "holder_name": _name(q["holder_id"]),
            "buyer_id": r["buyer_id"], "buyer_name": _name(r["buyer_id"]),
            "face_cents": q["face_cents"], "rate_bps": q["rate_bps"],
            "discount_cents": q["discount_cents"], "proceeds_cents": q["proceeds_cents"],
            "verdict": q["verdict"], "reason_codes": q["reason_codes"], "reasons": q["reasons"],
            "decision_data": q.get("decision_data") or {},
            "due_date": r["due_date"], "days_to_due": _days_to_due(r),
            "needs_review": q["status"] == "REVIEW_REQUESTED",
            "review_reasons": list(q["reasons"]) if q["status"] == "REVIEW_REQUESTED" else [],
        })
    return rows


def claims(buyer_id: str | None = None) -> list[dict]:
    rows = []
    for p in store.positions.values():
        if p["status"] != "ACTIVE":
            continue
        r = store.receivables[p["receivable_id"]]
        if store.invoices[r["invoice_id"]].get("demo_only"):
            continue
        if buyer_id and r["buyer_id"] != buyer_id:
            continue
        rows.append({
            "position_id": p["id"], "receivable_id": r["id"], "invoice_id": r["invoice_id"],
            "holder_id": p["holder"], "holder_name": _name(p["holder"]),
            "amount_cents": p["amount_cents"], "reserved_cents": p["reserved_cents"],
            "level": p["level"], "buyer_id": r["buyer_id"], "due_date": r["due_date"],
            "days_to_due": _days_to_due(r),
        })
    return rows


def receivable(receivable_id: str) -> dict:
    r = store.receivables.get(receivable_id)
    if r is None:
        raise not_found("Receivable")

    def mine(table: dict) -> list[dict]:
        return [x for x in table.values() if x["receivable_id"] == receivable_id]

    settlements = mine(store.settlements)
    return {**r, "days_to_due": _days_to_due(r), "invoice": store.invoices[r["invoice_id"]],
            "positions": mine(store.positions), "quotes": mine(store.quotes),
            "assignments": mine(store.assignments),
            "settlement": settlements[0] if settlements else None}


def _seed_dates(buyer_id: str) -> list[date]:
    """Payment dates of the fixture records, in the same order as app.core.history.buyer_history."""
    dates = []
    for inv in load_history()["invoices"]:
        if inv["recipientOrgId"] != buyer_id:
            continue
        dates += [date.fromisoformat(p["invoicePaymentDate"][:10])
                  for p in inv["payments"] if p["status"] == "Completed"]
    return sorted(dates)


def payment_summary(buyer_id: str) -> dict:
    """Count and average days late over store.buyer_history, and over the last 90 days.

    Store records carry no date. The first records are the fixture seed, whose dates come from the
    fixture file. Records after them were added by settlements in this run and count as paid today.
    The 90 day window ends at the latest payment, so the seed stays readable after its as_of date.
    """
    records = store.buyer_history.get(buyer_id)
    if records is None:  # a fixture company outside the programme seed: read its fixture payments
        records = buyer_history(buyer_id)
    seed = _seed_dates(buyer_id)[:len(records)]
    dates = seed + [store.today()] * (len(records) - len(seed))

    def avg(rows: list[dict]) -> float | None:
        return round(sum(x["days_late"] for x in rows) / len(rows), 1) if rows else None

    recent = []
    if dates:
        start = max(dates) - timedelta(days=RECENT_DAYS)
        recent = [x for x, d in zip(records, dates) if d > start]
    return {"payments": len(records), "avg_days_late": avg(records), "avg_window": "all recorded payments",
            "recent_payments": len(recent), "recent_avg_days_late": avg(recent),
            "recent_window_days": RECENT_DAYS, "recent_window": f"last {RECENT_DAYS} days",
            "scope": "payments to all suppliers"}


def counterparties() -> list[dict]:
    rows = []
    for org_id, org in store.orgs.items():
        as_supplier = sum(1 for r in _open_receivables()
                          if store.invoices[r["invoice_id"]]["seller_id"] == org_id)
        row = {"org_id": org_id, "name": org["name"], "role": org["kind"],
               "open_receivables_as_supplier": as_supplier,
               "open_receivables_as_buyer": len(_open_receivables(org_id))}
        if org_id in store.buyer_limits:
            row["limit_cents"] = store.buyer_limits[org_id]
        if org["kind"] == "buyer":
            row["payment_history"] = payment_summary(org_id)
            row["programme_status"] = store.programme.get(org_id, {}).get("status", "NONE")
        rows.append(row)
    return rows
