"""Bank of Cyprus adapter (sandbox B2B and PSD2 APIs), or a mock.

BOC_MODE=mock (default) calls nothing and returns made-up references. Mock balances open at
EUR 50,000.00 and move with the payouts and settlements in the saved ledger (mock_movements).
BOC_MODE=sandbox calls the bank sandbox with the app credentials and an ACTIVE
subscription, all read from the environment (BOC_CLIENT_ID, BOC_CLIENT_SECRET,
BOC_SUBSCRIPTION_ID). See docs/integrations/boc-api-map.md for how the
subscription is activated (redirect_uri must be sent unencoded).

The sandbox test customer owns six accounts. Each demo company is mapped to one
of them, so money moves between real sandbox accounts.
"""
import json
from typing import Any
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal

from app.shared.errors import AppError
from app.shared import outbound

BASE = "https://sandbox-apis.bankofcyprus.com/df-boc-org-sb/sb/psd2"
SIGN_URL = "https://sandbox-apis.bankofcyprus.com/df-boc-org-sb/sb/jwssignverifyapi/sign"
BANK_ID = "BCYPCY2N"  # BIC returned by the sandbox for its accounts

# Demo company -> sandbox account of the bank's test customer
ACCOUNTS = {
    "bank": "351012345671",
    "biz_market": "351092345672",
    "biz_bakery": "351012345673",
    "biz_mill": "351012345674",
    "biz_city": "351012345675",
    "biz_farmer": "351092345676",
}
NAMES = {
    "bank": "Bank", "biz_market": "Magics Fresh Market", "biz_bakery": "Eleni's Bakery",
    "biz_mill": "Stonegrind Flour", "biz_city": "Magics City Services", "biz_farmer": "Hillside Farm",
}
REGISTRATION = {
    "bank": "HE165", "biz_market": "HE900001", "biz_bakery": "HE900002",
    "biz_mill": "HE731903", "biz_city": "HE731904", "biz_farmer": "HE990005",
}

_token: tuple[str, float] | None = None


def mode() -> str:
    return os.environ.get("BOC_MODE", "mock")


def _error(message: str) -> AppError:
    return outbound.error(message)


def _app_token() -> str:
    global _token
    if _token and _token[1] > time.time() + 30:
        return _token[0]
    cid, secret = os.environ.get("BOC_CLIENT_ID"), os.environ.get("BOC_CLIENT_SECRET")
    if not cid or not secret:
        raise _error("BOC_CLIENT_ID and BOC_CLIENT_SECRET are not set")
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid,
                                   "client_secret": secret, "scope": "TPPOAuth2Security"}).encode()
    data = _send("POST", "/oauth2/token", body, "application/x-www-form-urlencoded", auth=False)
    if not isinstance(data, dict) or not data.get("access_token"):
        raise _error("Bank login reply had no access token")
    _token = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
    return _token[0]


def _send(method: str, path: str, body: bytes | None = None, ctype: str = "application/json",
          auth: bool = True) -> Any:
    headers = {"Accept": "application/json", "Content-Type": ctype}
    if auth:
        sub = os.environ.get("BOC_SUBSCRIPTION_ID")
        if not sub:
            raise _error("BOC_SUBSCRIPTION_ID is not set (needs an ACTIVE subscription)")
        headers.update({"Authorization": f"Bearer {_app_token()}", "subscriptionId": sub,
                        "journeyId": str(uuid.uuid4()), "timeStamp": str(int(time.time() * 1000)),
                        "originUserId": os.environ.get("BOC_ORIGIN_USER_ID") or "999999", "lang": "en"})
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers)
    return outbound.parse(outbound.fetch(req, 30, "Bank"), "Bank")


def _euros(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


def _cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1)))


def account_of(org_id: str) -> str:
    if org_id not in ACCOUNTS:
        raise _error(f"{org_id} has no sandbox bank account")
    return ACCOUNTS[org_id]


# ---- reads (verified live) ------------------------------------------------

def accounts() -> list[dict]:
    """All accounts in the active subscription."""
    if mode() == "mock":
        return [{"accountId": a, "accountName": NAMES[o], "currency": "EUR"} for o, a in ACCOUNTS.items()]
    return _send("GET", "/v1/accounts")


MOCK_OPENING_CENTS = 5_000_000  # every mock account opens with EUR 50,000.00


def mock_movements() -> dict[str, int]:
    """Net cents each account has moved in mock mode, worked out from the saved ledger.

    A completed early payment moves the proceeds from the bank to the holder. A completed settlement
    moves the face amount from the buyer to each holder (the bank among them for the pieces it bought).
    Direct settlements (no bank) and debt clearing move no bank money. Built from saved state, so the
    balances survive a restart and go back to the opening balance after a demo reset.
    """
    from app.core.store import store  # imported here: the core imports this adapter

    def done(attempt: dict | None) -> bool:
        return bool(attempt) and (attempt.get("result") or {}).get("status") == "CPLT"

    moved: dict[str, int] = {}

    def move(payer: str, to: str, cents: int) -> None:
        if cents > 0 and payer != to:
            moved[payer] = moved.get(payer, 0) - cents
            moved[to] = moved.get(to, 0) + cents

    for q in store.quotes.values():
        if done(q.get("payout_attempt")):
            move("bank", q["holder_id"], q["proceeds_cents"])
    settled = {s["receivable_id"]: s for s in store.settlements.values()}
    for r in store.receivables.values():
        if not done(r.get("settlement_attempt")):
            continue
        s = settled.get(r["id"])
        if s:
            allocations = [(a["holder_id"], a["amount_cents"]) for a in s["allocations"]]
        else:  # paid at the bank, ledger not closed yet: the current holders were paid
            allocations = [(p["holder"], p["amount_cents"]) for p in store.positions.values()
                           if p["receivable_id"] == r["id"] and p["status"] == "ACTIVE"]
        for holder, cents in allocations:
            move(r["buyer_id"], holder, cents)
    return moved


def balance_cents(org_id: str) -> int:
    """Available balance of a company's sandbox account, in cents."""
    if mode() == "mock":
        return MOCK_OPENING_CENTS + mock_movements().get(org_id, 0)
    account = account_of(org_id)
    data = _send("GET", f"/v1/accounts/{account}/balance")
    rows = data if isinstance(data, list) else [data]
    for row in rows:
        if str(row.get("accountId")) != account or row.get("currency") != "EUR":
            continue
        for b in row.get("balances", []):
            if b.get("balanceType") == "AVAILABLE":
                return _cents(b["amount"])
    raise _error("No AVAILABLE balance in the bank's reply")


# ---- payments (group payment: one payer, one or more receivers) -------------
# Verified live 27 Nov: the body must be a JWS {payload, signatures}. In the sandbox
# the bank's helper signs it (production would sign with an eIDAS QSeal certificate).
# Amounts are euros. The sandbox answers CPLT at once; its balances are simulated.

def _sign(payload: dict) -> bytes:
    req = urllib.request.Request(SIGN_URL, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "tppId": "singpaymentdata",
                                          "env": "Sandbox", "X-IBM-Client-Id": os.environ.get("BOC_CLIENT_ID", "")})
    return outbound.fetch(req, 30, "Bank signing helper")


def _ref(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())[:16] or "PAYOTO"


def pay(payer_id: str, payouts: list[tuple[str, int]], reference: str) -> dict:
    """One payment from payer_id to each (receiver org, cents). Returns {payment_id, status, ref}."""
    payouts = [(to, c) for to, c in payouts if c > 0 and to != payer_id]
    if not payouts:
        return {"payment_id": "", "status": "NOTHING_TO_PAY", "ref": ""}
    if mode() == "mock":
        return {"payment_id": f"mock-boc-{uuid.uuid4().hex[:10]}", "status": "CPLT", "ref": reference}
    total = sum(c for _, c in payouts)
    # Everything before the payment request itself: if any of it fails, nothing reached the bank,
    # so the caller may start again with a new reference.
    try:
        if not os.environ.get("BOC_SUBSCRIPTION_ID"):
            raise _error("BOC_SUBSCRIPTION_ID is not set (needs an ACTIVE subscription)")
        _app_token()
        signed = _sign(_group_body(payer_id, payouts, reference, total))
    except AppError as e:
        raise outbound.mark_not_sent(e)
    data = _send("POST", "/v1/payments/groupPayments", signed)
    status = data.get("status") or {}
    return {"payment_id": data.get("paymentId", ""), "status": status.get("code", ""), "ref": status.get("refNumber", "")}


def _group_body(payer_id: str, payouts: list[tuple[str, int]], reference: str, total: int) -> dict:
    return {
        "filename": _ref(reference),
        "numberOfTransactions": len(payouts),
        "totalAmount": str(_euros(total)),
        "type": "GROUP_PAYMENT",
        "executionDate": time.strftime("%d/%m/%Y"),
        "debtor": {"bankId": BANK_ID, "accountId": account_of(payer_id)},
        "companyInfo": {"identification": REGISTRATION.get(payer_id, "HE000000"), "name": NAMES.get(payer_id, payer_id)},
        "groupPayments": [{
            "groupPaymentCreditor": {"bankId": BANK_ID, "accountId": account_of(to),
                                     "beneficiaryName": NAMES.get(to, to).replace("'", "")},
            "amount": float(_euros(c)),
            "description": {"line1": reference[:35]},
            "endToEndId": f"{_ref(reference)}{i}",
        } for i, (to, c) in enumerate(payouts, 1)],
    }


def group_payment_status(reference: str) -> dict:
    """Look up an existing group payment using its stable submission filename."""
    if mode() == "mock":
        return {"status": "UNKNOWN", "payment_id": "", "ref": ""}
    filename = _ref(reference)
    query = urllib.parse.urlencode({"filename": filename})
    data = _send("GET", f"/v1/payments/groupPayments?{query}")
    if data.get("filename") != filename:
        raise _error("Bank group payment lookup did not match the submitted filename")
    status = data.get("status") or {}
    return {"payment_id": data.get("paymentId", ""), "status": status.get("code", ""),
            "ref": status.get("refNumber", "")}
