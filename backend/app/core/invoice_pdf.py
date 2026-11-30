"""The invoice itself as a one-page A4 PDF: seller, buyer, dates, lines, net, VAT and total.

Built on demand from the stored invoice with the small writer in notice.py (no PDF library), so the
file a buyer downloads is the same one attached to the invoice in Jinius.
"""
from app.adapters import jinius
from app.core import notice
from app.core.invoice_lines import legacy_line
from app.core.store import store

DESC_WIDTH = 34


def _eur(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def _party(org_id: str) -> str:
    name = store.orgs.get(org_id, {}).get("name", org_id)
    ids = jinius.COMPANIES.get(org_id)
    return f"{name}  (Reg. {ids[1]}, VAT {ids[2]})" if ids else name


def _qty(q) -> str:
    return f"{q:g}" if isinstance(q, float) else str(q)


def lines_for(inv: dict) -> list[str]:
    rows = inv.get("lines") or [legacy_line(inv["amount_cents"])]
    net = inv.get("net_cents", inv["amount_cents"])
    vat = inv.get("vat_cents", 0)
    issued = inv.get("issue_date") or "-"
    out = [
        f"Invoice {inv['number']}",
        f"Seller:  {_party(inv['seller_id'])}",
        f"Buyer:   {_party(inv['buyer_id'])}",
        f"Issued:  {issued}    Due: {inv['due_date']}",
        "PAYOTO demo invoice - simulated payment only" if inv.get("demo_only") else f"Jinius reference: {inv.get('external_ref') or '-'}",
        "",
        f"{'Description':<{DESC_WIDTH}} {'Qty':>9} {'Unit':<8} {'Price':>11} {'VAT':>5} {'Net EUR':>12}",
        "-" * 84,
    ]
    for ln in rows:
        desc = ln["description"] if len(ln["description"]) <= DESC_WIDTH else ln["description"][:DESC_WIDTH - 3] + "..."
        vat_label = ln["vat"] + "%" if ln["vat"].isdigit() else ("Ex." if ln["vat"] == "Exempted" else "-")
        out.append(f"{desc:<{DESC_WIDTH}} {_qty(ln['quantity']):>9} {ln['unit']:<8} "
                   f"{_eur(ln['unit_price_cents']):>11} {vat_label:>5} {_eur(ln['line_net_cents']):>12}")
    out += [
        "-" * 84,
        f"{'Net':>70} {_eur(net):>13}",
        f"{'VAT':>70} {_eur(vat):>13}",
        f"{'Total due (EUR)':>70} {_eur(inv['amount_cents']):>13}",
        "",
        "Practice invoice. No funds are due." if inv.get("demo_only") else
        "Pay the total by the due date. Sent through PAYOTO, a feature inside Jinius.",
        "Sandbox / demo document.",
    ]
    return out


def build(inv: dict) -> tuple[str, bytes]:
    """(file name, PDF bytes) for an invoice."""
    text = lines_for(inv)
    leading = min(13, 720 / max(1, len(text)))  # 50 lines still fit on the page
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in inv["number"])[:80]
    return f"invoice-{safe}.pdf", notice.pdf(text, font="Courier", size=min(9, leading - 1), leading=leading)
