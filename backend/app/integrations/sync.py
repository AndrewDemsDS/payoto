"""Jinius sync: reflect what changed in the Jinius portal back into the ledger.

Jinius has no webhooks, so we poll `changed_since` per company and side. For every document
that matches a local invoice (by external_ref):

- Approved, local ISSUED: approve here as the buyer (creates the receivable).
- Rejected or Voided, local ISSUED: close the local invoice.
- Paid, local receivable OPEN: record it as an external payment. No ledger money moves.

Anything else, and ids we do not know, are ignored. State changes go through app.core.external.
"""
import os
from datetime import datetime, timedelta, timezone

from app.adapters import jinius
from app.core import external
from app.core.store import serialized, store
from app.shared.errors import AppError

SIDES = ("receivable", "payable")
MAX_PAGES = 20
# Jinius compares at minute precision, so each run looks one minute back. Applying twice is a no-op.
OVERLAP = timedelta(minutes=1)
FIRST_LOOKBACK = timedelta(days=1)
FORMAT = "%Y-%m-%d %H:%M"

state: dict = {}


def reset() -> None:
    state.clear()
    state.update({"cursor": None, "last_sync_at": None, "last_result": None, "last_error": None})


reset()


def configured_companies() -> list[str]:
    return [org for org in jinius.COMPANIES if jinius.configured(org)]


def _documents(org_id: str, side: str, since: str) -> list[dict]:
    docs, page = [], 1
    while page <= MAX_PAGES:
        data = jinius.changed_since(org_id, side, since, page=page)
        docs.extend(data.get("documents") or [])
        total = (data.get("pageResponse") or {}).get("totalPages") or 1
        if page >= total:
            break
        page += 1
    return docs


def _apply(doc: dict, counts: dict) -> None:
    inv = external.find_by_external_ref(str(doc.get("id", "")))
    if inv is None:
        counts["ignored"] += 1
        return
    status = doc.get("status")
    changed, key = None, "unchanged"
    if status in ("Approved", "InReview"):
        # InReview = approved and a payment is pending, so it was approved first.
        changed = external.approve_from_jinius(inv["id"])
        key = "approved"
    elif status in external.CLOSED:
        changed = external.close_from_jinius(inv["id"], status)
        key = status.lower()
    elif status == "Paid":
        # Approved and paid between two runs: approve first so the receivable exists.
        if external.approve_from_jinius(inv["id"]):
            counts["approved"] += 1
        changed = external.paid_in_jinius(inv["id"])
        key = "paid_externally"
    if changed:
        counts[key] += 1
    else:
        counts["unchanged"] += 1


@serialized
def sync_once(now: datetime | None = None) -> dict:
    """One pass over every configured company. Runs one at a time (manual route and poller share a lock)."""
    return _sync_once(now)


def _sync_once(now: datetime | None = None) -> dict:
    """Advances the cursor only when every call worked."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    since = state["cursor"] or (now - FIRST_LOOKBACK).strftime(FORMAT)
    companies = configured_companies()
    counts = {"documents": 0, "approved": 0, "rejected": 0, "voided": 0, "paid_externally": 0,
              "unchanged": 0, "ignored": 0}
    errors, seen = [], set()
    for org in companies:
        for side in SIDES:
            try:
                docs = _documents(org, side, since)
            except AppError as e:
                errors.append(f"{org} {side}: {e.message}")
                continue
            for doc in docs:
                # The same invoice shows up as the supplier's receivable and the buyer's payable.
                if doc.get("id") in seen:
                    continue
                seen.add(doc.get("id"))
                counts["documents"] += 1
                try:
                    _apply(doc, counts)
                except AppError as e:
                    errors.append(f"{doc.get('id')}: {e.message}")
    if not errors:
        state["cursor"] = (now - OVERLAP).strftime(FORMAT)
    result = {"ok": not errors, "since": since, "cursor": state["cursor"], "companies": companies,
              "counts": counts, "errors": errors}
    state["last_sync_at"] = now.isoformat()
    state["last_result"] = result
    if errors:
        state["last_error"] = {"at": now.isoformat(), "errors": errors}
    store.emit("jinius.synced", ok=result["ok"], since=since, **counts)
    return result


def status() -> dict:
    from app.adapters import boc
    return {"jinius_mode": jinius.mode(), "boc_mode": boc.mode(),
            "boc_subscription": bool(os.environ.get("BOC_SUBSCRIPTION_ID")),
            "configured_companies": configured_companies(),
            "poll_seconds": poll_seconds(), "cursor": state["cursor"],
            "last_sync_at": state["last_sync_at"], "last_result": state["last_result"],
            "last_error": state["last_error"]}


def status_for(org_id: str | None) -> dict:
    """status() trimmed to the caller: the bank sees it all, a company only its own row, nobody only
    the modes and when the last sync ran."""
    full = status()
    kind = store.orgs.get(org_id or "", {}).get("kind")
    if kind == "bank":
        return full
    last = full["last_result"] or {}
    out = {"jinius_mode": full["jinius_mode"], "boc_mode": full["boc_mode"], "poll_seconds": full["poll_seconds"],
           "last_sync_at": full["last_sync_at"], "last_ok": last.get("ok") if last else None}
    if org_id in store.orgs:
        out["configured_companies"] = [c for c in full["configured_companies"] if c == org_id]
        out["last_errors"] = [e for e in last.get("errors") or [] if e.startswith(f"{org_id} ")]
    return out


def poll_seconds() -> int | None:
    """Background polling interval, or None when off. Only in sandbox mode, never in mock."""
    raw = os.environ.get("PAYOTO_JINIUS_POLL_SECONDS", "").strip()
    if not raw or jinius.mode() != "sandbox":
        return None
    try:
        seconds = int(raw)
    except ValueError:
        return None
    return max(seconds, 10) if seconds > 0 else None
