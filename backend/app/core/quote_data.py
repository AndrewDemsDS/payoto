"""Translate current API evidence into the existing core quote contract."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from app.adapters import boc, jinius
from app.contracts import PaymentRecord
from app.shared.errors import AppError, invalid


def cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def require_unpaid_invoice(invoice: dict) -> None:
    if invoice.get("paid_externally"):
        raise invalid("PAID_EXTERNALLY", "Reconcile the external Jinius payment before continuing")
    if jinius.mode() == "mock":
        return
    document = jinius.get_invoice(invoice["external_ref"], invoice["buyer_id"])
    payments = document.get("payments") or []
    if document.get("status") != "Approved" or any(
        p.get("status") in {"Completed", "PendingApproval"} for p in payments
    ):
        raise invalid("JINIUS_INVOICE_NOT_FINANCEABLE", "Jinius must show an approved invoice without payments")
    if (document.get("currency") != "EUR"
            or cents(document.get("totalAmount") or 0) != invoice["amount_cents"]
            or (document.get("dueDate") or "")[:10] != invoice["due_date"]
            or document.get("documents")):
        raise invalid("JINIUS_INVOICE_CHANGED", "Reconcile the invoice terms or linked documents before continuing")


def paid_history(buyer: str, as_of: date) -> list[PaymentRecord]:
    records = []
    seen = set()
    for page in range(1, 101):
        result = jinius.list_invoices(buyer, "payable", status="Paid", page=page)
        for invoice in result.get("documents") or []:
            invoice_id = invoice["id"]
            if invoice_id in seen:
                raise ValueError("Jinius repeated an invoice across pages")
            seen.add(invoice_id)
            if invoice.get("status") != "Paid" or invoice.get("currency") != "EUR" or invoice.get("documents"):
                continue
            payments = [p for p in invoice.get("payments") or [] if p.get("status") == "Completed"]
            payment_ids = {p.get("id") for p in payments}
            if (not payments or None in payment_ids or len(payment_ids) != len(payments)
                    or any(p.get("currency") != "EUR" or not p.get("invoicePaymentDate") for p in payments)):
                continue
            amount = cents(invoice["totalAmount"])
            if amount <= 0 or sum(cents(p["amount"]) for p in payments) != amount:
                continue
            paid = max(date.fromisoformat(p["invoicePaymentDate"][:10]) for p in payments)
            if paid <= as_of:
                due = date.fromisoformat(invoice["dueDate"][:10])
                records.append(PaymentRecord(amount_cents=amount, days_late=max(0, (paid - due).days),
                                             known_before_assessment=max(due, paid) < as_of))
        paging = result["pageResponse"]
        if paging["currentPage"] != page:
            raise ValueError("Jinius returned the wrong invoice page")
        if page >= paging["totalPages"]:
            if len(seen) != paging["totalItems"]:
                raise ValueError("Jinius returned an incomplete payment history")
            return records
    raise ValueError("Jinius payment history exceeded the page limit")


def evidence(buyer: str, as_of: date, demo_history: list) -> tuple[list[PaymentRecord], dict]:
    report = {"as_of": as_of.isoformat(), "history_source": "demo", "bank_source": "mock"}
    if jinius.mode() == "mock":
        records = [PaymentRecord(**row) for row in demo_history]
    else:
        report["history_source"] = "jinius"
        try:
            records = paid_history(buyer, as_of)
        except (AppError, ArithmeticError, KeyError, TypeError, ValueError):
            records = []
            report["history_error"] = "JINIUS_HISTORY_UNAVAILABLE"
    count_key = "invoices" if report["history_source"] == "jinius" else "fixture_payments"
    report[f"completed_{count_key}"] = len(records)
    report[f"late_{count_key}"] = sum(item.days_late > 0 for item in records)
    if boc.mode() != "mock":
        report["bank_source"] = "boc"
        try:
            boc.balance_cents(buyer)
            report["balance_verified"] = True
        except (AppError, ArithmeticError, KeyError, TypeError, ValueError):
            report["bank_error"] = "BOC_BALANCE_UNAVAILABLE"
    return records, report
