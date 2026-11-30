"""In-app notifications (the bell), built from the saved event feed, so there is nothing extra to store
and they survive a restart.

Each company gets only its own messages, and only what it needs for its own deal. Who holds which piece,
who was paid early, for how much and at what price stays with the bank:
  - bank paid early (funding.confirmed):  the business paid (its own amount and reference); the big buyer
                                          only learns it pays Bank of Cyprus on the due date
  - bank said no (funding.declined):      the business that asked
  - piece offered / accepted / declined:  the receiver / the sender (amount only, never the receiver's
                                          later early payment)
  - due-date payment (settlement.done):   each holder its own amount, the seller "paid in full", the buyer
                                          a receipt
  - late payment allowed:                 the buyer, and businesses still owed a piece
  - marked as not paid:                   the buyer, and businesses still owed a piece
"""
from datetime import date

from app.core.store import store

BANK = "Bank of Cyprus"


def _eur(cents: int) -> str:
    return f"€{cents / 100:,.2f}"


def _day(iso: str | None) -> str:
    if not iso:
        return "the due date"
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d.strftime('%b %Y')}"


def _name(org_id: str) -> str:
    return store.orgs.get(org_id, {}).get("name", org_id)


def _is_bank(org_id: str | None) -> bool:
    return store.orgs.get(org_id or "", {}).get("kind") == "bank"


def _rcv_inv(receivable_id: str | None) -> tuple[dict | None, dict | None]:
    rcv = store.receivables.get(receivable_id or "")
    inv = store.invoices.get(rcv["invoice_id"]) if rcv else None
    return rcv, inv


def _note(e: dict, suffix: str, org_id: str, kind: str, title: str, text: str, receivable_id: str | None = None) -> dict:
    return {"seq": e["seq"], "at": e.get("at"), "id": f"{e['seq']}-{suffix}", "org_id": org_id, "kind": kind,
            "receivable_id": receivable_id, "title": title, "text": text}


def _for_funding(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    q = store.quotes.get(p.get("quote_id") or "")
    rcv, inv = _rcv_inv(q["receivable_id"] if q else None)
    if not (q and rcv and inv):
        return []
    holder, buyer, seller = p.get("holder_id"), inv["buyer_id"], inv["seller_id"]
    piece, paid = _eur(p.get("face_cents", 0)), _eur(p.get("proceeds_cents", 0))
    ref = (p.get("payout") or {}).get("ref") or ""
    ref_txt = f" · bank reference {ref}" if ref else ""
    whose = f"your invoice {inv['number']} to {_name(buyer)}" if holder == seller \
        else f"your piece of the e-cheque from {_name(buyer)}"
    out = [_note(e, "holder", holder, "bank.bought", f"{BANK} paid you {paid}",
                 f"For {piece} of {whose}{ref_txt}. {_name(buyer)} pays the bank on {_day(rcv['due_date'])}.",
                 rcv["id"])]
    # The buyer learns only whom to pay and when, once per invoice: not who was paid early or for how much.
    first = next((x for x in store.events if x.get("type") == "funding.confirmed"
                  and (store.quotes.get((x.get("payload") or {}).get("quote_id") or "") or {}).get("receivable_id")
                  == rcv["id"]), None)
    if first is e:
        out.append(_note(e, "buyer", buyer, "pay.bank", f"Invoice {inv['number']}: pay {BANK} on the due date",
                         f"Pay {BANK} {_eur(rcv['face_cents'])} on {_day(rcv['due_date'])} for invoice "
                         f"{inv['number']} from {_name(seller)}. Nothing else changes for you.", rcv["id"]))
    return out


def _for_funding_declined(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    q = store.quotes.get(p.get("quote_id") or "")
    rcv, inv = _rcv_inv(q["receivable_id"] if q else None)
    if not (q and rcv and inv):
        return []
    reason = (p.get("reason") or "").strip()
    return [_note(e, "holder", q["holder_id"], "bank.declined",
                  f"{BANK} declined your early-payment request",
                  f"Your request to be paid early for {_eur(q['face_cents'])} of the e-cheque from "
                  f"{_name(rcv['buyer_id'])} was declined" + (f": {reason}" if reason else "") +
                  f". You keep the piece; {_name(rcv['buyer_id'])} pays it on {_day(rcv['due_date'])}.", rcv["id"])]


def _for_offer(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    a = store.assignments.get(p.get("assignment_id") or "")
    if not a:
        return []
    rcv, _ = _rcv_inv(a["receivable_id"])
    if not rcv:
        return []
    bill = store.invoices.get(a.get("pays_invoice_id") or "")
    for_bill = f" to pay invoice {bill['number']}" if bill else ""
    cents, frm, to = _eur(a["amount_cents"]), a["from_id"], a["to_id"]
    kind = e["type"]
    if kind == "assignment.proposed":
        done = {"ACCEPTED": "you accepted it", "DECLINED": "you declined it", "EXPIRED": "it expired"}.get(a["status"])
        if done:
            return [_note(e, "to", to, "piece.offered", f"{_name(frm)} offered you a {cents} piece: {done}",
                          f"A piece of an e-cheque from {_name(rcv['buyer_id'])}, due {_day(rcv['due_date'])}"
                          f"{for_bill}. Nothing more to do.", rcv["id"])]
        return [_note(e, "to", to, "piece.offered", f"{_name(frm)} offered you a {cents} piece",
                      f"A piece of an e-cheque from {_name(rcv['buyer_id'])}, due {_day(rcv['due_date'])}{for_bill}. "
                      "Accept or decline it in PAYOTO.", rcv["id"])]
    if kind == "claim.assigned":
        return [_note(e, "from", frm, "piece.accepted", f"{_name(to)} accepted your {cents} piece",
                      (f"It pays invoice {bill['number']}." if bill else "It pays what you owe them.") +
                      f" {_name(rcv['buyer_id'])} pays that piece to its new holder on {_day(rcv['due_date'])}.",
                      rcv["id"])]
    return [_note(e, "from", frm, "piece.declined", f"{_name(to)} declined your {cents} piece",
                  f"The {cents} is free again on your e-cheque from {_name(rcv['buyer_id'])}"
                  f"{'; ' + bill['number'] + ' is still open' if bill else ''}.", rcv["id"])]


def _for_failed_payment(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    buyer = p.get("buyer_id")
    if not buyer:
        return []
    return [_note(e, "buyer", buyer, "settlement.failed", "Your payment was rejected",
                  f"Your payment of {_eur(p.get('amount_cents', 0))} to {BANK} was rejected by the bank. "
                  "Nothing was paid. Try again.", p.get("receivable_id"))]


def _for_expired_offer(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    cents, frm, to = _eur(p.get("amount_cents", 0)), p.get("from_id"), p.get("to_id")
    rid = p.get("receivable_id")
    out = []
    if frm:
        out.append(_note(e, "from", frm, "piece.expired", f"Your {cents} offer expired",
                         f"Your {cents} offer to {_name(to)} expired: the e-cheque was paid or closed first.", rid))
    if to:
        out.append(_note(e, "to", to, "piece.expired", f"The {cents} offer from {_name(frm)} expired",
                         f"The {cents} offer from {_name(frm)} expired: the e-cheque was paid or closed first.", rid))
    return out


def _for_settlement(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    rcv, inv = _rcv_inv(p.get("receivable_id"))
    if not (rcv and inv):
        return []
    buyer, seller = inv["buyer_id"], inv["seller_id"]
    if inv.get("demo_only"):
        title = f"Demo payment of {_eur(inv['amount_cents'])} recorded"
        text = f"Invoice {inv['number']} was paid in the PAYOTO demo."
        return [_note(e, "demo-received", seller, "settlement.received", title, text, rcv["id"]),
                _note(e, "demo-receipt", buyer, "settlement.receipt", title, text, rcv["id"])]
    # The buyer's receipt carries its Bank of Cyprus payment reference; never PAYOTO's own ids.
    pay = p.get("payment") or {}
    ref = "" if pay.get("direct") or p.get("direct") else (pay.get("ref") or "")
    out = []
    got = {}
    for x in p.get("allocations") or []:
        got[x["holder_id"]] = got.get(x["holder_id"], 0) + x["amount_cents"]
    for holder, cents in got.items():
        if _is_bank(holder):
            continue
        whose = f"invoice {inv['number']}" if holder == seller else \
            f"your piece of the e-cheque from {_name(buyer)} due {_day(rcv['due_date'])}"
        extra = f" Invoice {inv['number']} is paid in full." if holder == seller else ""
        out.append(_note(e, f"holder-{holder}", holder, "settlement.received",
                         f"{_name(buyer)} paid: you received {_eur(cents)}",
                         f"For {whose}.{extra}", rcv["id"]))
    if seller not in got:
        out.append(_note(e, "seller", seller, "settlement.paid_in_full", f"Invoice {inv['number']} paid in full",
                         f"{_name(buyer)} paid invoice {inv['number']} on its due date. You were paid for it "
                         "earlier, so nothing more comes to you.", rcv["id"]))
    # Everyone else who sold a piece of this e-cheque to the bank (e.g. a supplier paid with a piece that
    # it then sold): the same "nothing more comes to you", about its own piece only.
    sold = {q["holder_id"] for q in store.quotes.values()
            if q["receivable_id"] == rcv["id"] and q["status"] == "FUNDED"}
    for holder in sorted(sold - set(got) - {seller, buyer}):
        if _is_bank(holder):
            continue
        out.append(_note(e, f"sold-{holder}", holder, "settlement.paid_in_full",
                         f"{_name(buyer)} paid the e-cheque due {_day(rcv['due_date'])}",
                         f"{_name(buyer)} paid on the due date. You were paid early for your piece, so nothing "
                         "more comes to you.", rcv["id"]))
    to = "each holder of the e-cheque directly" if p.get("direct") else BANK
    out.append(_note(e, "buyer", buyer, "settlement.receipt", f"Receipt: you paid {_eur(p.get('amount_cents', 0))}",
                     f"Invoice {inv['number']} from {_name(seller)} is paid in full. Paid to {to} on "
                     f"{_day(p.get('paid_on') or e.get('at'))}" + (f" (Bank of Cyprus ref {ref})." if ref else "."),
                     rcv["id"]))
    return out


def _still_owed(rcv: dict) -> dict[str, int]:
    owed: dict[str, int] = {}
    for x in store.positions.values():
        if x["receivable_id"] == rcv["id"] and x["status"] == "ACTIVE" and not _is_bank(x["holder"]):
            owed[x["holder"]] = owed.get(x["holder"], 0) + x["amount_cents"]
    return owed


def _for_late(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    rcv, inv = _rcv_inv(p.get("receivable_id"))
    if not (rcv and inv):
        return []
    out = [_note(e, "buyer", inv["buyer_id"], "late.allowed", f"You may pay invoice {inv['number']} late",
                 f"{BANK} allows you to pay {_eur(rcv['face_cents'])} for invoice {inv['number']} late, in full, "
                 "once. Please pay it now.", rcv["id"])]
    for holder, cents in _still_owed(rcv).items():
        if holder != inv["buyer_id"]:
            out.append(_note(e, f"holder-{holder}", holder, "late.allowed",
                             f"{_name(inv['buyer_id'])} may pay late",
                             f"The bank gave {_name(inv['buyer_id'])} more time to pay. Your {_eur(cents)} is paid "
                             "when it pays.", rcv["id"]))
    return out


def _for_default(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    rcv, inv = _rcv_inv(p.get("receivable_id"))
    if not (rcv and inv):
        return []
    buyer = inv["buyer_id"]
    out = [_note(e, "buyer", buyer, "not_paid", f"Invoice {inv['number']} marked as not paid",
                 f"{_eur(rcv['face_cents'])} was due on {_day(rcv['due_date'])} and was not paid. You can no longer "
                 f"get new invoices paid early through {BANK}. Contact the bank to pay it.", rcv["id"])]
    for holder, cents in _still_owed(rcv).items():
        if holder != buyer:
            out.append(_note(e, f"holder-{holder}", holder, "not_paid", f"{_name(buyer)} did not pay",
                             f"{_name(buyer)} did not pay the e-cheque due {_day(rcv['due_date'])}. Your "
                             f"{_eur(cents)} is still owed to you by {_name(buyer)}.", rcv["id"]))
    return out


BUILDERS = {
    "funding.confirmed": _for_funding,
    "funding.declined": _for_funding_declined,
    "assignment.proposed": _for_offer,
    "claim.assigned": _for_offer,
    "assignment.declined": _for_offer,
    "settlement.done": _for_settlement,
    "settlement.failed": _for_failed_payment,
    "assignment.expired": _for_expired_offer,
    "settlement.late_allowed": _for_late,
    "receivable.defaulted": _for_default,
}




def _names_and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _for_clearing(e: dict) -> list[dict]:
    """A debt circle was cleared: tell every company in it what changed on its own bills, naming only its
    direct counterparties (the company it owes and the company that owes it), never the rest of the circle."""
    p = e.get("payload") or {}
    bills = p.get("bills") or []
    auto = p.get("by") == "payoto-auto"
    out = []
    for org in sorted({o for b in bills for o in (b.get("debtor_id"), b.get("creditor_id")) if o}):
        mine = [b for b in bills if org in (b.get("debtor_id"), b.get("creditor_id"))]
        owe = sum(b.get("cleared_cents", 0) for b in mine if b.get("debtor_id") == org)
        owed = sum(b.get("cleared_cents", 0) for b in mine if b.get("creditor_id") == org)
        near = []
        for b in mine:
            other = b["creditor_id"] if b.get("debtor_id") == org else b.get("debtor_id")
            if other and other != org and _name(other) not in near:
                near.append(_name(other))
        cents = owe or owed
        out.append(_note(e, f"circle-{org}", org, "clearing.done",
                         f"{'PAYOTO cleared' if auto else 'Cleared'} {_eur(cents)} of your bills in a debt circle",
                         f"Your bills with {_names_and(near)} were cleared in a debt circle: {_eur(cents)} less "
                         "owed, no cash moved." if near else
                         f"Your bills were cleared in a debt circle: {_eur(cents)} less owed, no cash moved."))
    return out


def _for_invoice(e: dict) -> list[dict]:
    """An invoice was sent (tell the buyer) or approved (tell the seller)."""
    p = e.get("payload") or {}
    inv = store.invoices.get(p.get("invoice_id") or "")
    if not inv:
        return []
    base = {"seq": e["seq"], "at": e.get("at"), "invoice_id": inv["id"]}
    invoice_label = "demo invoice" if inv.get("demo_only") else "invoice"
    if e["type"] == "invoice.issued":
        if inv["status"] != "ISSUED":  # already answered: no "approve it" ask
            return [{**base, "kind": "invoice.issued", "id": f"{e['seq']}-inv-in", "org_id": inv["buyer_id"],
                     "title": f"You approved {invoice_label} {inv['number']} from {_name(inv['seller_id'])}: "
                              f"{_eur(inv['amount_cents'])}",
                     "text": f"Due {_day(inv['due_date'])}. Nothing more to do."}]
        return [{**base, "kind": "invoice.issued", "id": f"{e['seq']}-inv-in", "org_id": inv["buyer_id"],
                 "title": f"New {invoice_label} from {_name(inv['seller_id'])}: {_eur(inv['amount_cents'])}",
                 "text": f"Invoice {inv['number']}, due {_day(inv['due_date'])}. Approve it on your home screen."}]
    return [{**base, "kind": "invoice.approved", "id": f"{e['seq']}-inv-ok", "org_id": inv["seller_id"],
             "title": f"{_name(inv['buyer_id'])} approved your {_eur(inv['amount_cents'])} {invoice_label}",
             "text": f"Invoice {inv['number']} is now an e-cheque, due {_day(inv['due_date'])}."}]


BUILDERS["clearing.done"] = _for_clearing
for _t in ("invoice.issued", "invoice.approved", "invoice.approved_outside_programme"):
    BUILDERS[_t] = _for_invoice


def for_org(org_id: str) -> list[dict]:
    """This company's notifications, newest first."""
    mine = []
    for e in store.events:
        build = BUILDERS.get(e.get("type"))
        if build:
            mine += [n for n in build(e) if n["org_id"] == org_id]
    return sorted(mine, key=lambda n: (n["seq"], n["id"]), reverse=True)
