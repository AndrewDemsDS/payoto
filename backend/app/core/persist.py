"""SQLite snapshots of the in-memory store, so a restart does not wipe the demo.

The store stays the working copy. After each successful mutating request the whole store
is written as one JSON row. On start the latest row is loaded. Off unless the env var
PAYOTO_STATE_FILE names the .sqlite file.
"""
import json
import os
import sqlite3
from datetime import date, datetime, timezone

from app.core.store import serialized

KEEP = 20  # snapshots kept, oldest pruned
TABLES = ["orgs", "invoices", "receivables", "positions", "assignments", "quotes", "settlements",
          "buyer_history", "buyer_limits", "programme", "events", "invoice_templates", "credit_requests"]


def state_file() -> str | None:
    return os.environ.get("PAYOTO_STATE_FILE") or None


def enabled() -> bool:
    return state_file() is not None


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(state_file())
    db.execute("CREATE TABLE IF NOT EXISTS snapshots "
               "(id INTEGER PRIMARY KEY, saved_at TEXT, data TEXT)")
    return db


def _dump(store) -> str:
    data = {t: getattr(store, t) for t in TABLES}
    data["idempotency"] = {k: list(v) for k, v in store.idempotency.items()}
    data["clock"] = store.clock.isoformat() if store.clock else None
    data["next_id"] = store.next_id
    data["parts"] = {name: dump() for name, (dump, _) in store.snapshot_parts.items()}
    return json.dumps(data, default=str)


def _apply(store, raw: str) -> None:
    data = json.loads(raw)
    store.reset()
    for t in TABLES:
        if t in data:
            setattr(store, t, data[t])
    store.idempotency = {k: tuple(v) for k, v in data.get("idempotency", {}).items()}
    store.clock = date.fromisoformat(data["clock"]) if data.get("clock") else None
    store.next_id = int(data.get("next_id", 1))
    for name, (_, restore) in store.snapshot_parts.items():  # e.g. receipt: deliveries and tags
        if name in data.get("parts", {}):
            restore(data["parts"][name])


@serialized
def save(store) -> int | None:
    """Write a snapshot and prune to the last KEEP. Returns the snapshot id, None when off."""
    if not enabled():
        return None
    with _connect() as db:
        cur = db.execute("INSERT INTO snapshots (saved_at, data) VALUES (?, ?)",
                         (datetime.now(timezone.utc).isoformat(), _dump(store)))
        db.execute("DELETE FROM snapshots WHERE id NOT IN "
                   "(SELECT id FROM snapshots ORDER BY id DESC LIMIT ?)", (KEEP,))
        snap_id = cur.lastrowid
    db.close()
    return snap_id


@serialized
def load(store, snapshot_id: int | None = None) -> int | None:
    """Restore the latest snapshot (or one by id). Returns its id, None when off or not found."""
    if not enabled() or not os.path.exists(state_file()):
        return None
    with _connect() as db:
        if snapshot_id is None:
            row = db.execute("SELECT id, data FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = db.execute("SELECT id, data FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    db.close()
    if row is None:
        return None
    _apply(store, row[1])
    return row[0]


def info() -> dict:
    out = {"enabled": enabled(), "file": state_file(), "snapshot_count": 0,
           "last_snapshot_id": None, "last_saved_at": None}
    if not enabled() or not os.path.exists(state_file()):
        return out
    with _connect() as db:
        out["snapshot_count"] = db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
        last = db.execute("SELECT id, saved_at FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
    db.close()
    if last:
        out["last_snapshot_id"], out["last_saved_at"] = last
    return out
