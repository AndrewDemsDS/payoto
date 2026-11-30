"""The annual rate for a quote, worked out again on every request.

    rate = max(agreed rate, bank base + buyer's record) + term

- Bank base: PAYOTO_BASE_RATE_BPS (default 300). ILLUSTRATIVE, not a published Bank of Cyprus rate.
- Buyer's record: 200 bps for a buyer that pays on time, plus 15 bps for each day its recent payments
  (last 90 days) ran late beyond a 5 day tolerance, up to 600 bps. No payment history: 400 bps.
  It moves as the record moves, so a buyer that starts paying late costs more on the next quote.
- Agreed rate: what the bank agreed with the buyer when it joined the programme. The quote never
  goes below it.
- Term: 25 bps for each started 30 days beyond 60 days to the due date.

The late-payment model can add its own surcharge afterwards (v2_score.decide). PAYOTO_ANNUAL_RATE_BPS,
when set, still fixes one rate for everyone. PAYOTO_RATE_MODE=agreed switches this off: the agreed
rate (or 500) is used as it is.
"""
import os

ON_TIME_BPS, PER_DAY_BPS, TOLERANCE_DAYS, RECORD_CAP_BPS, NO_HISTORY_BPS = 200, 15, 5, 600, 400
TERM_FREE_DAYS, TERM_STEP_DAYS, TERM_STEP_BPS = 60, 30, 25


def _base_bps() -> int:
    raw = os.environ.get("PAYOTO_BASE_RATE_BPS", "300")
    return int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 5 else 300


def record_bps(recent_days_late: float | None) -> int:
    """The buyer's part of the rate, from how late its recent payments ran. Rounded to 5 bps."""
    if recent_days_late is None:
        return NO_HISTORY_BPS
    extra = PER_DAY_BPS * max(0.0, recent_days_late - TOLERANCE_DAYS)
    return min(RECORD_CAP_BPS, ON_TIME_BPS + 5 * round(extra / 5))


def term_bps(days_to_due: int) -> int:
    over = max(0, days_to_due - TERM_FREE_DAYS)
    return TERM_STEP_BPS * -(-over // TERM_STEP_DAYS)  # each started step counts


def late_days(buyer_id: str) -> dict:
    """THE days-late figure for a buyer, shared by the quote, the Buyers page and OTO.

    Average days late of the buyer's payments to all suppliers in the last 90 days (bank.service
    payment_summary), or over every recorded payment when none fall in that window.
    """
    from app.bank.service import payment_summary  # imported here: the bank module imports the core
    s = payment_summary(buyer_id)
    recent = s["recent_avg_days_late"] is not None
    return {"avg_days_late": s["recent_avg_days_late"] if recent else s["avg_days_late"],
            "payments": s["recent_payments"] if recent else s["payments"],
            "window_days": s["recent_window_days"] if recent else None,
            "window": f"last {s['recent_window_days']} days" if recent else "all recorded payments",
            "scope": "payments to all suppliers"}


def late_days_all(buyer_id: str) -> dict:
    """The same measure over every recorded payment (the longer view next to late_days)."""
    from app.bank.service import payment_summary
    s = payment_summary(buyer_id)
    return {"avg_days_late": s["avg_days_late"], "payments": s["payments"], "window_days": None,
            "window": "all recorded payments", "scope": "payments to all suppliers"}


def _pct(bps: int) -> str:
    return f"{bps / 100:g}%"


def finalize(price: dict, final_bps: int, risk_bps: int) -> str:
    """Write the final rate into the pricing box with every part that makes it up, so the quote's
    rate_bps, its pricing data and its reason text always state the same figure.

    dynamic: (agreed rate, or bank base + record) + term + late-payment risk = final.
    Returns the sentence for the quote's reasons."""
    price["risk_bps"] = risk_bps
    price["rate_before_risk_bps"] = final_bps - risk_bps
    price["rate_bps"] = final_bps
    parts: list[dict] = []
    if price.get("mode") == "dynamic":
        if price.get("held_at_agreed"):
            parts.append({"name": "rate agreed with the buyer", "bps": price["agreed_bps"]})
        else:
            parts += [{"name": "bank base", "bps": price["base_bps"]},
                      {"name": "buyer's payment record", "bps": price["record_bps"]}]
        if price.get("term_bps"):
            parts.append({"name": "longer term", "bps": price["term_bps"]})
    else:
        parts.append({"name": "agreed rate" if price.get("mode") == "agreed" else "configured rate",
                      "bps": final_bps - risk_bps - (price.get("after_due_bps") or 0)})
    if price.get("after_due_bps"):
        parts.append({"name": "late surcharge", "bps": price["after_due_bps"]})
    if risk_bps:
        parts.append({"name": "late-payment risk", "bps": risk_bps})
    if sum(x["bps"] for x in parts) != final_bps:  # never show parts that do not add up
        parts = [{"name": "rate", "bps": final_bps}]
    for x in parts:  # "label" is the plain text for a screen; "name" feeds the reason sentence
        x["label"] = x["name"][:1].upper() + x["name"][1:]
    price["parts"] = parts
    sentence = f"The request passed the financing rules at a {_pct(final_bps)} annual rate"
    if len(parts) > 1:
        sentence += ": " + " + ".join(f"{_pct(x['bps'])} {x['name']}" for x in parts)
    return sentence + "."


def rate_today(buyer_id: str, agreed_bps: int | None, days_to_due: int) -> dict:
    """The rate for this buyer and term right now, with the parts that make it up (for the decision box)."""
    if os.environ.get("PAYOTO_RATE_MODE", "dynamic").strip().lower() == "agreed":
        return {"mode": "agreed", "agreed_bps": agreed_bps, "rate_bps": agreed_bps or 500}
    late = late_days(buyer_id)
    recent = late["avg_days_late"]
    base, record, term = _base_bps(), record_bps(recent), term_bps(days_to_due)
    floor = max(agreed_bps or 0, base + record)
    return {"mode": "dynamic", "base_bps": base, "record_bps": record, "recent_days_late": recent,
            "recent_payments": late["payments"], "recent_window": late["window"],
            "recent_window_days": late["window_days"], "agreed_bps": agreed_bps,
            "held_at_agreed": bool(agreed_bps and agreed_bps > base + record),
            "term_bps": term, "rate_bps": floor + term}
