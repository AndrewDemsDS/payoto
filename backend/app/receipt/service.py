"""Deliveries, NFC tags and receipts.

Flow: the supplier creates a delivery, activates it (binds an opaque tag), the buyer taps the tag,
then submits accepted quantities. A clean receipt issues the invoice through app.core.service for
the ACCEPTED total, one invoice line per accepted delivery line, and attaches a CSV delivery record
to the Jinius invoice. A flagged receipt goes to REVIEW_REQUIRED and creates no invoice.

Tag states: UNASSIGNED -> ACTIVATED -> CONSUMED. This module never moves money itself.

Stickers: the bank issues pre-written NFC stickers (backend/fixtures/stickers.json), each holding
<base>/t/<sticker_id>. Activation can bind one to a delivery; its id is then the delivery's tag ref.
After the receipt the sticker is free for the next delivery. by_tag keeps, per sticker, the latest
delivery that used it: that delivery is the bound one while ACTIVATED. A tap on a free sticker
finds nothing (404 TAG_NOT_ACTIVE).
"""
import csv
import io
import json
import re
import secrets
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.adapters import jinius
from app.core.invoice_lines import MAX_TOTAL_CENTS
from app.core import service as core
from app.core.store import store
from app.shared.errors import AppError, conflict, forbidden, invalid, not_found

TAP_PATH = "/business/tap/{ref}"
STICKER_PATH = "/t/{ref}"
STICKERS_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "stickers.json"


def _load_stickers() -> dict[str, str]:
    """sticker id -> owner org id. Static: survives reset and restarts."""
    rows = json.loads(STICKERS_FILE.read_text())["stickers"]
    return {r["sticker_id"].upper(): r["owner_id"] for r in rows}


STICKERS = _load_stickers()

# Minimum plausible minutes from activation (truck leaves) to receipt, per city pair. Symmetric.
TRANSIT_MINUTES = {
    frozenset(["limassol", "nicosia"]): 45,
}
SAME_CITY_MINUTES = 10
DEFAULT_MINUTES = 10  # unknown city pair: same floor as a same-city run

MAX_REJECT_PERCENT = 10      # QTY_MISMATCH above this share of the ordered quantity
OUTLIER_FACTOR = 3           # AMOUNT_OUTLIER above this times the supplier's median
OUTLIER_MIN_HISTORY = 3      # need this many previous receipts before the outlier rule applies


class _State:
    def __init__(self):
        self.clear()

    def clear(self):
        self.deliveries: dict[str, dict] = {}
        self.by_tag: dict[str, str] = {}           # opaque ref -> delivery id
        self.accepted_totals: dict[str, list[int]] = {}  # supplier -> previous accepted totals


_state = _State()


def state() -> _State:
    """Receipt state. Cleared whenever the core store is reset (see the hook below)."""
    return _state


def reset() -> None:
    _state.clear()


def dump() -> dict:
    """Receipt state for persist.py snapshots (sticker bindings live in by_tag)."""
    return {"deliveries": _state.deliveries, "by_tag": _state.by_tag,
            "accepted_totals": _state.accepted_totals}


def restore(data: dict) -> None:
    _state.clear()
    _state.deliveries = data.get("deliveries", {})
    _state.by_tag = data.get("by_tag", {})
    _state.accepted_totals = data.get("accepted_totals", {})


store.on_reset.append(reset)
store.snapshot_parts["receipt"] = (dump, restore)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _numbers(d: dict):
    """Invoice numbers for a delivery, in the order to try: INV-<order ref>, then INV-<order ref>-2, -3, ...
    (INV-<date>-<n> when the order has no usable ref). Numbers this seller already used are skipped."""
    ref = re.sub(r"[^A-Z0-9-]+", "-", (d.get("order_ref") or "").upper()).strip("-")[:30]
    head = f"INV-{ref}" if ref else f"INV-{store.today().strftime('%Y%m%d')}"
    n = 1
    while True:
        number = head if n == 1 and ref else f"{head}-{n}"
        if not core.number_used(d["seller_id"], number):
            yield number
        n += 1


def next_order_ref(seller_id: str, first: int = 118) -> str:
    """The next free order number in the app's one format, PO-<year>-<n> (the demo order is PO-2026-118)."""
    year = store.today().year
    pattern = re.compile(f"PO-{year}-([0-9]+)")
    nums = [int(m.group(1)) for x in state().deliveries.values()
            if x["seller_id"] == seller_id and (m := pattern.fullmatch(x.get("order_ref") or ""))]
    return f"PO-{year}-{max([first - 1, *nums]) + 1}"


def _issue(d: dict, total: int, due, lines) -> dict:
    """Issue the delivery's invoice. A number Jinius already holds (sent before a demo reset) is skipped."""
    tries = _numbers(d)
    for _ in range(20):
        try:
            return core.issue_invoice(d["seller_id"], next(tries), d["buyer_id"], total, due, lines)
        except AppError as e:
            if e.code != "DUPLICATE_NUMBER":
                raise
    raise AppError(409, "DUPLICATE_NUMBER", "Could not find a free invoice number for this delivery")


def _get(delivery_id: str) -> dict:
    d = state().deliveries.get(delivery_id)
    if not d:
        raise not_found("Delivery")
    return d


def wrong_party(message: str) -> AppError:
    return AppError(403, "WRONG_PARTY", message)


def min_transit_minutes(from_city: str, to_city: str) -> int:
    a, b = from_city.strip().lower(), to_city.strip().lower()
    if a == b:
        return SAME_CITY_MINUTES
    return TRANSIT_MINUTES.get(frozenset([a, b]), DEFAULT_MINUTES)


def view(d: dict, who: str) -> dict:
    """What a company may see. Only the supplier sees the tag ref, so nobody can receipt without
    the physical tap."""
    seller = who == d["seller_id"]
    sticker = d.get("sticker_id")
    out = {k: v for k, v in d.items() if k != "tag_ref"}
    out["sticker_id"] = sticker if seller else None
    path = STICKER_PATH if sticker else TAP_PATH
    out["tag_url"] = path.format(ref=d["tag_ref"]) if seller and d["tag_ref"] else None
    return out


def _sticker_ref(ref: str) -> str | None:
    """The sticker id when ref names a bank-issued sticker (any case), else None."""
    up = ref.strip().upper()
    return up if up in STICKERS else None


def _bound(sticker_id: str) -> dict | None:
    """The delivery the sticker is bound to now (activated, not yet received)."""
    d = state().deliveries.get(state().by_tag.get(sticker_id, ""))
    return d if d and d["tag_state"] == "ACTIVATED" else None


# ---- supplier -------------------------------------------------------------

def create_delivery(actor: str, order_ref: str, buyer_id: str, lines: list[dict], due_days: int,
                    from_city: str, to_city: str) -> dict:
    if store.orgs[actor]["kind"] != "sme":
        raise forbidden("Only a supplier creates deliveries")
    if buyer_id not in store.orgs or buyer_id == actor or store.orgs[buyer_id]["kind"] != "buyer":
        raise invalid("INVALID_BUYER", "Unknown buyer")
    if not lines:
        raise invalid("INVALID_DELIVERY", "A delivery needs at least one line")
    for ln in lines:
        if ln["quantity_ordered"] <= 0 or ln["unit_price_cents"] <= 0:
            raise invalid("INVALID_DELIVERY", "Quantities and prices must be positive")
    total = sum(ln["quantity_ordered"] * ln["unit_price_cents"] for ln in lines)
    if total > MAX_TOTAL_CENTS:
        raise invalid("INVALID_DELIVERY", "The order total can be at most €1,000,000")
    if due_days <= 0:
        raise invalid("INVALID_DELIVERY", "due_days must be positive")
    d = {"id": store.new_id("dlv"), "order_ref": order_ref, "seller_id": actor, "buyer_id": buyer_id,
         "lines": [dict(ln, quantity_accepted=None) for ln in lines], "due_days": due_days,
         "from_city": from_city, "to_city": to_city, "status": "CREATED",
         "tag_state": "UNASSIGNED", "tag_ref": None, "sticker_id": None, "activated_at": None, "received_at": None,
         "ordered_total_cents": total,
         "accepted_total_cents": None, "flags": [], "invoice_id": None, "external_ref": None,
         "attachment_id": None, "attachment_error": None}
    state().deliveries[d["id"]] = d
    store.emit("delivery.created", delivery_id=d["id"], seller_id=actor, buyer_id=buyer_id)
    return view(d, actor)


def activate(actor: str, delivery_id: str, sticker_id: str | None = None) -> dict:
    """Start the delivery. With sticker_id, bind that bank-issued sticker; without, a random ref."""
    d = _get(delivery_id)
    if actor != d["seller_id"]:
        raise forbidden("Only the supplier activates its delivery")
    if d["tag_state"] != "UNASSIGNED":
        raise conflict("TAG_ALREADY_ACTIVE", "This delivery already has a tag")
    if sticker_id is None:
        ref = secrets.token_urlsafe(16)
    else:
        ref = _sticker_ref(sticker_id)
        if ref is None:
            raise AppError(404, "UNKNOWN_STICKER", "No sticker with this id")
        if STICKERS[ref] != actor:
            raise wrong_party("This sticker was issued to another company")
        if _bound(ref):
            raise conflict("STICKER_IN_USE", "This sticker is on a delivery that has not been received yet")
    sticker = ref if sticker_id is not None else None
    d.update(tag_ref=ref, tag_state="ACTIVATED", status="IN_TRANSIT", activated_at=_now().isoformat(),
             sticker_id=sticker)
    state().by_tag[ref] = d["id"]
    store.emit("delivery.activated", delivery_id=d["id"], **({"sticker_id": sticker} if sticker else {}))
    return view(d, actor)


def list_stickers(actor: str) -> list[dict]:
    """Stickers the company holds (the bank sees all), and whether each is free or bound."""
    out = []
    for sid, owner in STICKERS.items():
        if store.orgs[actor]["kind"] != "bank" and owner != actor:
            continue
        bound = _bound(sid)
        out.append({"sticker_id": sid, "owner_id": owner, "status": "BOUND" if bound else "FREE",
                    "delivery_id": bound["id"] if bound else None,
                    "last_delivery_id": state().by_tag.get(sid),
                    "tag_url": STICKER_PATH.format(ref=sid)})
    return out


def sticker(actor: str, sticker_id: str) -> dict:
    """One sticker, for its owner: free or bound, and the owner's deliveries it could go on now
    (created, no tag yet). Lets a phone that taps a free sticker register it to a delivery.

    Any other company gets the same 404 as an unknown id, so the route never tells whether a
    sticker exists. The bank reads the status only, never a supplier's deliveries."""
    sid = _sticker_ref(sticker_id)
    owner = STICKERS.get(sid or "")
    bank = store.orgs[actor]["kind"] == "bank"
    if owner is None or (actor != owner and not bank):
        raise AppError(404, "UNKNOWN_STICKER", "No sticker with this id")
    bound = _bound(sid)
    shippable = [] if bank else [
        {"id": d["id"], "order_ref": d["order_ref"], "buyer_id": d["buyer_id"],
         "lines": ", ".join(f"{ln['quantity_ordered']} x {ln['description']}" for ln in d["lines"]),
         "total_cents": d["ordered_total_cents"], "from_city": d["from_city"], "to_city": d["to_city"]}
        for d in state().deliveries.values()
        if d["seller_id"] == owner and d["status"] == "CREATED" and d["tag_state"] == "UNASSIGNED"]
    return {"sticker_id": sid, "owner_id": owner, "status": "BOUND" if bound else "FREE",
            "delivery_id": bound["id"] if bound else None, "tag_url": STICKER_PATH.format(ref=sid),
            "shippable": shippable}


def list_deliveries(actor: str) -> list[dict]:
    ds = state().deliveries.values()
    if store.orgs[actor]["kind"] != "bank":
        ds = [d for d in ds if actor in (d["seller_id"], d["buyer_id"])]
    return [view(d, actor) for d in ds]


def get_delivery(actor: str, delivery_id: str) -> dict:
    d = _get(delivery_id)
    if store.orgs[actor]["kind"] != "bank" and actor not in (d["seller_id"], d["buyer_id"]):
        raise wrong_party("Only the supplier or the buyer of this delivery may see it")
    return view(d, actor)


# ---- buyer ----------------------------------------------------------------

def tap(actor: str, tag_ref: str) -> dict:
    """The buyer opens the tag URL. Read only: the tag is not consumed.

    A sticker id resolves only to the delivery bound to it now. A free sticker (its last delivery
    received or held for review) shows nothing, so it never replays an old delivery. A one-off
    ref keeps pointing at its own delivery (consumed, so the page shows the tag was already used)."""
    sticker = _sticker_ref(tag_ref)
    if sticker:
        d = _bound(sticker)
        if d is None:
            # Its last delivery's buyer and the sticker's supplier may learn which order used it last
            # ("already used for delivery X"); anyone else gets no detail.
            last = state().deliveries.get(state().by_tag.get(sticker, ""))
            details = {}
            if last and actor in (last["buyer_id"], STICKERS.get(sticker)):
                details = {"last_order_ref": last["order_ref"], "last_delivery_id": last["id"],
                           "last_status": last["status"]}
            raise AppError(404, "TAG_NOT_ACTIVE", "Nothing is on this sticker right now", details)
    else:
        delivery_id = state().by_tag.get(tag_ref)
        if not delivery_id:
            raise not_found("Tag")
        d = _get(delivery_id)
    if actor != d["buyer_id"]:
        raise wrong_party("This delivery is for another company")
    return view(d, actor)


def _flags(d: dict, accepted: list[int], total: int, received: datetime) -> list[dict]:
    flags = []
    ordered = sum(ln["quantity_ordered"] for ln in d["lines"])
    rejected = ordered - sum(accepted)
    if rejected * 100 > ordered * MAX_REJECT_PERCENT:
        flags.append({"code": "QTY_MISMATCH",
                      "message": f"{rejected} of {ordered} units rejected, over {MAX_REJECT_PERCENT}%"})
    minutes = min_transit_minutes(d["from_city"], d["to_city"])
    took = received - datetime.fromisoformat(d["activated_at"])
    if took < timedelta(minutes=minutes):
        flags.append({"code": "IMPLAUSIBLE_TRANSIT",
                      "message": f"Received {int(took.total_seconds() // 60)} min after activation, "
                                 f"{d['from_city']} to {d['to_city']} needs at least {minutes} min"})
    history = state().accepted_totals.get(d["seller_id"], [])
    if len(history) >= OUTLIER_MIN_HISTORY:
        median = statistics.median(history)
        if total > OUTLIER_FACTOR * median:
            flags.append({"code": "AMOUNT_OUTLIER",
                          "message": f"Accepted total {total} cents is over {OUTLIER_FACTOR}x the "
                                     f"supplier's median of {int(median)} cents"})
    return flags


def delivery_csv(d: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["delivery_id", "order_ref", "line", "description", "quantity_ordered",
                "quantity_accepted", "unit_price_cents", "line_total_cents", "activated_at", "received_at"])
    for i, ln in enumerate(d["lines"], 1):
        w.writerow([d["id"], d["order_ref"], i, ln["description"], ln["quantity_ordered"],
                    ln["quantity_accepted"], ln["unit_price_cents"],
                    ln["quantity_accepted"] * ln["unit_price_cents"], d["activated_at"], d["received_at"]])
    w.writerow([d["id"], d["order_ref"], "total", "", "", "", "", d["accepted_total_cents"], "", ""])
    return buf.getvalue().encode()


def unit_for(description: str) -> str:
    """Crates and boxes go to Jinius as Boxes, anything else as Pieces."""
    text = description.lower()
    return "Boxes" if "crate" in text or "box" in text else "Pieces"


def invoice_lines(lines: list[dict], accepted: list[int]) -> list[dict]:
    """The delivery's invoice lines: what was accepted, at the agreed unit price, no VAT.
    Lines with nothing accepted are left off; the total stays sum(accepted x unit price)."""
    return [{"description": ln["description"], "quantity": qty, "unit": unit_for(ln["description"]),
             "unit_price_cents": ln["unit_price_cents"], "vat": "None"}
            for qty, ln in zip(accepted, lines) if qty > 0]


def submit_receipt(actor: str, delivery_id: str, tag_ref: str, accepted: list[int]) -> dict:
    d = _get(delivery_id)
    if actor != d["buyer_id"]:
        raise wrong_party("Only the buyer of this delivery confirms receipt")
    if d["tag_state"] == "CONSUMED":
        raise conflict("TAG_REPLAY", "This tag was already used for a receipt")
    if d["tag_state"] != "ACTIVATED":
        raise invalid("TAG_NOT_ACTIVE", "The supplier has not activated this delivery")
    if d.get("sticker_id"):
        tag_ref = _sticker_ref(tag_ref) or tag_ref  # sticker ids are case-insensitive
    if not secrets.compare_digest(tag_ref.encode(), d["tag_ref"].encode()):
        raise wrong_party("This tag does not belong to this delivery")
    if len(accepted) != len(d["lines"]):
        raise invalid("INVALID_RECEIPT", "Send one accepted quantity per delivery line")
    for qty, ln in zip(accepted, d["lines"]):
        if qty < 0 or qty > ln["quantity_ordered"]:
            raise invalid("INVALID_RECEIPT", "Accepted quantity must be between 0 and the ordered quantity")

    received = _now()
    total = sum(q * ln["unit_price_cents"] for q, ln in zip(accepted, d["lines"]))
    flags = _flags(d, accepted, total, received)

    invoice = None
    if not flags:
        # Issue first: if Jinius fails, nothing changes and the tag stays usable for a retry.
        due = store.today() + timedelta(days=d["due_days"])
        invoice = _issue(d, total, due, invoice_lines(d["lines"], accepted))

    for qty, ln in zip(accepted, d["lines"]):
        ln["quantity_accepted"] = qty
    d.update(tag_state="CONSUMED", received_at=received.isoformat(), accepted_total_cents=total, flags=flags)
    state().accepted_totals.setdefault(d["seller_id"], []).append(total)

    if flags:
        d["status"] = "REVIEW_REQUIRED"
        store.emit("receipt.flagged", delivery_id=d["id"], flags=[f["code"] for f in flags],
                   accepted_total_cents=total)
        return view(d, actor)

    d.update(status="RECEIVED", invoice_id=invoice["id"], external_ref=invoice["external_ref"])
    try:
        d["attachment_id"] = jinius.attach_file(invoice["external_ref"], d["seller_id"],
                                                f"delivery-{d['id']}.csv", delivery_csv(d), "text/csv")
    except AppError as e:  # the invoice exists; a missing attachment must not undo the receipt
        d["attachment_error"] = e.message
    store.emit("receipt.confirmed", delivery_id=d["id"], invoice_id=invoice["id"],
               accepted_total_cents=total)
    return view(d, actor)


# ---- bank review of a held delivery --------------------------------------

def review_delivery(delivery_id: str, release: bool) -> dict:
    """The bank looked at a held receipt: release it (the invoice is issued for what was accepted) or reject it."""
    d = _get(delivery_id)
    if d["status"] != "REVIEW_REQUIRED":
        raise invalid("NOT_HELD", "Only a delivery held for review can be released or rejected")
    if not release:
        d["status"] = "REJECTED"
        store.emit("receipt.rejected", delivery_id=d["id"])
        return view(d, "bank")
    due = store.today() + timedelta(days=d["due_days"])
    total = d.get("accepted_total_cents") or 0
    accepted = [ln.get("quantity_accepted") or 0 for ln in d["lines"]]
    invoice = _issue(d, total, due, invoice_lines(d["lines"], accepted) if total else None)
    d.update(status="RECEIVED", invoice_id=invoice["id"], external_ref=invoice["external_ref"], released=True)
    try:
        d["attachment_id"] = jinius.attach_file(invoice["external_ref"], d["seller_id"],
                                                f"delivery-{d['id']}.csv", delivery_csv(d), "text/csv")
    except AppError as e:
        d["attachment_error"] = e.message
    store.emit("receipt.released", delivery_id=d["id"], invoice_id=invoice["id"], accepted_total_cents=total)
    return view(d, "bank")


# ---- demo -----------------------------------------------------------------

def age_delivery(delivery_id: str, minutes: int) -> dict:
    """Demo only: pretend the truck left `minutes` earlier, so a live tap passes the transit rule."""
    d = _get(delivery_id)
    if d["tag_state"] != "ACTIVATED":
        raise invalid("TAG_NOT_ACTIVE", "Only an activated, unreceived delivery can be aged")
    at = datetime.fromisoformat(d["activated_at"]) - timedelta(minutes=minutes)
    d["activated_at"] = at.isoformat()
    return view(d, d["seller_id"])
