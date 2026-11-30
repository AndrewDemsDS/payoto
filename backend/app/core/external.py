"""Changes that happened in Jinius first, applied to the ledger.

The sync in app/integrations calls these. They live in the core because only the core
changes invoice state. Each one is safe to call twice: a repeat returns None and changes nothing.
"""
from app.adapters import jinius
from app.core import service
from app.core.store import store

# Jinius status -> local invoice status, for an invoice that was never approved.
CLOSED = {"Rejected": "REJECTED", "Voided": "VOIDED"}


def find_by_external_ref(external_ref: str) -> dict | None:
    for inv in store.invoices.values():
        if inv["external_ref"] == external_ref:
            return inv
    return None


def approve_from_jinius(invoice_id: str) -> dict | None:
    """The buyer approved in the Jinius portal. Approve here too, without calling Jinius again."""
    inv = store.invoices[invoice_id]
    if inv["status"] != "ISSUED":
        return None
    with jinius.local_only():
        inv = service.approve_invoice(inv["buyer_id"], invoice_id)
    store.emit("jinius.approved_externally", invoice_id=invoice_id, receivable_id=inv["receivable_id"])
    return inv


def close_from_jinius(invoice_id: str, jinius_status: str) -> dict | None:
    """Rejected by the buyer or voided by the supplier in Jinius. Only a waiting invoice can close."""
    inv = store.invoices[invoice_id]
    new_status = CLOSED[jinius_status]
    if inv["status"] == new_status:
        return None
    if inv["status"] != "ISSUED":
        # Approved here already: pieces may be funded or passed on, so never close it silently.
        store.emit("jinius.conflict", invoice_id=invoice_id, local_status=inv["status"],
                   jinius_status=jinius_status)
        return None
    inv["status"] = new_status
    store.emit(f"invoice.{new_status.lower()}", invoice_id=invoice_id, source="jinius")
    return inv


def paid_in_jinius(invoice_id: str) -> dict | None:
    """Paid in Jinius while the receivable is still open here. Recorded only: no ledger money moves."""
    inv = store.invoices[invoice_id]
    rcv = store.receivables.get(inv["receivable_id"] or "")
    if not rcv or rcv["status"] != "OPEN" or inv.get("paid_externally"):
        return None
    inv["paid_externally"] = True
    store.emit("jinius.paid_externally", invoice_id=invoice_id, receivable_id=rcv["id"],
               face_cents=rcv["face_cents"])
    return inv
