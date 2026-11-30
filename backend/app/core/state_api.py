"""Durable demo state: see what is saved, save now, roll back to a snapshot.

Saving after each mutating request is done by the middleware in main.py (save_after_mutation).
"""
from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app.adapters import boc
from app.core import persist
from app.core.api import IdemKey, once, require_demo_operator
from app.core.store import store
from app.shared.errors import AppError, not_found

router = APIRouter(prefix="/api/v1")

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
SNAPSHOT_PATH = "/api/v1/demo/snapshot"  # saves by itself, the middleware skips it

ERRORS = {409: {"description": "PERSISTENCE_OFF: PAYOTO_STATE_FILE is not set, or the "
                               "Idempotency-Key was reused with a different body"},
          404: {"description": "No snapshot with this id (only the last 20 are kept)"}}


def _require_on() -> None:
    if not persist.enabled():
        raise AppError(409, "PERSISTENCE_OFF", "Set PAYOTO_STATE_FILE to turn on saved state")


async def save_after_mutation(request: Request, call_next):
    """Middleware: after a successful POST/PUT/PATCH/DELETE, snapshot the store."""
    response = await call_next(request)
    if (request.method in MUTATING and response.status_code < 400
            and request.url.path != SNAPSHOT_PATH and not request.url.path.startswith("/api/v1/advisor")
            and persist.enabled()):
        await run_in_threadpool(persist.save, store)
    return response


@router.get("/demo/state", tags=["Demo"], summary="Is state saved, where, and when",
            responses={200: {"content": {"application/json": {"example": {
                "enabled": True, "file": "payoto-state.sqlite", "snapshot_count": 12,
                "last_snapshot_id": 41, "last_saved_at": "2026-11-28T09:15:02+00:00"}}}}})
def state(_: None = Depends(require_demo_operator)):
    """Saved state is on when PAYOTO_STATE_FILE is set. The last 20 snapshots are kept."""
    return persist.info()


@router.post("/demo/snapshot", tags=["Demo"], summary="Save a snapshot now", responses=ERRORS)
def snapshot(idempotency_key: str | None = IdemKey, _: None = Depends(require_demo_operator)):
    _require_on()
    return once(idempotency_key, {"op": "snapshot"},
                lambda: {"snapshot_id": persist.save(store)})


@router.post("/demo/restore/{snapshot_id}", tags=["Demo"], summary="Go back to a snapshot",
             description="Replaces all demo data with that snapshot. The restored state is then "
                         "saved as the newest snapshot, so a restart keeps it.",
             responses=ERRORS)
def restore(snapshot_id: int, idempotency_key: str | None = IdemKey, _: None = Depends(require_demo_operator)):
    _require_on()
    if boc.mode() != "mock":
        raise AppError(409, "RESTORE_DISABLED", "Bank-connected state cannot be rolled back")

    def run():
        if persist.load(store, snapshot_id) is None:
            raise not_found("Snapshot")
        return {"ok": True, "restored": snapshot_id}
    return once(idempotency_key, {"op": "restore", "id": snapshot_id}, run)
