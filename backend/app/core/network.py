"""The supply chain map: who owes whom, which e-cheques exist, who holds which piece.

Each caller gets only its own slice; the bank gets everything. Privacy is decided here, on the server.
"""
from datetime import date

from app.core.store import store
from app.programme.service import seen_by, trust


def _status(rcv: dict, today: date) -> str:
    if rcv["status"] == "DEFAULTED":
        return "not_paid"
    if rcv["status"] == "SETTLED":
        return "paid"
    return "overdue" if today > date.fromisoformat(rcv["due_date"]) else "open"


def _edge(inv: dict, rcv: dict, today: date) -> dict:
    holders = [{"holder_id": p["holder"], "amount_cents": p["amount_cents"]}
               for p in store.positions.values()
               if p["receivable_id"] == rcv["id"] and p["status"] == "ACTIVE" and p["amount_cents"] > 0]
    pieces = sum(a["amount_cents"] for a in store.assignments.values()
                 if a.get("pays_invoice_id") == inv["id"] and a["status"] == "ACCEPTED")
    return {
        "invoice_id": inv["id"], "number": inv["number"],
        "debtor_id": inv["buyer_id"], "creditor_id": inv["seller_id"],
        "face_cents": inv["amount_cents"],
        "open_cents": rcv["face_cents"] if rcv["status"] in ("OPEN", "DEFAULTED") else 0,
        "due_date": rcv["due_date"], "status": _status(rcv, today),
        "bank_backed": rcv["bank_backed"], "holders": holders,
        "cleared_cents": inv.get("cleared_cents", 0), "paid_with_pieces_cents": pieces,
        "jinius_ref": inv.get("external_ref"),
    }


def _totals(org_id: str, edges: list[dict]) -> dict:
    return {
        "owes_cents": sum(e["open_cents"] for e in edges if e["debtor_id"] == org_id),
        # still to be paid to this org on e-cheques it wrote: its active parts only
        "owed_cents": sum(h["amount_cents"] for e in edges if e["creditor_id"] == org_id
                          for h in e["holders"] if h["holder_id"] == org_id),
        "holds_cents": sum(h["amount_cents"] for e in edges for h in e["holders"] if h["holder_id"] == org_id),
    }


def build(viewer: str) -> dict:
    today = store.today()
    is_bank = store.orgs[viewer]["kind"] == "bank"
    edges = []
    for inv in store.invoices.values():
        if inv.get("demo_only"):
            continue
        rcv = store.receivables.get(inv.get("receivable_id"))
        if not rcv:
            continue
        edge = _edge(inv, rcv, today)
        if not is_bank:
            # Who holds which piece is the bank's to know: a company sees only its own piece.
            mine = [h for h in edge["holders"] if h["holder_id"] == viewer]
            if viewer in (edge["debtor_id"], edge["creditor_id"]):
                edge["holders"] = mine
                edge["role"] = "debtor" if viewer == edge["debtor_id"] else "creditor"
            elif mine:
                # Holder only: its piece (amount, buyer, due date), not the seller's invoice.
                own = sum(h["amount_cents"] for h in mine)
                edge.update(holders=mine, number=None, face_cents=own,
                            open_cents=own if edge["open_cents"] else 0, cleared_cents=0,
                            paid_with_pieces_cents=0, jinius_ref=None, role="holder")
            else:
                continue
        edges.append(edge)
    edges.sort(key=lambda e: (e["due_date"], e["invoice_id"]))

    ids = set(store.orgs) if is_bank else {viewer} | {i for e in edges for i in (e["debtor_id"], e["creditor_id"])}
    nodes = []
    for org_id in ids:
        org = store.orgs[org_id]
        # Programme status is the bank's (and the buyer's own) to know: see programme.service.seen_by.
        node = {"org_id": org_id, "name": org["name"], "kind": org["kind"], **seen_by(org_id, viewer)}
        if org_id == viewer and not is_bank and org["kind"] == "buyer":
            # A buyer may see its own agreed rate (its own deal), never the bank's grade.
            node["rate_bps"] = trust(org_id, for_bank=True)["rate_bps"]
        if is_bank or org_id == viewer:
            node["totals"] = _totals(org_id, edges)
        nodes.append(node)
    nodes.sort(key=lambda n: (n["org_id"] != viewer, n["name"]))

    if is_bank:
        totals = {
            "open_debt_cents": sum(e["open_cents"] for e in edges),
            "paid_early_cents": sum(q["proceeds_cents"] for q in store.quotes.values() if q["status"] == "FUNDED"),
            "cleared_cents": sum(e["cleared_cents"] for e in edges),
        }
    else:
        totals = _totals(viewer, edges)
    from app.core import flows
    return {"viewer": viewer, "nodes": nodes, "edges": edges, "totals": totals,
            "flows": flows.for_viewer(viewer)}
