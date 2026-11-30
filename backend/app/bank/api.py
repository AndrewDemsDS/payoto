"""Bank (Nexus) screens under /api/v1/bank. Only the 'bank' company may call these routes."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.adapters import boc
from app.bank import service
from app.core import clearing, default, funding
from app.core.api import IdemKey, actor, err, once, require_role
from app.shared.auth import Principal
from app.core.store import store
from app.shared.errors import forbidden

router = APIRouter(prefix="/api/v1/bank", tags=["Bank"])


def bank(who: str = Depends(actor)) -> str:
    if store.orgs[who]["kind"] != "bank":
        raise forbidden("Only the bank sees this")
    return who


class Decline(BaseModel):
    reason: str | None = Field(None, max_length=300, description="Optional: why the bank says no, shown to the "
                               "holder. Leave out (or empty) to give no reason: decline_reason is then null.",
                               examples=["Buyer is paying late this quarter"])


@router.get("/overview", summary="Totals and exposure per buyer",
            description="Funded, reserved and outstanding cents in total and per buyer, with the "
                        "buyer's limit and what is still available. Plus open receivables and events count.",
            responses=err(401, 403))
def overview(who: str = Depends(bank)):
    return service.overview()


@router.get("/impact", summary="What PAYOTO did for small businesses",
            description="Paid early (total and businesses), days of waiting avoided, what the bank earned and "
                        "at which buyer grade, debt cleared with no cash. From saved state.",
            responses=err(401, 403))
def impact_summary(who: str = Depends(bank)):
    from app.bank import impact
    return impact.summary()


@router.get("/funding-queue", summary="Reserved quotes waiting for the bank",
            description="Each row: holder, buyer, face, proceeds, verdict, reasons and days to due. "
                        "Approve with POST /api/v1/funding/{quote_id}/approve, or decline here.",
            responses=err(401, 403))
def funding_queue(who: str = Depends(bank)):
    return service.funding_queue()


@router.post("/funding/{quote_id}/decline", summary="Decline a reserved quote",
             description="Releases the reserved amount on the holder's piece and marks the quote "
                         "DECLINED. The holder can ask for a new quote.",
             responses=err(401, 403, 404, 409, 422))
def decline_funding(quote_id: str, body: Decline | None = None, who: str = Depends(bank),
                    idempotency_key: str | None = IdemKey):
    reason = body.reason if body else None
    return once(idempotency_key, {"op": "decline_funding", "who": who, "id": quote_id, "reason": reason},
                lambda: funding.decline_funding(who, quote_id, reason))


@router.get("/overdue", summary="Promises past their due date that the buyer has not paid",
            description="Also lists the ones already marked as not paid, with who carries what.",
            responses=err(401, 403))
def overdue(who: str = Depends(bank)):
    return default.overdue()


@router.post("/receivables/{receivable_id}/allow-late", summary="Let the buyer pay an overdue promise late",
             description="After the due date the buyer's payment is refused until the bank has reviewed it. "
                         "Needs the bank_operator role.",
             responses=err(401, 403, 404, 422))
def allow_late(receivable_id: str, user: Principal = Depends(require_role("bank_operator")),
               idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "allow_late", "who": user.org_id, "id": receivable_id},
                lambda: default.allow_late_payment(user.org_id, receivable_id))


@router.post("/deliveries/{delivery_id}/release", summary="Release a delivery held for review",
             description="Issues the invoice for what the buyer accepted. Needs the bank_operator role.",
             responses=err(401, 403, 404, 422))
def release_delivery(delivery_id: str, user: Principal = Depends(require_role("bank_operator")),
                     idempotency_key: str | None = IdemKey):
    from app.receipt import service as receipt
    return once(idempotency_key, {"op": "release_delivery", "who": user.org_id, "id": delivery_id},
                lambda: receipt.review_delivery(delivery_id, True))


@router.post("/deliveries/{delivery_id}/reject", summary="Reject a delivery held for review",
             description="No invoice is issued. Needs the bank_operator role.",
             responses=err(401, 403, 404, 422))
def reject_delivery(delivery_id: str, user: Principal = Depends(require_role("bank_operator")),
                    idempotency_key: str | None = IdemKey):
    from app.receipt import service as receipt
    return once(idempotency_key, {"op": "reject_delivery", "who": user.org_id, "id": delivery_id},
                lambda: receipt.review_delivery(delivery_id, False))


@router.post("/receivables/{receivable_id}/not-paid", summary="Mark a promise as not paid by the buyer",
             description="After the due date. The bank keeps the loss on the pieces it bought; small "
                         "businesses keep what they were paid; the buyer is suspended from the programme. "
                         "Needs the bank_operator role.",
             responses=err(401, 403, 404, 409, 422))
def not_paid(receivable_id: str, user: Principal = Depends(require_role("bank_operator")),
             idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "not_paid", "who": user.org_id, "id": receivable_id},
                lambda: default.mark_not_paid(user.org_id, receivable_id))


@router.get("/clearing", summary="Debt circles that could be cleared (changes nothing)",
            description="Circles of approved, unpaid bills (A owes B, B owes C, C owes A). Each circle "
                        "lists the amount that would be cancelled on every bill in it.",
            responses=err(401, 403))
def clearing_preview(who: str = Depends(bank)):
    return clearing.preview()


@router.post("/clearing", summary="Clear every debt circle, no cash moves",
             description="Cancels the smallest amount on each circle from every bill in it, repeats until "
                         "no circle is left, and records each cancelled amount in Jinius with the circle's "
                         "reference. Needs the bank_operator role.",
             responses=err(401, 403, 422))
def clearing_run(user: Principal = Depends(require_role("bank_operator")), idempotency_key: str | None = IdemKey):
    return once(idempotency_key, {"op": "clearing", "who": user.org_id}, lambda: clearing.run(user.org_id))


class AutoClear(BaseModel):
    enabled: bool = Field(examples=[True])


@router.post("/clearing/auto", summary="Turn automatic debt-circle clearing on or off",
             description="On (the default): whenever an approval closes a circle of debts, PAYOTO cancels it at "
                         "once and records it in Jinius. Turning it on also clears any circle already there. "
                         "Needs the bank_operator role.",
             responses=err(401, 403))
def clearing_auto(body: AutoClear, user: Principal = Depends(require_role("bank_operator"))):
    return clearing.set_auto(user.org_id, body.enabled)


@router.get("/claims", summary="Every active piece, who holds it and when it is due",
            responses=err(401, 403))
def claims(buyer_id: str | None = Query(None, description="Only pieces on this buyer's invoices",
                                        examples=["biz_market"]),
           who: str = Depends(bank)):
    return service.claims(buyer_id)


@router.get("/receivables/{receivable_id}", summary="One receivable in full",
            description="Invoice, pieces, quotes, assignments and the settlement (null until paid).",
            responses=err(401, 403, 404))
def receivable(receivable_id: str, who: str = Depends(bank)):
    return service.receivable(receivable_id)


@router.get("/counterparties", summary="Companies, open receivables and buyer payment history",
            description="For buyers: limit and payment history (count, average days late, and the "
                        "same over the last 90 days of payments).",
            responses=err(401, 403))
def counterparties(who: str = Depends(bank)):
    return service.counterparties()


@router.get("/accounts", summary="Verified bank balances of every demo company",
            description="Reads each company's sandbox account balance from the Bank of Cyprus API "
                        "(BOC_MODE=sandbox), or mock values. Amounts in cents.",
            responses=err(401, 403, 502))
def bank_accounts(who: str = Depends(bank)):
    rows = []
    for org_id, account in boc.ACCOUNTS.items():
        rows.append({"org_id": org_id, "name": store.orgs.get(org_id, {}).get("name", org_id),
                     "account_id": account, "available_cents": boc.balance_cents(org_id),
                     "source": "BANK_OF_CYPRUS_SANDBOX" if boc.mode() == "sandbox" else "MOCK"})
    return rows
