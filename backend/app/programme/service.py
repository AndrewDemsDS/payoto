"""Programme membership for big buyers.

    NONE ──apply──▶ APPLIED ──bank offers limit + rate──▶ OFFERED ──buyer accepts agreement──▶ ACTIVE
                       └──────────bank declines──────────▶ DECLINED ──apply again──▶ APPLIED

Only ACTIVE members are in store.buyer_limits, so only their approved invoices become promises the
bank can finance. The suggested limit and rate come from a rule on the buyer's payment history
(suggest); a decline gives a reason from the same data (decline_reason).
"""
from datetime import datetime, timezone

from app.bank.service import payment_summary
from app.core.store import store
from app.shared.errors import AppError, forbidden, invalid, not_found

AGREEMENT_VERSION = "PAYOTO-PROGRAMME-v1 (demo)"
MAX_LIMIT_CENTS = 2**53 - 1  # The largest whole-cent value a JavaScript client can send exactly.
MAX_RATE_BPS = 4_999
AGREEMENT = [
    "Every invoice we approve in Jinius is our promise to pay its full amount on its due date.",
    "We pay that amount once. The bank splits it between whoever holds a piece of it on that day.",
    "Our suppliers may sell pieces to the bank or use them to pay their own suppliers. We agree "
    "that the bank or those suppliers may collect from us. Our payment terms do not change.",
    "We only approve invoices for goods or services we really received. Disputes are raised before "
    "approval, or with a credit note.",
    "The bank sets a limit for our approved invoices that it will finance, and may change it.",
    "Demo text for the hackathon. Not a legal document.",
]


def grade(rate_bps: int | None) -> str | None:
    """A simple trust grade for a big buyer, from the rate the bank agreed with it (display only)."""
    if not rate_bps:
        return None
    return "A" if rate_bps <= 500 else "B" if rate_bps <= 650 else "C"


def trust(org_id: str, for_bank: bool = False) -> dict:
    """What a screen may show about a big buyer. Everyone: is it bank-approved (a trusted programme
    member). The grade and the agreed rate are the bank's internal rating: bank staff only."""
    p = store.programme.get(org_id) or {}
    active = p.get("status") == "ACTIVE"
    out = {"programme_status": p.get("status", "NONE"), "trusted": active, "bank_approved": active}
    if for_bank:
        out.update(grade=grade(p.get("rate_bps")) if active else None,
                   rate_bps=p.get("rate_bps") if active else None)
    return out


def customers_of(org_id: str) -> set[str]:
    """Big buyers this company sells to: invoices it sent them (live or in its Jinius history), or a
    piece it holds of an e-cheque they owe."""
    out = {i["buyer_id"] for i in store.invoices.values() if i["seller_id"] == org_id}
    out |= {store.receivables[p["receivable_id"]]["buyer_id"] for p in store.positions.values()
            if p["holder"] == org_id and p["receivable_id"] in store.receivables}
    try:
        from app.advisor import evidence
        out |= {c["buyer_id"] for c in evidence.relationships(org_id)}
    except Exception:  # no history fixture: the live invoices are enough
        pass
    return {b for b in out if store.orgs.get(b, {}).get("kind") == "buyer" and b != org_id}


def seen_by(org_id: str, viewer: str | None) -> dict:
    """What `viewer` may see of big buyer `org_id`'s standing with the bank.

    Programme status, suspensions and their reasons are the bank's to know. The bank sees the status,
    the grade and the rate. The buyer itself sees its own status (and its own rate where a screen shows
    it). Any other company sees, for its OWN customers only, whether the bank approved that buyer
    (bank_approved, true only while ACTIVE; `trusted` is the same value under its older name), and
    nothing at all about any other buyer."""
    if not viewer or store.orgs.get(org_id, {}).get("kind") != "buyer":
        return {}
    if store.orgs.get(viewer, {}).get("kind") == "bank":
        return trust(org_id, for_bank=True)
    if viewer == org_id:
        return trust(org_id)
    if org_id in customers_of(viewer):
        active = (store.programme.get(org_id) or {}).get("status") == "ACTIVE"
        return {"bank_approved": active, "trusted": active}
    return {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _buyer(org_id: str) -> dict:
    if org_id not in store.orgs or store.orgs[org_id]["kind"] != "buyer":
        raise not_found("Buyer")
    return store.programme.setdefault(org_id, {"status": "NONE"})


MIN_PAYMENTS = 10  # fewer recorded payments than this is too little history to judge


def decline_reason(org_id: str) -> str:
    """A plain reason for declining this buyer, from its own payment record (never a fixed text)."""
    h = payment_summary(org_id)
    recent = h["recent_avg_days_late"]
    if not h["payments"]:
        return "No payment history yet"
    if h["payments"] < MIN_PAYMENTS:
        return f"Only {h['payments']} recorded payments: not enough history to judge"
    if recent is not None and recent > 15:
        return (f"Pays late: about {recent} days late on average over its last {h['recent_payments']} payments "
                f"({h['recent_window']})")
    if (h["avg_days_late"] or 0) > 15:
        return f"Pays late: about {h['avg_days_late']} days late on average over {h['payments']} payments"
    return (f"Declined after the bank's review ({h['payments']} payments, about "
            f"{recent if recent is not None else h['avg_days_late']} days late on average)")


LEGACY_DEFAULT_REASONS = {"not enough payment history"}  # a fixed text older screens sent for every buyer


def suggest(org_id: str) -> dict:
    """Suggested terms from the buyer's payment record: more days late means a lower limit and a higher rate."""
    h = payment_summary(org_id)
    recent = h["recent_avg_days_late"] if h["recent_avg_days_late"] is not None else h["avg_days_late"]
    if recent is None:
        limit, rate, why = 10_000_000, 700, "No payment history yet: small starting limit"
    elif recent <= 5:
        limit, rate, why = 50_000_000, 500, f"Pays on time (about {recent} days late recently)"
    elif recent <= 15:
        limit, rate, why = 30_000_000, 650, f"Pays a little late (about {recent} days late recently)"
    else:
        limit, rate, why = 15_000_000, 850, f"Has been paying late (about {recent} days late recently)"
    return {"limit_cents": limit, "rate_bps": rate, "reason": why, "source": "payment history rule",
            "decline_reason": decline_reason(org_id), "history": h}


def view(org_id: str, for_bank: bool = True) -> dict:
    """The bank's full view. A buyer looking at itself sees its own status and agreed terms, but not
    the bank's grade, suggestions or the history behind them."""
    p = _buyer(org_id)
    if not for_bank:
        mine = {k: v for k, v in p.items() if k not in ("decided_by", "note")}
        return {"buyer_id": org_id, "name": store.orgs[org_id]["name"], **mine,
                "bank_approved": p.get("status") == "ACTIVE"}
    return {"buyer_id": org_id, "name": store.orgs[org_id]["name"], **p,
            "grade": trust(org_id, for_bank=True)["grade"], "bank_approved": p.get("status") == "ACTIVE",
            "suggestion": suggest(org_id)}


def all_buyers() -> list[dict]:
    return [view(o) for o, org in store.orgs.items() if org["kind"] == "buyer"]


def agreement() -> dict:
    return {"version": AGREEMENT_VERSION, "clauses": AGREEMENT}


def apply(actor: str) -> dict:
    p = _buyer(actor)
    if p["status"] not in ("NONE", "DECLINED"):
        raise invalid("ALREADY_APPLIED", f"Your programme status is {p['status']}")
    p.update(status="APPLIED", applied_at=_now())
    store.emit("programme.applied", buyer_id=actor)
    return view(actor, for_bank=False)


def offer(actor: str, buyer_id: str, limit_cents: int, rate_bps: int) -> dict:
    if store.orgs[actor]["kind"] != "bank":
        raise forbidden("Only the bank approves buyers")
    p = _buyer(buyer_id)
    if p["status"] != "APPLIED":
        raise invalid("NOT_APPLIED", "The buyer has not applied, or was already decided")
    if not 1 <= limit_cents <= MAX_LIMIT_CENTS:
        raise invalid("INVALID_TERMS", "Enter a positive limit in whole cents within the supported range")
    if not 1 <= rate_bps <= MAX_RATE_BPS:
        raise invalid("INVALID_TERMS", "Enter an annual rate from 0.01% to 49.99%")
    p.update(status="OFFERED", limit_cents=limit_cents, rate_bps=rate_bps, offered_at=_now(), decided_by=actor)
    store.emit("programme.offered", buyer_id=buyer_id, limit_cents=limit_cents, rate_bps=rate_bps)
    return view(buyer_id)


def decline(actor: str, buyer_id: str, reason: str = "") -> dict:
    if store.orgs[actor]["kind"] != "bank":
        raise forbidden("Only the bank decides")
    p = _buyer(buyer_id)
    if p["status"] not in ("APPLIED", "OFFERED"):
        raise invalid("NOTHING_TO_DECLINE", f"Programme status is {p['status']}")
    reason = (reason or "").strip()
    if not reason or reason.casefold() in LEGACY_DEFAULT_REASONS:
        reason = decline_reason(buyer_id)
    p.update(status="DECLINED", decline_reason=reason, decided_by=actor, declined_at=_now())
    store.emit("programme.declined", buyer_id=buyer_id, reason=reason)
    return view(buyer_id)


def accept(actor: str, agree: bool) -> dict:
    p = _buyer(actor)
    if p["status"] != "OFFERED":
        raise invalid("NO_OFFER", "There is no offer from the bank to accept")
    if not agree:
        raise AppError(422, "MUST_AGREE", "Tick that you agree to the programme terms")
    p.update(status="ACTIVE", agreement_accepted_at=_now(), agreement_version=AGREEMENT_VERSION)
    store.buyer_limits[actor] = p["limit_cents"]
    store.emit("programme.joined", buyer_id=actor, limit_cents=p["limit_cents"], rate_bps=p["rate_bps"])
    return view(actor, for_bank=False)
