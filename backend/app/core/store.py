"""In-memory state. A restart loses it and `reset()` reseeds it.

Swap for Postgres later behind the same attribute names.
"""
from datetime import date, datetime, timezone
from functools import wraps
from threading import RLock

from app.core.history import buyer_history

state_lock = RLock()


def serialized(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with state_lock:
            return function(*args, **kwargs)
    return guarded

ORGS = {
    "biz_bakery": {"name": "Eleni's Bakery", "kind": "sme"},
    "biz_mill": {"name": "Stonegrind Flour", "kind": "sme"},
    "biz_farmer": {"name": "Hillside Farm", "kind": "sme"},
    "biz_market": {"name": "Magics Fresh Market", "kind": "buyer"},
    "biz_city": {"name": "Magics City Services", "kind": "buyer"},
    "biz_hotel": {"name": "Seaview Bay Hotel", "kind": "buyer"},  # invented, pays badly: the model's hard case
    "bank": {"name": "Bank", "kind": "bank"},
}
BUYERS = ("biz_market", "biz_city", "biz_hotel")  # big companies that can join the programme
# Who is in the programme at the start of the demo. Market is already a member (the hero story);
# City Services is not, so the bank's approval can be shown live. Limits and rates are ILLUSTRATIVE.
PROGRAMME_SEED = {
    "biz_market": {"status": "ACTIVE", "limit_cents": 50_000_000, "rate_bps": 500,
                   "agreement_accepted_at": "2026-11-01T09:00:00+00:00", "note": "Member before the demo"},
    "biz_city": {"status": "NONE"},
    # A member whose payments have slipped since it joined, so its e-cheques reach the decision model.
    "biz_hotel": {"status": "ACTIVE", "limit_cents": 10_000_000, "rate_bps": 850,
                  "agreement_accepted_at": "2026-03-02T09:00:00+00:00", "note": "Member since March"},
}
BUYER_LIMITS = {b: p["limit_cents"] for b, p in PROGRAMME_SEED.items() if p["status"] == "ACTIVE"}
MAX_LEVELS = 2  # a piece can be passed on at most two levels


class Store:
    def __init__(self):
        self.on_reset: list = []  # other modules register functions to clear their own state
        # Other modules' state for persist.py snapshots: name -> (dump() -> dict, restore(dict))
        self.snapshot_parts: dict = {}
        self.reset()

    @serialized
    def reset(self):
        for hook in getattr(self, "on_reset", []):
            hook()
        self.orgs = dict(ORGS)
        self.programme = {b: dict(p) for b, p in PROGRAMME_SEED.items()}
        self.buyer_limits = dict(BUYER_LIMITS)  # only ACTIVE programme members; kept in step by app.programme
        self.invoices, self.receivables, self.positions = {}, {}, {}
        self.assignments, self.quotes, self.settlements = {}, {}, {}
        self.credit_requests = {}  # buyer asks the bank for more time or a loan (core/buyer_credit.py)
        self.invoice_templates = {}  # saved invoice formats: id -> {owner_id, name, buyer_id, terms_days, lines}
        self.buyer_history = {b: buyer_history(b) for b in BUYERS}  # SYNTHETIC seed
        self.events, self.idempotency = [], {}
        self.clock: date | None = None  # demo clock override
        self.auto_clear: bool | None = None  # the bank's debt-circle switch; None = PAYOTO_AUTO_CLEARING
        self.auto_clear_paused = False  # demo set-up approves several bills before the circle is shown
        self.next_id = 1  # plain int so persist.py can save and continue it

    def new_id(self, prefix: str) -> str:
        n, self.next_id = self.next_id, self.next_id + 1
        return f"{prefix}_{n:04d}"

    def today(self) -> date:
        return self.clock or date.today()

    def emit(self, event_type: str, **payload) -> None:
        self.events.append({"seq": len(self.events) + 1, "type": event_type,
                            "at": datetime.now(timezone.utc).isoformat(), "payload": payload})


store = Store()
