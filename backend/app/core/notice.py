"""Notice of assignment: a one-page PDF attached to the invoice in Jinius when the bank buys a piece of it.

The Jinius integration API has no invoice comments, but it does take supporting files on an invoice (as
the seller). So the change of who is owed shows up inside Jinius itself, as the document a buyer normally
gets when an invoice is assigned to a bank. Plain PDF, built here with no library (Helvetica, A4).
"""
from datetime import date

from app.core.store import store


def _eur(cents: int) -> str:
    return f"EUR {cents / 100:,.2f}"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d.strftime('%B %Y')}"


def _name(org_id: str) -> str:
    return store.orgs.get(org_id, {}).get("name", org_id)


def lines_for(q: dict) -> list[str]:
    rcv = store.receivables[q["receivable_id"]]
    inv = store.invoices[rcv["invoice_id"]]
    ref = (q.get("payout") or {}).get("ref") or "-"
    return [
        "Notice of assignment",
        "",
        f"Invoice {inv['number']} from {_name(inv['seller_id'])} to {_name(inv['buyer_id'])}",
        f"Invoice amount: {_eur(inv['amount_cents'])}    Due date: {_day(rcv['due_date'])}",
        "",
        f"{_name(q['holder_id'])} has been paid early by Bank of Cyprus for {_eur(q['face_cents'])} of this invoice.",
        f"Bank of Cyprus now holds {_eur(q['face_cents'])} of it.",
        "",
        f"What {_name(inv['buyer_id'])} does: nothing changes. Pay the full {_eur(rcv['face_cents'] if rcv['face_cents'] else inv['amount_cents'])}",
        f"once, on {_day(rcv['due_date'])}, through Bank of Cyprus. The bank splits it between the holders.",
        "",
        f"Bank of Cyprus payment reference: {ref}",
        f"PAYOTO reference: {q['id']}    Date: {_day(store.today().isoformat())}",
        "",
        "Sent by PAYOTO, a feature inside Jinius. Sandbox / demo document.",
    ]


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf(lines: list[str], font: str = "Helvetica", size: float = 11, leading: float = 17) -> bytes:
    """A one-page A4 PDF with these lines (the first one as a title, in Helvetica).

    font is the body font: Helvetica, or Courier when columns must line up."""
    ops = ["BT", "/F2 20 Tf", "56 770 Td", f"({_esc(lines[0])}) Tj", f"/F1 {size:g} Tf", "0 -34 Td"]
    for ln in lines[1:]:
        ops += [f"({_esc(ln)}) Tj", f"0 -{leading:g} Td"]
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R /F2 6 0 R >> >> /Contents 5 0 R >>",
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>".encode(),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def build(q: dict) -> tuple[str, bytes]:
    """(file name, PDF bytes) for a funded quote."""
    return f"notice-of-assignment-{q['id']}.pdf", pdf(lines_for(q))
