"""Jinius adapter. Talks to the Jinius ERP API, or fakes it.

JINIUS_MODE=mock (default) returns made-up references and calls nothing.
JINIUS_MODE=sandbox calls the ERP API with each company's own client id and
secret, read from the environment (see backend/README.md). Never put a
login or secret in this file.

ERP API facts, tested 27 Nov:
- Token: POST {base}/oauth/token, client credentials, one client per company.
- Create: POST {base}/v3/invoices as the supplier. Returns the invoice id.
- Approve: POST {base}/v3/invoices/{id}/approve as the buyer.
- Each party needs two identifiers: company registration number and VAT number.
- Amounts are euros with decimals. The core uses cents, so convert here only.
- documentNumber must be new every time.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from decimal import Decimal

from app.shared.errors import AppError
from app.shared import outbound

# Core org id -> (env prefix for the client, registration number, VAT number)
COMPANIES = {
    "biz_market": ("MARKET", "HE900001", "CY90000001A"),
    "biz_bakery": ("BAKERY", "HE900002", "CY90000002A"),
    "biz_mill": ("MILL", "HE731903", "47731903M"),
    "biz_city": ("CITY", "HE731904", "47731904M"),
}

_tokens: dict[str, tuple[str, float]] = {}

# True while the core applies a change that already happened in Jinius (see local_only).
_local_only: ContextVar[bool] = ContextVar("jinius_local_only", default=False)


def _utc_today() -> str:
    """Jinius validates dates in UTC, so near midnight the local date can be a day ahead."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).date().isoformat()


def mode() -> str:
    return os.environ.get("JINIUS_MODE", "mock")


def configured(org_id: str) -> bool:
    """True when this company has a Jinius client id and secret in the environment."""
    if org_id not in COMPANIES:
        return False
    prefix = COMPANIES[org_id][0]
    return bool(os.environ.get(f"JINIUS_{prefix}_CLIENT_ID") and os.environ.get(f"JINIUS_{prefix}_CLIENT_SECRET"))


@contextmanager
def local_only():
    """Skip the Jinius write calls inside this block. Used when the change came from Jinius."""
    token = _local_only.set(True)
    try:
        yield
    finally:
        _local_only.reset(token)


def _base() -> str:
    return os.environ.get("JINIUS_ERP_BASE", "https://api.integration.platform.cy").rstrip("/")


def _external_error(message: str) -> AppError:
    return outbound.error(message)


def _org_name(org_id: str) -> str:
    """Company name for error messages the dashboard shows as they are."""
    from app.core.store import ORGS
    return ORGS.get(org_id, {}).get("name", org_id)


def _company(org_id: str) -> tuple[str, str, str]:
    if org_id not in COMPANIES:
        raise _external_error(f"Jinius is not set up for {_org_name(org_id)}: "
                              f"{org_id} has no Jinius company in the sandbox")
    return COMPANIES[org_id]


def _token(org_id: str) -> str:
    cached = _tokens.get(org_id)
    if cached and cached[1] > time.time() + 20:
        return cached[0]
    prefix = _company(org_id)[0]
    cid = os.environ.get(f"JINIUS_{prefix}_CLIENT_ID")
    secret = os.environ.get(f"JINIUS_{prefix}_CLIENT_SECRET")
    if not cid or not secret:
        raise _external_error(f"Jinius is not set up for {_org_name(org_id)}: "
                              f"no client configured (JINIUS_{prefix}_CLIENT_ID)")
    body = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": cid, "client_secret": secret}).encode()
    data = _send("POST", "/oauth/token", body=body, content_type="application/x-www-form-urlencoded")
    if not isinstance(data, dict) or not data.get("access_token"):
        raise _external_error(f"Jinius login for {_org_name(org_id)} returned no access token")
    _tokens[org_id] = (data["access_token"], time.time() + int(data.get("expires_in", 300)))
    return data["access_token"]


def _send(method: str, path: str, token: str | None = None, body: bytes | None = None,
          content_type: str = "application/json") -> dict:
    headers = {"Accept": "application/json", "Content-Type": content_type}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(_base() + path, data=body, method=method, headers=headers)
    return outbound.parse(outbound.fetch(req, 20, "Jinius"), "Jinius")


def _euros(cents: int) -> float:
    return float(Decimal(cents) / 100)


def _line_items(lines: list[dict]) -> list[dict]:
    """Priced core lines (see app.core.invoice_lines) as Jinius LineItems. Jinius wants lineTotal as the
    line's total payable, VAT included (checked against the sandbox: a net lineTotal on a VAT line is
    refused with "Invalid line item total value")."""
    from app.core.invoice_lines import JINIUS_TAX
    return [{"code": ln["code"], "description": ln["description"], "quantity": ln["quantity"],
             "unit": ln["unit"], "price": _euros(ln["unit_price_cents"]), "discountPercentage": 0, "discount": 0,
             "taxPercentage": JINIUS_TAX[ln["vat"]], "taxAmount": _euros(ln["line_vat_cents"]),
             "lineTotal": _euros(ln["line_net_cents"] + ln["line_vat_cents"])} for ln in lines]


def invoice_payload(number: str, seller_id: str, buyer_id: str, amount_cents: int, due_date: str,
                    description: str = "", lines: list[dict] | None = None) -> dict:
    """The POST /v3/invoices body. Without lines: one line for the whole amount, no VAT."""
    _, seller_reg, seller_vat = _company(seller_id)
    _, buyer_reg, buyer_vat = _company(buyer_id)
    euros = _euros(amount_cents)
    payload = {
        "documentNumber": number,
        "issueDate": _utc_today(),
        "dueDate": due_date,
        "description": description or f"PAYOTO invoice {number}",
        "issuerVatNumber": seller_vat,
        "issuerCompanyRegistrationNumber": seller_reg,
        "recipientVatNumber": buyer_vat,
        "recipientCompanyRegistrationNumber": buyer_reg,
        "lineItems": [{
            "code": "GOODS", "description": description or "Delivered goods", "quantity": 1,
            "unit": "Pieces", "price": euros, "discountPercentage": 0, "discount": 0,
            "taxPercentage": "None", "taxAmount": 0, "lineTotal": euros,
        }],
        "net": euros, "vatAmount": 0, "totalAmount": euros, "discount": 0, "initial": euros,
    }
    if lines:
        net = sum(ln["line_net_cents"] for ln in lines)
        vat = sum(ln["line_vat_cents"] for ln in lines)
        if net + vat != amount_cents:
            raise ValueError("Invoice lines do not add up to the amount")
        payload.update(lineItems=_line_items(lines), net=_euros(net), vatAmount=_euros(vat),
                       totalAmount=euros, initial=_euros(net))
    return payload


def submit_invoice(number: str, seller_id: str, buyer_id: str, amount_cents: int, due_date: str,
                   description: str = "", lines: list[dict] | None = None) -> str:
    """Creates the invoice in Jinius as the seller. Returns the Jinius invoice id.

    lines: priced lines from app.core.invoice_lines.price(); left out, one line for the amount."""
    if mode() == "mock":
        return f"mock-{uuid.uuid4().hex[:12]}"
    payload = invoice_payload(number, seller_id, buyer_id, amount_cents, due_date, description, lines)
    try:
        data = _send("POST", "/v3/invoices", _token(seller_id), json.dumps(payload).encode())
    except AppError as e:
        if _already_exists(e):
            raise duplicate_number(seller_id, number) from None
        raise
    ref = data.get("id") or data.get("invoiceId") if isinstance(data, dict) else None
    if not ref:
        import logging
        logging.getLogger("payoto.jinius").warning("Jinius create returned no invoice id: %s", str(data)[:300])
        raise _external_error("Jinius did not confirm the new invoice. Check it in Jinius before trying again.")
    return ref


def _already_exists(e: AppError) -> bool:
    """Jinius answers 409 (AlreadyExists) when this company already used the document number."""
    detail = (getattr(e, "upstream_detail", "") or "").casefold()
    return getattr(e, "upstream_status", None) == 409 or "alreadyexists" in detail.replace(" ", "")


def duplicate_number(seller_id: str, number: str) -> AppError:
    """The same 409 DUPLICATE_NUMBER the app gives for a number it knows, for one only Jinius knows (an
    invoice sent before a demo reset, say). The suggestion skips numbers used in the app and this one."""
    from app.core import service
    suggested = service.suggest_number(seller_id, number)
    return AppError(409, "DUPLICATE_NUMBER", f"You already issued an invoice numbered {number} in Jinius. "
                                             "Use a new number", {"suggested_number": suggested})


def approve_invoice(external_ref: str, buyer_id: str) -> None:
    """Approves the invoice in Jinius as the buyer."""
    if mode() == "mock" or _local_only.get():
        return
    _send("POST", f"/v3/invoices/{external_ref}/approve", _token(buyer_id), b"")


# ---- more ERP calls, found and tested 27 Nov --------------------------------

def get_invoice(external_ref: str, org_id: str) -> dict:
    """One invoice with its status, payments and supporting file ids."""
    if mode() == "mock":
        return {"id": external_ref, "status": "Approved", "payments": [], "supportingFilesIds": []}
    return _send("GET", f"/v3/invoices/{external_ref}", _token(org_id))


def list_invoices(org_id: str, side: str, status: str | None = None, page: int = 1) -> dict:
    """side='receivable' (as supplier) or 'payable' (as buyer). Filter by status, e.g. Paid."""
    if mode() == "mock":
        return {"documents": [], "pageResponse": {"currentPage": 1, "totalPages": 1, "totalItems": 0}}
    query = urllib.parse.urlencode({k: v for k, v in {"page": page, "status": status}.items() if v})
    return _send("GET", f"/v3/invoices/{side}?{query}", _token(org_id))


def attach_file(external_ref: str, seller_id: str, filename: str, content: bytes,
                mime: str = "application/pdf") -> str:
    """Adds a supporting file (e.g. the NFC delivery record) as the seller. Returns the file id.

    Allowed types: application/pdf, text/csv, image/jpeg, image/png and Excel (.xlsx).
    """
    if mode() == "mock":
        return f"mock-file-{uuid.uuid4().hex[:8]}"
    return _upload(f"/v3/invoices/{external_ref}/supportingfiles", seller_id, filename, content, mime)


def attach_pdf(external_ref: str, seller_id: str, filename: str, content: bytes) -> str:
    """Attaches the invoice PDF itself as the seller (POST /v3/invoices/{id}/attachPdf).
    The invoice status does not change. Returns the file id when Jinius sends one."""
    if mode() == "mock":
        return f"mock-pdf-{uuid.uuid4().hex[:8]}"
    return _upload(f"/v3/invoices/{external_ref}/attachPdf", seller_id, filename, content, "application/pdf")


def _upload(path: str, seller_id: str, filename: str, content: bytes, mime: str) -> str:
    """One multipart field named file, as both upload calls expect."""
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    data = _send("POST", path, _token(seller_id), body, content_type=f"multipart/form-data; boundary={boundary}")
    return (data or {}).get("fileId", "") if isinstance(data, dict) else ""


def mark_paid(external_ref: str, buyer_id: str, amount_cents: int, reference: str | None = None,
              comments: str = "Paid through Bank of Cyprus (PAYOTO settlement)", resume: bool = False) -> str:
    """Buyer records a manual payment. Returns the Jinius payment id (pending the seller's accept).

    reference: the bank's payment reference, stored as the Jinius payment's referenceNumber so the
    invoice in Jinius points to the same payment as the Bank of Cyprus record.
    """
    if mode() == "mock":
        return f"mock-pay-{uuid.uuid4().hex[:8]}"
    def matching_payment():
        payments = get_invoice(external_ref, buyer_id).get("payments") or []
        matches = [p for p in payments if p.get("referenceNumber") == str(reference)[:50]]
        if len(matches) > 1:
            raise _external_error("Multiple Jinius payments carry this bank reference")
        if not matches:
            return None
        payment = matches[0]
        if (payment.get("currency") != "EUR"
                or Decimal(str(payment.get("amount"))) != Decimal(amount_cents) / 100  # exact, so cents match
                or payment.get("status") not in {"Completed", "PendingApproval"}
                or not payment.get("id")):
            raise _external_error("Jinius payment does not match the confirmed bank settlement")
        return "" if payment["status"] == "Completed" else payment["id"]

    body = {"paymentAmount": _euros(amount_cents)}
    # Everything before the "mark as paid" request: if it fails, nothing was recorded in Jinius,
    # so the caller may safely start again.
    try:
        if reference:
            existing = matching_payment()
            if existing is not None:
                return existing
            # resume: an earlier "mark as paid" may have timed out. The payment was looked up above by the
            # bank reference and is not there, so send it now (the bank is never paid again).
            body.update(paymentMethod="Other", referenceNumber=str(reference)[:50], comments=comments)
        token = _token(buyer_id)
    except AppError as e:
        if not resume:
            outbound.mark_not_sent(e)
        raise
    _send("POST", f"/v3/invoices/{external_ref}/markaspaid", token, json.dumps(body).encode())
    # The reply can predate the new payment, so read the invoice to find it.
    for _ in range(5):
        if reference:
            existing = matching_payment()
            if existing is not None:
                return existing
            time.sleep(1)
            continue
        payments = get_invoice(external_ref, buyer_id).get("payments", [])
        pending = [p for p in payments if p.get("status") == "PendingApproval"]
        if pending:
            return pending[-1]["id"]
        time.sleep(1)
    raise _external_error("Jinius recorded no pending payment")


def pay_with_1bank(external_ref: str, buyer_id: str, amount_cents: int) -> str:
    """Buyer pays through 1bank inside Jinius. Returns PendingApproval, Completed or Rejected.

    Needs the buyer's "Pay Others with 1bank" connection and the seller's IBAN under
    "Get Paid" (sandbox payments are mocked; the IBAN decides the outcome).
    """
    if mode() == "mock":
        return "Completed"
    data = _send("POST", f"/v3/invoices/{external_ref}/payments", _token(buyer_id),
                 json.dumps({"paymentAmount": _euros(amount_cents)}).encode())
    return (data or {}).get("paymentStatus", "")


def accept_payment(external_ref: str, seller_id: str, payment_id: str) -> None:
    """Seller confirms the payment. When the full amount is in, Jinius marks the invoice Paid."""
    if mode() == "mock":
        return
    _send("POST", f"/v3/invoices/{external_ref}/payments/{payment_id}/accept", _token(seller_id),
          json.dumps({"paymentId": payment_id}).encode())


def reject_invoice(external_ref: str, buyer_id: str) -> None:
    if mode() == "mock":
        return
    _send("POST", f"/v3/invoices/{external_ref}/reject", _token(buyer_id), b"{}")


def void_invoice(external_ref: str, seller_id: str) -> None:
    if mode() == "mock":
        return
    _send("POST", f"/v3/invoices/{external_ref}/void", _token(seller_id), b"{}")


# ---- from the official v3 reference, verified live 27 Nov --------------------
# Payment dates must be on or after the issue date and not in the future.
# Issue and due dates can be in the past, so real history can be backfilled.

def set_as_paid(external_ref: str, seller_id: str, amount_cents: int, paid_on: str | None = None) -> None:
    """Seller marks the invoice paid in one step (no buyer action)."""
    if mode() == "mock":
        return
    body = {"paymentAmount": _euros(amount_cents), "paymentMethod": "Other"}
    if paid_on:
        body["invoicePaymentDate"] = paid_on
    _send("POST", f"/v3/invoices/{external_ref}/setAsPaid", _token(seller_id), json.dumps(body).encode())


def accept_latest_payment(external_ref: str, seller_id: str, amount_cents: int) -> None:
    """Seller accepts the latest pending payment by matching its amount (no payment id needed)."""
    if mode() == "mock":
        return
    _send("POST", f"/v3/invoices/{external_ref}/acceptPayment", _token(seller_id),
          json.dumps({"paymentAmount": _euros(amount_cents)}).encode())


def decline_latest_payment(external_ref: str, seller_id: str) -> None:
    """Seller declines the latest pending payment. The invoice goes back to Approved."""
    if mode() == "mock":
        return
    _send("POST", f"/v3/invoices/{external_ref}/declinePayment", _token(seller_id), b"")


def pay_many(seller_id: str, amounts_cents: dict[str, int], paid_on: str | None = None) -> str:
    """Seller records one payment that settles several invoices to the same buyer. Returns the payment id."""
    if mode() == "mock":
        return f"mock-pay-{uuid.uuid4().hex[:8]}"
    body = {"invoiceAmounts": [{"id": ref, "amount": _euros(c)} for ref, c in amounts_cents.items()],
            "totalPaymentAmount": _euros(sum(amounts_cents.values())), "paymentMethod": "Other"}
    if paid_on:
        body["invoicePaymentDate"] = paid_on
    return _send("POST", "/v3/payments/setAsPaid", _token(seller_id), json.dumps(body).encode()).get("id", "")


def add_credit_note(external_ref: str, seller_id: str, buyer_id: str, number: str, amount_cents: int,
                    reason: str) -> str:
    """Seller attaches a credit note to an invoice (e.g. 2 crates rejected). Returns its id."""
    if mode() == "mock":
        return f"mock-cn-{uuid.uuid4().hex[:8]}"
    _, s_reg, s_vat = _company(seller_id)
    _, b_reg, b_vat = _company(buyer_id)
    euros = _euros(amount_cents)
    body = {"documentNumber": number, "issueDate": _utc_today(), "description": reason,
            "issuerVatNumber": s_vat, "issuerCompanyRegistrationNumber": s_reg,
            "recipientVatNumber": b_vat, "recipientCompanyRegistrationNumber": b_reg,
            "lineItems": [{"code": "CREDIT", "description": reason, "quantity": 1, "unit": "Pieces", "price": euros,
                           "discountPercentage": 0, "discount": 0, "taxPercentage": "None", "taxAmount": 0,
                           "lineTotal": euros}],
            "net": euros, "vatAmount": 0, "totalAmount": euros, "discount": 0, "initial": euros}
    return _send("POST", f"/v3/invoices/{external_ref}/creditNotes", _token(seller_id),
                 json.dumps(body).encode()).get("id", "")


def changed_since(org_id: str, side: str, since_utc: str, page: int = 1) -> dict:
    """Invoices changed after since_utc ('YYYY-MM-DD HH:mm', UTC). Use instead of webhooks."""
    if mode() == "mock":
        return {"documents": [], "pageResponse": {"currentPage": 1, "totalPages": 1, "totalItems": 0}}
    q = urllib.parse.urlencode({"modifiedAfterDate": since_utc, "page": page, "pageSize": 50})
    return _send("GET", f"/v3/invoices/{side}?{q}", _token(org_id))


def company_exists(org_id_for_token: str, vat: str, registration: str) -> bool:
    if mode() == "mock":
        return True
    try:
        q = urllib.parse.urlencode({"VatNumber": vat, "CompanyRegistrationNumber": registration})
        return bool(_send("GET", f"/v3/legalEntities/exists?{q}", _token(org_id_for_token)))
    except AppError as e:
        if getattr(e, "upstream_status", None) == 404:
            return False
        raise
