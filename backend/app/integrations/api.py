"""Integration routes: run the Jinius sync by hand and see how it is doing.

Optional background polling: set PAYOTO_JINIUS_POLL_SECONDS with JINIUS_MODE=sandbox.
Off by default, and never in mock mode (so never in tests).
"""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import APIRouter, Depends, Header
from fastapi.security import HTTPAuthorizationCredentials

from app.core.api import IdemKey, actor, bearer, err, once, principal
from app.core.store import store
from app.integrations import sync
from app.shared.errors import AppError, forbidden

log = logging.getLogger("payoto.jinius_sync")


async def _poll(seconds: int) -> None:
    while True:
        await asyncio.sleep(seconds)
        try:
            await asyncio.to_thread(sync.sync_once)
        except Exception:  # keep polling; the error is in the log and the next run retries
            log.exception("Jinius sync failed")


@asynccontextmanager
async def lifespan(_app):
    seconds = sync.poll_seconds()
    task = asyncio.create_task(_poll(seconds)) if seconds else None
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


router = APIRouter(prefix="/api/v1/integrations", tags=["Integrations"], lifespan=lifespan)

SYNC_EXAMPLE = {
    "ok": True, "since": "2026-11-27 09:00", "cursor": "2026-11-27 09:14",
    "companies": ["biz_market", "biz_bakery"],
    "counts": {"documents": 3, "approved": 1, "rejected": 1, "voided": 0, "paid_externally": 0,
               "unchanged": 0, "ignored": 1},
    "errors": [],
}


@router.post("/jinius/sync", summary="Pull changes from Jinius now",
             description="Reads what changed in Jinius since the last run, for every company with a "
                         "Jinius client. An approval in the Jinius portal approves the invoice here "
                         "and creates the receivable. Rejected or voided closes a waiting invoice. "
                         "Paid in Jinius while still open here is recorded as `jinius.paid_externally` "
                         "only: no ledger money moves. Unknown Jinius ids are ignored. "
                         "The cursor advances only when every Jinius call worked.",
             responses={**err(401, 409, 502),
                        200: {"content": {"application/json": {"example": SYNC_EXAMPLE}}}})
def run_sync(who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    # A sync reads and changes every company's invoices, so only bank staff start it by hand.
    if store.orgs[who]["kind"] != "bank":
        raise forbidden("Only the bank starts a Jinius sync")
    return once(idempotency_key, {"op": "jinius_sync", "who": who}, sync.sync_once)


@router.get("/status", summary="Jinius mode, companies and the last sync",
            responses={200: {"content": {"application/json": {"example": {
                "jinius_mode": "sandbox", "configured_companies": ["biz_market", "biz_bakery"],
                "poll_seconds": None, "cursor": "2026-11-27 09:14",
                "last_sync_at": "2026-11-27T09:15:02+00:00", "last_result": SYNC_EXAMPLE,
                "last_error": None}}}}})
def integration_status(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                       x_acting_as: str | None = Header(None)):
    """The bank sees every company; a company sees only its own row; without a login only the modes
    and when the last sync ran (the live pills)."""
    who = None
    if creds is not None or x_acting_as:
        try:
            who = principal(creds, x_acting_as).org_id
        except AppError:
            who = None
    return sync.status_for(who)
