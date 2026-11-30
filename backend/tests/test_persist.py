"""Saved state: snapshots survive a simulated restart, reset is saved too."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import persist
from app.core.store import store
from app.main import app

client = TestClient(app)
BAKERY, MARKET, MILL, BANK = "biz_bakery", "biz_market", "biz_mill", "bank"


def call(method, path, who=BANK, json=None, key=None):
    headers = {"X-Acting-As": who}
    if key:
        headers["Idempotency-Key"] = key
    return client.request(method, "/api/v1" + path, headers=headers, json=json)


@pytest.fixture(autouse=True)
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "state.sqlite"
    monkeypatch.setenv("PAYOTO_STATE_FILE", str(path))
    store.reset()
    yield path
    store.reset()


def restart():
    """What a process restart looks like: memory wiped, then main.py loads the file."""
    store.reset()
    return persist.load(store)


def hero_start():
    due = (date.today() + timedelta(days=60)).isoformat()
    inv = call("POST", "/invoices", BAKERY,
               {"number": "PAYOTO-1", "buyer_id": MARKET, "amount_cents": 800_000, "due_date": due}).json()
    rcv = call("POST", f"/invoices/{inv['id']}/approve", MARKET).json()["receivable_id"]
    q = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}, key="q1").json()
    assert call("POST", f"/quotes/{q['id']}/confirm", BAKERY).status_code == 200
    assert call("POST", f"/funding/{q['id']}/approve", BANK).status_code == 200
    # Eleni owes the mill for flour, so she may pass it a piece later
    bill = call("POST", "/invoices", MILL, {"number": "BILL-1", "buyer_id": BAKERY, "amount_cents": 300_000,
                                           "due_date": (date.today() + timedelta(days=30)).isoformat()}).json()
    call("POST", f"/invoices/{bill['id']}/approve", BAKERY)
    return rcv, q


def test_state_survives_restart():
    rcv, q = hero_start()
    before = {"positions": call("GET", f"/receivables/{rcv}/positions").json(),
              "next_id": store.next_id, "events": len(store.events)}

    assert restart() is not None
    assert call("GET", f"/receivables/{rcv}/positions").json() == before["positions"]
    assert store.quotes[q["id"]]["status"] == "FUNDED"
    assert store.quotes[q["id"]]["proceeds_cents"] == 495_890
    assert store.next_id == before["next_id"] and len(store.events) == before["events"]

    # the counter continues: the next id is new, not a reuse
    a = call("POST", f"/receivables/{rcv}/assignments", BAKERY, {"to_id": MILL, "amount_cents": 300_000}).json()
    assert a["id"] == f"asg_{before['next_id']:04d}"
    assert a["id"] not in {p["id"] for p in before["positions"]} | {q["id"], rcv}

    # an idempotent retry after restart still returns the first answer
    again = call("POST", f"/receivables/{rcv}/quote", BAKERY, {"amount_cents": 500_000}, key="q1").json()
    assert again["id"] == q["id"]


def test_clock_survives_restart():
    call("POST", "/demo/clock", json={"today": "2027-01-26"})
    restart()
    assert store.clock == date(2027, 1, 26)


def test_reset_is_persisted():
    hero_start()
    assert call("POST", "/demo/reset").status_code == 200
    restart()
    assert store.invoices == {} and store.positions == {} and store.next_id == 1


def test_failed_request_does_not_save():
    hero_start()
    count = call("GET", "/demo/state").json()["snapshot_count"]
    assert call("POST", "/settlements", MARKET, {"receivable_id": "rcv_9999", "amount_cents": 1}).status_code == 404
    assert call("GET", "/demo/state").json()["snapshot_count"] == count


def test_state_snapshot_and_restore(state_file):
    rcv, _ = hero_start()
    snap = call("POST", "/demo/snapshot").json()["snapshot_id"]
    st = call("GET", "/demo/state").json()
    assert st["enabled"] and st["file"] == str(state_file) and st["last_snapshot_id"] == snap

    call("POST", "/demo/reset")
    assert store.receivables == {}
    r = call("POST", f"/demo/restore/{snap}")
    assert r.json() == {"ok": True, "restored": snap}
    assert rcv in store.receivables
    restart()  # the restored state was saved as the newest snapshot
    assert rcv in store.receivables
    assert call("POST", "/demo/restore/99999").status_code == 404


def test_keeps_last_20():
    for i in range(25):
        call("POST", "/demo/clock", json={"today": f"2027-01-{i + 1:02d}"})
    assert call("GET", "/demo/state").json()["snapshot_count"] == persist.KEEP


def test_off_without_env(monkeypatch):
    monkeypatch.delenv("PAYOTO_STATE_FILE")
    assert call("GET", "/demo/state").json()["enabled"] is False
    assert call("POST", "/demo/snapshot").json()["error"]["code"] == "PERSISTENCE_OFF"
    assert persist.save(store) is None and persist.load(store) is None
