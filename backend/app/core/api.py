"""REST API under /api/v1. Thin: every rule lives in service.py.

Each route carries a tag, a summary and examples so the Swagger page at /docs
is usable on its own. Export the spec with `python -m app.export_openapi`.
"""
import json
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints

from app.core import service
from app.core.store import serialized, store
from app.shared.auth import Principal, acting_as_enabled, principal_for_org, protected_demo, verify_token
from app.shared.errors import AppError, conflict

router = APIRouter(prefix="/api/v1")

COMPANIES = "biz_bakery, biz_mill, biz_farmer (suppliers), biz_market, biz_city (buyers), bank"


bearer = HTTPBearer(auto_error=False, scheme_name="DemoToken",
                    description="Token from POST /api/v1/auth/demo-login. Preferred over X-Acting-As.")


def principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
              x_acting_as: str | None = Header(None, description=f"Company acting, kept for the hackathon "
                                                                f"(a Bearer token wins). One of: {COMPANIES}",
                                               examples=["biz_bakery"])) -> Principal:
    """Who is calling: a signed Bearer token if sent, else the X-Acting-As header."""
    if creds is not None:
        user = verify_token(creds.credentials)
        if user.org_id not in store.orgs:
            raise AppError(401, "UNAUTHENTICATED", "Token names an unknown company")
        return user
    if not acting_as_enabled():
        raise AppError(401, "UNAUTHENTICATED", "A signed bearer token is required")
    if not x_acting_as:
        raise AppError(401, "UNAUTHENTICATED", "Send Authorization: Bearer <token> or X-Acting-As")
    if x_acting_as not in store.orgs:
        raise AppError(401, "UNAUTHENTICATED", "Unknown company in X-Acting-As")
    return principal_for_org(x_acting_as, store.orgs[x_acting_as]["kind"])


def actor(request: Request, user: Principal = Depends(principal)) -> str:
    """The acting company id, for routes that only need to know the company.

    A bank analyst is read-only: any request that is not a GET is refused.
    """
    if request.method != "GET" and user.has("bank_analyst") and not user.has("bank_operator"):
        raise AppError(403, "FORBIDDEN", "A bank analyst can only read", {"roles": list(user.roles)})
    return user.org_id


def require_role(*roles: str):
    """Dependency that returns the principal, or 403 when it has none of the roles."""
    def check(user: Principal = Depends(principal)) -> Principal:
        if not user.has(*roles):
            raise AppError(403, "FORBIDDEN", f"Needs role: {' or '.join(roles)}",
                           {"required": list(roles), "roles": list(user.roles)})
        return user
    return check


def require_demo_operator(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
    if not acting_as_enabled():
        user = principal(creds, None)
        if user.org_id != "bank" or not user.has("bank_operator"):
            raise AppError(403, "FORBIDDEN", "Needs bank operator role")


IdemKey = Header(None, description="Any unique string per user action. A retry with the same key "
                                   "and body returns the first answer. A different body gives 409.",
                 examples=["4b0e2f3a-demo-1"])


@serialized
def once(key: str | None, body: dict, run):
    """Idempotency: same key and body returns the first answer, a different body is refused."""
    if not key:
        return run()
    fingerprint = json.dumps(body, sort_keys=True, default=str)
    if key in store.idempotency:
        saved_body, saved_result = store.idempotency[key]
        if saved_body != fingerprint:
            raise conflict("IDEMPOTENCY_MISMATCH", "This key was used with a different request")
        return saved_result
    result = run()
    store.idempotency[key] = (fingerprint, result)
    return result


Unit = Literal["Boxes", "Kilos", "Pieces", "Litres", "Activity", "Months", "Days", "Hours"]
Vat = Literal["None", "Exempted", "3", "5", "9", "19"]


class InvoiceLine(BaseModel):
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] = Field(
        examples=["Bread crates"])
    code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = Field(
        "ITEM", description="Item code shown in Jinius", examples=["BREAD"])
    quantity: Decimal = Field(gt=0, le=1_000_000, decimal_places=3, description="Up to 3 decimals",
                              examples=[50])
    unit: Unit = Field(examples=["Boxes"])
    unit_price_cents: int = Field(ge=0, le=100_000_000, description="Whole cents per unit, before VAT",
                                  examples=[16000])
    vat: Vat = Field(description="VAT rate in percent, or None / Exempted", examples=["None"])


class IssueInvoice(BaseModel):
    number: str = Field(min_length=1, max_length=40, description="Must be new each time. Jinius refuses a repeat.", examples=["PAYOTO-0001"])
    buyer_id: str = Field(max_length=40, examples=["biz_market"])
    due_date: date = Field(examples=["2027-01-26"])
    amount_cents: int | None = Field(None, gt=0, description="Whole cents. 800000 is EUR 8,000. Needed when no "
                                     "lines are sent; with lines it must equal their net plus VAT "
                                     "(else 422 AMOUNT_MISMATCH).", examples=[800000])
    lines: list[InvoiceLine] | None = Field(None, min_length=1, max_length=50,
                                            description="Per line: net = round(quantity x unit price), "
                                                        "VAT = round(net x rate). Total = net + VAT.")


class NewTemplate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = Field(
        examples=["Weekly bread to Fresh Market"])
    buyer_id: str | None = Field(None, max_length=40, examples=["biz_market"])
    terms_days: int | None = Field(None, ge=1, le=365, description="Due date = issue day + this many days",
                                   examples=[60])
    lines: list[InvoiceLine] = Field(min_length=1, max_length=50)


class Amount(BaseModel):
    amount_cents: int = Field(gt=0, description="Whole cents of the piece to price", examples=[500000])


class Assign(BaseModel):
    to_id: str = Field(max_length=40, description="Business receiving the piece", examples=["biz_mill"])
    amount_cents: int = Field(gt=0, examples=[300000])
    payable_ref: str = Field("", max_length=200, description="Free text shown to people, e.g. 'flour bill'", examples=["flour bill"])
    pays_invoice_id: str | None = Field(None, max_length=40, description="The approved invoice from the receiver that this piece "
                                        "pays. Leave out to use the oldest open one.", examples=["inv_0003"])


class Settle(BaseModel):
    receivable_id: str = Field(max_length=40, examples=["rcv_0002"])
    amount_cents: int = Field(gt=0, description="Must equal the full invoice amount", examples=[800000])


class Clock(BaseModel):
    today: date | None = Field(None, description="Pretend today is this date. null returns to the real date.",
                               examples=["2027-01-26"])


ERRORS = {
    401: {"description": "No valid Bearer token and no known company in X-Acting-As"},
    403: {"description": "This company is not allowed to do this"},
    404: {"description": "Not found"},
    409: {"description": "Idempotency key reused with a different body"},
    422: {"description": "A rule refused it. See error.code, e.g. INSUFFICIENT_AVAILABLE_FACE, "
                         "BUYER_LIMIT_EXCEEDED, MAX_LEVELS_REACHED, INVARIANT_VIOLATION"},
    502: {"description": "Jinius call failed (EXTERNAL_SERVICE_ERROR)"},
}


def err(*codes: int) -> dict:
    return {c: ERRORS[c] for c in codes}


def _privacy():
    """What each company may see of a result (app.core.privacy), imported late: it reads the store."""
    from app.core import privacy
    return privacy


# ---- who ------------------------------------------------------------------

@router.get("/me", tags=["Companies"], summary="Who am I", responses=err(401))
def me(who: str = Depends(actor)):
    return {"org_id": who, **store.orgs[who]}


def optional_principal(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                       x_acting_as: str | None = Header(None)) -> Principal | None:
    """The calling company when it sent a login, else None (for routes that are public)."""
    if creds is None and not x_acting_as:
        return None
    try:
        return principal(creds, x_acting_as)
    except AppError:
        return None


@router.get("/orgs", tags=["Companies"], summary="List all companies",
            description="Names and kinds. Programme status (and any suspension) is shown to the bank and to "
                        "the buyer itself only. A company sees bank_approved (true while the buyer is an active "
                        "programme member) for its own customers only, and nothing for any other buyer. The "
                        "bank's grade and agreed rate are shown to bank staff only.")
def orgs(user: Principal | None = Depends(optional_principal)):
    from app.programme.service import seen_by
    who = user.org_id if user else None
    return [{"org_id": k, **v, **seen_by(k, who),
             **({"invoice_channel": service.invoice_channel(who, k, demo=user.demo)}
                if user and k != who and v["kind"] != "bank" and store.orgs[who]["kind"] != "bank" else {})}
            for k, v in store.orgs.items()]


# ---- invoices -------------------------------------------------------------

@router.get("/invoices", tags=["Invoices"], summary="Invoices I sent or received", responses=err(401))
def list_invoices(who: str = Depends(actor)):
    return service.list_invoices(who)


@router.get("/invoices/next-number", tags=["Invoices"], summary="My next invoice number",
            description="A suggestion the New invoice form fills in: company initials, year and a counter, e.g. "
                        "EB-2026-0007. Jinius does not number invoices; the issuer's number must be new each time. "
                        "Also returns the earliest and latest due date an invoice may have.", responses=err(401))
def next_invoice_number(who: str = Depends(actor)):
    from datetime import timedelta
    today = store.today()
    return {"number": service.next_number(who), "today": today.isoformat(),
            "min_due_date": (today + timedelta(days=1)).isoformat(),
            "max_due_date": (today + timedelta(days=service.MAX_TERMS_DAYS)).isoformat()}


def _lines(lines: list[InvoiceLine] | None) -> list[dict] | None:
    return [ln.model_dump() for ln in lines] if lines else None


@router.post("/invoices", status_code=201, tags=["Invoices"], summary="Issue an invoice (supplier)",
             description="Creates the invoice from lines (with VAT) or from one amount. In sandbox mode it "
                         "is also created in Jinius when both companies have a sandbox mapping. A demo session "
                         "can issue a PAYOTO-only invoice for a company without a mapping.",
             responses=err(401, 403, 409, 422, 502))
def issue_invoice(body: IssueInvoice, who: str = Depends(actor), user: Principal = Depends(principal),
                  idempotency_key: str | None = IdemKey):
    if store.orgs.get(body.buyer_id, {}).get("kind") == "bank":
        raise AppError(422, "INVALID_BUYER", "An invoice cannot be addressed to the bank")
    demo_only = service.invoice_channel(who, body.buyer_id, demo=user.demo) == "demo"
    return once(idempotency_key, {"op": "issue", "who": who, **({"demo": True} if demo_only else {}), **body.model_dump()},
                lambda: service.invoice_view(service.issue_invoice(
                    who, body.number, body.buyer_id, body.amount_cents, body.due_date, _lines(body.lines), demo=user.demo)))


@router.get("/invoices/{invoice_id}/pdf", tags=["Invoices"], summary="The invoice as a PDF",
            description="For the seller, the buyer and the bank.",
            responses={**err(401, 403, 404), 200: {"content": {"application/pdf": {}}}})
def invoice_pdf(invoice_id: str, who: str = Depends(actor)):
    name, content = service.invoice_pdf_for(who, invoice_id)
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


# ---- invoice templates (saved invoice formats) ---------------------------

@router.get("/invoice-templates", tags=["Invoices"], summary="My saved invoice formats", responses=err(401))
def list_templates(who: str = Depends(actor)):
    from app.core import templates
    return templates.list_for(who)


@router.post("/invoice-templates", status_code=201, tags=["Invoices"], summary="Save an invoice format",
             responses=err(401, 403, 409, 422))
def create_template(body: NewTemplate, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    from app.core import templates
    return once(idempotency_key, {"op": "template", "who": who, **body.model_dump()},
                lambda: templates.create(who, body.name, body.buyer_id, body.terms_days, _lines(body.lines)))


@router.delete("/invoice-templates/{template_id}", tags=["Invoices"], summary="Delete a saved invoice format",
               responses=err(401, 403, 404))
def delete_template(template_id: str, who: str = Depends(actor)):
    from app.core import templates
    return templates.delete(who, template_id)


@router.post("/invoices/{invoice_id}/approve", tags=["Invoices"], summary="Approve an invoice (buyer)",
             description="Approves it (in Jinius too, in sandbox mode) and creates the receivable. "
                         "The supplier now holds one piece for the full amount.",
             responses=err(401, 403, 404, 409, 422, 502))
def approve_invoice(invoice_id: str, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "approve", "who": who, "id": invoice_id},
                lambda: service.invoice_view(service.approve_invoice(who, invoice_id)))


# ---- pieces ---------------------------------------------------------------

@router.get("/positions", tags=["Pieces"], summary="Pieces I hold", responses=err(401))
def my_positions(who: str = Depends(actor)):
    return service.my_positions(who)


@router.get("/receivables/{receivable_id}/positions", tags=["Pieces"],
            summary="Who holds what on one invoice",
            description="The bank sees every piece. A company sees only its own pieces of this e-cheque: who "
                        "else holds a piece is the bank's to know.", responses=err(401, 403, 404))
def positions(receivable_id: str, who: str = Depends(actor)):
    from app.core import privacy
    privacy.check_receivable(who, receivable_id)
    rows = service.positions(receivable_id)
    return rows if privacy.is_bank(who) else [p for p in rows if p["holder"] == who]


@router.post("/receivables/{receivable_id}/assignments", status_code=201, tags=["Pieces"],
             summary="Offer a piece to another business (holder)",
             description="Reserves the amount until the receiver answers. A piece can be passed on at "
                         "most two levels.",
             responses=err(401, 404, 409, 422))
def assign(receivable_id: str, body: Assign, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "assign", "who": who, "id": receivable_id, **body.model_dump()},
                lambda: _privacy().assignment_view(service.propose_assignment(
                    who, receivable_id, body.to_id, body.amount_cents, body.payable_ref, body.pays_invoice_id), who))


@router.post("/assignments/{assignment_id}/accept", tags=["Pieces"], summary="Accept an offered piece (receiver)",
             responses=err(401, 403, 404, 409, 422))
def accept(assignment_id: str, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "accept", "who": who, "id": assignment_id},
                lambda: _privacy().assignment_view(service.answer_assignment(who, assignment_id, True), who))


@router.post("/assignments/{assignment_id}/decline", tags=["Pieces"], summary="Decline an offered piece (receiver)",
             responses=err(401, 403, 404, 409, 422))
def decline(assignment_id: str, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "decline", "who": who, "id": assignment_id},
                lambda: _privacy().assignment_view(service.answer_assignment(who, assignment_id, False), who))


# ---- financing ------------------------------------------------------------

@router.post("/receivables/{receivable_id}/quote", status_code=201, tags=["Financing"],
             summary="Price a piece (holder)",
             description="Calls the decision model. Returns verdict, rate, discount and proceeds. "
                         "Nothing is reserved yet.",
             responses=err(401, 403, 404, 409, 422))
def quote(receivable_id: str, body: Amount, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "quote", "who": who, "id": receivable_id, **body.model_dump()},
                lambda: _privacy().quote_view(service.create_quote(who, receivable_id, body.amount_cents), who))


@router.post("/quotes/{quote_id}/confirm", tags=["Financing"], summary="Reserve a quoted piece (holder)",
             description="Reserves the amount and checks the bank's limit for this buyer.",
             responses=err(401, 403, 404, 409, 422))
def confirm_quote(quote_id: str, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "confirm", "who": who, "id": quote_id},
                lambda: _privacy().quote_view(service.confirm_quote(who, quote_id), who))


@router.post("/quotes/{quote_id}/review", tags=["Financing"], summary="Ask the bank to review an offer (holder)",
             description="For an offer with verdict REVIEW_REQUIRED. Reserves the piece (like confirm) and sends it to "
                         "the bank's funding queue with needs_review true. The bank then approves or declines it.",
             responses=err(401, 403, 404, 409, 422))
def request_review(quote_id: str, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "review", "who": who, "id": quote_id},
                lambda: _privacy().quote_view(service.request_review(who, quote_id), who))


@router.post("/funding/{quote_id}/approve", tags=["Financing"], summary="Fund a reserved piece (bank)",
             description="The piece moves to the bank after payout confirmation. Retrying reconciles "
                         "the existing payment. Needs the bank_operator role.",
             responses=err(401, 403, 404, 409, 422))
def approve_funding(quote_id: str, user: Principal = Depends(require_role("bank_operator")),
                    idempotency_key: str | None = IdemKey):
    who = user.org_id
    return once(idempotency_key, {"op": "fund", "who": who, "id": quote_id},
                lambda: service.approve_funding(who, quote_id))


@router.get("/buyers/{buyer_id}/exposure", tags=["Financing"], summary="Bank's exposure to a buyer",
            responses=err(401, 404))
def exposure(buyer_id: str, who: str = Depends(actor)):
    from app.core import privacy
    privacy.check_exposure(who, buyer_id)
    exp = service.buyer_exposure(buyer_id)
    if privacy.is_bank(who):
        return exp
    # The buyer itself: its programme limit only. How much of its invoices the bank bought early, and
    # from whom, is the bank's to know.
    out = {"buyer_id": buyer_id, "limit_cents": exp["limit_cents"]}
    if exp.get("status") == "SUSPENDED":  # its own status: it may know it was suspended
        out.update(status="SUSPENDED", available_cents=0, limit_is_former=True)
    return out


# ---- settlement -----------------------------------------------------------

@router.post("/settlements", status_code=201, tags=["Settlement"], summary="Pay an invoice in full (buyer)",
             description="One exact full payment. Returns how it is split between the current holders.",
             responses=err(401, 403, 404, 409, 422))
def settle(body: Settle, who: str = Depends(actor), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "settle", "who": who, **body.model_dump()},
                lambda: _privacy().settlement_view(service.settle(who, body.receivable_id, body.amount_cents), who))


# ---- events and demo ------------------------------------------------------

@router.get("/events", tags=["Events"], summary="Everything that happened, oldest first",
            description="Poll with after=<last seq you saw>. Needs a login. The bank sees every event; a "
                        "company sees only events about its own invoices, pieces, offers and deliveries.",
            responses=err(401))
def events(after: int = 0, who: str = Depends(actor)):
    from app.core import privacy
    return privacy.events_for(who, after)


@router.get("/notifications", tags=["Events"], summary="My notifications, newest first",
            description="When the bank buys (pays early) a piece of an e-cheque: the business paid, the big "
                        "buyer and the original seller each get a message. Each company sees only its own. "
                        "Use seq to know which are new.", responses=err(401))
def notifications(who: str = Depends(actor)):
    from app.core import notifications as notes
    return notes.for_org(who)


@router.get("/circles/earlier", tags=["Events"], summary="Earlier debt circles PAYOTO cleared (sample history)",
            description="Synthetic earlier automatic clearings this company was in, newest first, in the same "
                        "shape as a clearing.done event. The bank sees all. Demo data: nothing in the ledger.",
            responses=err(401))
def circles_earlier(who: str = Depends(actor)):
    from app.core import circle_history
    return circle_history.earlier(who)


@router.get("/network", tags=["Network"], summary="The supply chain map: my slice of the network",
            description="The bank sees every company and e-cheque; a company sees only the e-cheques "
                        "it owes, is owed, or holds a piece of.", responses=err(401))
def network_map(who: str = Depends(actor)):
    from app.core import network
    return network.build(who)


@router.post("/demo/reset", tags=["Demo"], summary="Reseed all demo data")
@serialized
def reset(_: None = Depends(require_demo_operator)):
    service.require_no_pending_payments()
    store.reset()
    return {"ok": True}


@router.post("/demo/clock", tags=["Demo"], summary="Move the demo date")
@serialized
def clock(body: Clock, _: None = Depends(require_demo_operator)):
    """Labelled demo clock. Send today=null to return to the real date."""
    store.clock = body.today
    return {"today": store.today().isoformat(), "scenario_clock": body.today is not None}
