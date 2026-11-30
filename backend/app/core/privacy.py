"""Who may see what (review items #13, #14). The bank sees everything; a company sees only its own part.

A company's part: invoices it sent or received, the e-cheques (receivables) of those invoices, e-cheques it
holds a piece of, offers to or from it, its quotes, and its deliveries. An event is shown to a company when
its payload names the company or one of those things.
"""
from datetime import date

from app.core.store import store
from app.shared.errors import forbidden


def is_bank(org_id: str) -> bool:
    return store.orgs.get(org_id, {}).get("kind") == "bank"


def related_ids(org_id: str) -> set[str]:
    ids = {org_id}
    invoices = {i["id"] for i in store.invoices.values() if org_id in (i.get("seller_id"), i.get("buyer_id"))}
    ids |= invoices
    rcvs = {r["id"] for r in store.receivables.values()
            if r.get("invoice_id") in invoices or r.get("buyer_id") == org_id}
    rcvs |= {p["receivable_id"] for p in store.positions.values() if p.get("holder") == org_id}
    ids |= rcvs
    ids |= {store.receivables[r]["invoice_id"] for r in rcvs if r in store.receivables}
    ids |= {a["id"] for a in store.assignments.values()
            if org_id in (a.get("from_id"), a.get("to_id")) or a.get("receivable_id") in rcvs}
    ids |= {q["id"] for q in store.quotes.values() if q.get("holder_id") == org_id}
    try:
        from app.receipt.service import state
        ids |= {d["id"] for d in state().deliveries.values() if org_id in (d.get("seller_id"), d.get("buyer_id"))}
    except Exception:  # receipt module not loaded: no deliveries to add
        pass
    return ids


def _mentions(value, ids: set[str]) -> bool:
    if isinstance(value, str):
        return value in ids
    if isinstance(value, dict):
        return any(_mentions(v, ids) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_mentions(v, ids) for v in value)
    return False


def events_for(org_id: str, after: int = 0) -> list[dict]:
    """The bank sees every event. A company sees an event only when it is a party to it, and then only
    the part that concerns its own deal (event_view). Who holds which piece, who was paid early, for how
    much, at what price, BoC references and balances stay with the bank."""
    new = [e for e in store.events if e["seq"] > after]
    if is_bank(org_id):
        return new
    ids = related_ids(org_id)
    out = []
    for e in new:
        payload = event_view(e, org_id, ids)
        if payload is not None:
            out.append({**e, "payload": payload})
    return out


# What a holder may read in its own quote's decision data: the parts that price its own deal and the
# late-payment risk figure. Not the bank's limit, the buyer's record with other suppliers, the overdue
# counts behind a review, or where the bank's data came from.
QUOTE_DATA_FOR_HOLDER = ("as_of", "pricing", "lateness_model")
PRICING_FOR_HOLDER = ("after_due_bps", "days_overdue", "carry_days", "mode", "base_bps", "record_bps", "term_bps", "risk_bps", "rate_before_risk_bps",
                      "rate_bps", "parts", "held_at_agreed", "recent_window")
MODEL_FOR_HOLDER = ("mode", "score", "risk", "label", "extra_bps", "decided", "error", "reason", "note", "medium_at", "high_at")


def quote_view(q: dict, org_id: str) -> dict:
    """A quote as its holder sees it (the bank sees it all)."""
    if is_bank(org_id):
        return q
    data = q.get("decision_data") or {}
    pricing = {k: v for k, v in (data.get("pricing") or {}).items() if k in PRICING_FOR_HOLDER}
    if pricing.get("held_at_agreed"):
        pricing["agreed_bps"] = (data.get("pricing") or {}).get("agreed_bps")
    if "record_bps" in pricing:
        # The buyer's record covers its payments to every supplier: the holder learns only how its rate is
        # set, never the figures behind it. "No history yet" only when the bank has none.
        full = data.get("pricing") or {}
        has_history = full.get("recent_days_late") is not None or bool(full.get("recent_payments"))
        if not has_history:
            from app.bank.service import payment_summary
            rcv = store.receivables.get(q.get("receivable_id") or "") or {}
            has_history = bool(rcv) and bool(payment_summary(rcv["buyer_id"]).get("payments"))
        pricing["record_has_history"] = has_history
        pricing["record_label"] = ("Buyer's payment record, as rated by the bank" if has_history
                                   else "Buyer's payment record (no history yet)")
    model = {k: v for k, v in (data.get("lateness_model") or {}).items() if k in MODEL_FOR_HOLDER}
    view = {k: v for k, v in q.items() if k not in ("decision_data", "parts", "payout_attempt")}
    view["decision_data"] = {k: data[k] for k in QUOTE_DATA_FOR_HOLDER if k in data}
    if "pricing" in data:
        view["decision_data"]["pricing"] = pricing
    if "lateness_model" in data:
        view["decision_data"]["lateness_model"] = model
    return view


def settlement_view(stl: dict, org_id: str) -> dict:
    """A settlement as the buyer sees it: one payment to the bank, no holders, split or bank refs. Paid
    directly (no bank), the buyer paid each holder itself, so it sees whom and how much."""
    if is_bank(org_id) or (stl.get("payment") or {}).get("direct"):
        return stl
    return {"id": stl["id"], "receivable_id": stl["receivable_id"], "amount_cents": stl["amount_cents"],
            "paid_to": "Bank of Cyprus"}


def assignment_view(a: dict, org_id: str) -> dict:
    """An offer of a piece: the sender's own piece ids stay out of it."""
    return a if is_bank(org_id) else {k: v for k, v in a.items() if k != "parts"}


def _pick(p: dict, *keys: str) -> dict:
    return {k: p[k] for k in keys if k in p}


def _invoice_parties(invoice_id: str | None) -> tuple[str | None, str | None]:
    inv = store.invoices.get(invoice_id or "") or {}
    return inv.get("seller_id"), inv.get("buyer_id")


def _rcv_parties(receivable_id: str | None) -> tuple[str | None, str | None, dict]:
    rcv = store.receivables.get(receivable_id or "") or {}
    seller, buyer = _invoice_parties(rcv.get("invoice_id"))
    return seller, buyer, rcv


def _own_cents(receivable_id: str, org_id: str) -> int:
    return sum(p["amount_cents"] for p in store.positions.values()
               if p["receivable_id"] == receivable_id and p["holder"] == org_id and p["status"] == "ACTIVE")


def _ever_held(receivable_id: str | None, org_id: str) -> bool:
    return any(p["receivable_id"] == receivable_id and p["holder"] == org_id for p in store.positions.values())


def _quote_holder(quote_id: str | None) -> str | None:
    return (store.quotes.get(quote_id or "") or {}).get("holder_id")


def _piece_label(receivable_id: str | None, org: str) -> dict:
    """What a holder that is not the seller may know of its own piece, for a screen to print instead of the
    seller's invoice: a label ("e-cheque from Magics Fresh Market due 27 Jan 2027") and its own amount
    (what was passed to it, else what it holds now)."""
    rcv = store.receivables.get(receivable_id or "")
    if not rcv:
        return {}
    due = date.fromisoformat(rcv["due_date"])
    buyer = store.orgs.get(rcv["buyer_id"], {}).get("name", rcv["buyer_id"])
    received = sum(a["amount_cents"] for a in store.assignments.values()
                   if a["receivable_id"] == rcv["id"] and a["to_id"] == org and a["status"] == "ACCEPTED")
    held = _own_cents(rcv["id"], org)
    return {"piece_label": f"e-cheque from {buyer} due {due.day} {due.strftime('%b %Y')}",
            "piece_cents": received or held, "buyer_name": buyer}


def event_view(e: dict, org: str, ids: set[str] | None = None) -> dict | None:
    """What one company may see of one event, or None. Unknown event types: the bank only."""
    p = e.get("payload") or {}
    t = e.get("type") or ""
    if t in ("invoice.issued", "invoice.approved_outside_programme", "debt.approved", "jinius.approved_externally",
             "jinius.paid_externally", "jinius.conflict", "jinius.mirror_failed"):
        seller, buyer = _invoice_parties(p.get("invoice_id"))
        if org in (seller, buyer, p.get("debtor_id"), p.get("creditor_id")):
            return {k: v for k, v in p.items() if k != "message"} if t == "jinius.mirror_failed" else dict(p)
        return None
    if t == "invoice.approved":
        seller, buyer = _invoice_parties(p.get("invoice_id"))
        if org in (seller, buyer):
            return dict(p)
        if _ever_held(p.get("receivable_id"), org):  # a holder: its piece's e-cheque, due date only
            return {**_pick(p, "receivable_id", "due_date"), **_piece_label(p.get("receivable_id"), org)}
        return None
    if t in ("quote.created", "quote.reserved", "funding.review_requested", "funding.confirmed", "funding.declined"):
        holder = p.get("holder_id") or _quote_holder(p.get("quote_id"))
        return dict(p) if org == holder else None
    if t == "jinius.notice_attached":
        if org != p.get("holder_id"):
            return None
        # A holder that is not the seller learns that the notice exists, not the seller's invoice.
        if org == p.get("seller_id"):
            return dict(p)
        rcv_id = (store.invoices.get(p.get("invoice_id") or "") or {}).get("receivable_id")
        return {**_pick(p, "holder_id", "file_name"), **_piece_label(rcv_id, org)}
    if t == "settlement.failed":
        # Only the buyer who tried to pay (and the bank): the amount and a plain message, no reason code.
        return _pick(p, "receivable_id", "amount_cents", "message") if org == p.get("buyer_id") else None
    if t in ("assignment.proposed", "claim.assigned", "assignment.declined", "assignment.expired"):
        a = store.assignments.get(p.get("assignment_id") or "") or {}
        if org in (a.get("from_id"), a.get("to_id"), p.get("from_id"), p.get("to_id")):
            return dict(p)
        return None
    if t == "debt.paid":
        return dict(p) if org in (p.get("debtor_id"), p.get("creditor_id")) else None
    if t == "settlement.done":
        seller, buyer, _ = _rcv_parties(p.get("receivable_id"))
        base = _pick(p, "settlement_id", "receivable_id", "paid_on", "direct", "demo_only")
        mine = [a for a in p.get("allocations") or [] if a.get("holder_id") == org]
        if org == buyer:
            # The buyer pays once. With the bank, it pays the bank: no holders, no split, no bank refs.
            # Without the bank it pays each holder itself, so it needs to know whom and how much.
            return {**base, "amount_cents": p.get("amount_cents"),
                    **({"allocations": p.get("allocations")} if p.get("direct") else {})}
        if mine:
            return {**base, "allocations": mine, "amount_cents": sum(a["amount_cents"] for a in mine)}
        if org == seller:
            return {**base, "paid_in_full": True}
        return None
    if t == "settlement.late_allowed":
        seller, buyer, rcv = _rcv_parties(p.get("receivable_id"))
        if org == buyer or (rcv and _own_cents(rcv["id"], org)):
            return _pick(p, "receivable_id", "buyer_id", "days_late")
        return None
    if t == "receivable.defaulted":
        seller, buyer, rcv = _rcv_parties(p.get("receivable_id"))
        own = [h for h in p.get("still_owed_to") or [] if h.get("holder_id") == org]
        # What this company was paid early itself (it keeps it); never what others were paid.
        kept = [h for h in p.get("paid_early") or [] if h.get("holder_id") == org]
        if org not in (seller, buyer) and not own and not kept:
            return None
        out = _pick(p, "receivable_id", "buyer_id", "buyer_name", "due_date", "days_late", "status")
        if org in (seller, buyer):
            out.update(_pick(p, "invoice_number"))
        if org == buyer:
            out["face_cents"] = p.get("face_cents")
        out["still_owed_to"] = own
        out["paid_early"] = kept
        if own:
            out["face_cents"] = sum(h["amount_cents"] for h in own)
        return out
    if t == "clearing.done":
        mine = [b for b in p.get("bills") or [] if org in (b.get("debtor_id"), b.get("creditor_id"))]
        if not mine:
            return None
        near = {store.orgs.get(x, {}).get("name") for b in mine for x in (b["debtor_id"], b["creditor_id"])}
        return {**_pick(p, "reference", "amount_cents", "by"), "bills": mine,
                "names": [n for n in p.get("names") or [] if n in near]}
    if t in ("credit.requested", "credit.declined", "credit.approved"):
        # The buyer sees its own request and the bank's answer. A holder paid in full sees only its own
        # payment. Who else was paid, and the loan terms, stay with the bank and the buyer.
        if org == p.get("buyer_id"):
            return {k: v for k, v in p.items() if k != "paid_now"}
        own = [x for x in p.get("paid_now") or [] if x.get("holder_id") == org]
        if t == "credit.approved" and own:
            return {**_pick(p, "request_id", "receivable_id", "kind", "buyer_id", "reference"),
                    "paid_now": own, **_piece_label(p.get("receivable_id"), org)}
        return None
    if t.startswith("programme."):
        return dict(p) if org == p.get("buyer_id") else None
    if t.startswith("delivery.") or t.startswith("receipt."):
        ids = ids if ids is not None else related_ids(org)
        return dict(p) if _mentions(p, ids) else None
    return None


def check_receivable(org_id: str, receivable_id: str) -> None:
    """Holders of an e-cheque: the bank, its buyer and seller, and anyone holding a piece."""
    if is_bank(org_id):
        return
    rcv = store.receivables.get(receivable_id)
    if rcv is None:
        return  # the service answers 404
    if receivable_id not in related_ids(org_id):
        raise forbidden("Only the bank and the companies on this e-cheque can see who holds it")


def check_exposure(org_id: str, buyer_id: str) -> None:
    """A buyer's limit use: the bank and that buyer only."""
    if not is_bank(org_id) and org_id != buyer_id:
        raise forbidden("Only the bank and this buyer can see its limit")
