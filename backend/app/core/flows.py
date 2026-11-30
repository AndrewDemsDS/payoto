"""Money movements, for the "Replay the money" animation on the supply chain map.

Built from the saved events, oldest first:
  funding.confirmed  bank -> holder           what the bank paid early (proceeds)
  claim.assigned     holder -> receiver       a piece of an e-cheque passed on to pay a bill
  settlement.done    buyer -> bank            the buyer pays once (the bank splits it)
                     buyer -> each holder     when there is no bank (direct payment)
  clearing.done      no coin, a caption       debt cancelled in a circle, no cash
The bank sees every movement; a company only those it is part of.
"""
from app.core.store import store

BANK = "bank"


def _eur(cents: int) -> str:
    return f"€{cents / 100:,.2f}"


def _name(org_id: str) -> str:
    return store.orgs.get(org_id, {}).get("name", org_id)


def _flow(e: dict, kind: str, src, dst, cents: int, caption: str) -> dict:
    return {"seq": e["seq"], "kind": kind, "from_id": src, "to_id": dst, "amount_cents": cents, "caption": caption}


def _from_event(e: dict) -> list[dict]:
    p = e.get("payload") or {}
    t = e.get("type")
    if t == "funding.confirmed":
        cents = p.get("proceeds_cents", 0)
        return [_flow(e, "bank_paid", BANK, p.get("holder_id"), cents,
                      f"Bank of Cyprus pays {_name(p.get('holder_id'))} {_eur(cents)} today")]
    if t == "claim.assigned":
        cents = p.get("amount_cents", 0)
        return [_flow(e, "piece", p.get("from_id"), p.get("to_id"), cents,
                      f"{_name(p.get('from_id'))} pays {_name(p.get('to_id'))} with a {_eur(cents)} piece of the e-cheque")]
    if t == "settlement.done" and not p.get("demo_only"):
        rcv = store.receivables.get(p.get("receivable_id") or "") or {}
        buyer = rcv.get("buyer_id")
        if not buyer:
            return []
        if p.get("direct"):
            return [_flow(e, "buyer_paid", buyer, a["holder_id"], a["amount_cents"],
                          f"{_name(buyer)} pays {_name(a['holder_id'])} {_eur(a['amount_cents'])} directly")
                    for a in p.get("allocations") or []]
        cents = p.get("amount_cents", 0)
        return [_flow(e, "buyer_paid", buyer, BANK, cents,
                      f"{_name(buyer)} pays {_eur(cents)} once; Bank of Cyprus splits it")]
    if t == "clearing.done":
        cents = p.get("amount_cents", 0) * len(p.get("bills") or [])
        f = _flow(e, "cleared", None, None, cents, f"{_eur(cents)} of debt cancelled in a circle, no cash moved")
        f["names"] = list(p.get("names") or [])
        return [f]
    return []


def for_viewer(viewer: str) -> list[dict]:
    out = [f for e in store.events for f in _from_event(e)]
    if store.orgs.get(viewer, {}).get("kind") == "bank":
        return out
    me = _name(viewer)
    return [f for f in out if viewer in (f["from_id"], f["to_id"]) or (f["kind"] == "cleared" and me in f.get("names", []))]
