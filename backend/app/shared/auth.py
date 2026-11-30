"""Demo login with signed tokens.

A token is base64url(json{user_id, org_id, roles, exp}) + "." + base64url(HMAC-SHA256 signature).
The key comes from PAYOTO_SECRET_KEY. Without it a random per-process key is used and a warning is logged.
Standard library only. This is a hackathon login, not a full identity system.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field

from app.shared.errors import AppError

log = logging.getLogger("payoto.auth")

TOKEN_TTL_SECONDS = 8 * 3600

ROLES = ("supplier", "buyer_approver", "bank_operator", "bank_analyst")

# Roles a company gets when it is named in the X-Acting-As header (the old demo login).
KIND_ROLES = {"sme": ["supplier"], "buyer": ["buyer_approver"], "bank": ["bank_operator"]}


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str
    roles: list[str] = field(default_factory=list)
    name: str = ""
    demo: bool = False

    def has(self, *roles: str) -> bool:
        return any(r in self.roles for r in roles)


DEMO_USERS = {
    "u_bakery_owner": Principal("u_bakery_owner", "biz_bakery", ["supplier"], "Bakery owner"),
    "u_mill_owner": Principal("u_mill_owner", "biz_mill", ["supplier"], "Mill owner"),
    "u_farmer": Principal("u_farmer", "biz_farmer", ["supplier"], "Farmer"),
    "u_market_approver": Principal("u_market_approver", "biz_market", ["buyer_approver"], "Market approver"),
    "u_city_approver": Principal("u_city_approver", "biz_city", ["buyer_approver"], "City approver"),
    "u_hotel_approver": Principal("u_hotel_approver", "biz_hotel", ["buyer_approver"], "Hotel approver"),
    "u_bank_operator": Principal("u_bank_operator", "bank", ["bank_operator"], "Bank operator"),
    "u_bank_analyst": Principal("u_bank_analyst", "bank", ["bank_analyst"], "Bank analyst (read-only)"),
}

_warned = False


def demo_login_enabled() -> bool:
    return os.environ.get("ENV", "").lower() != "prod" and os.environ.get("PAYOTO_DEMO_LOGIN", "").lower() != "off"


def protected_demo() -> bool:
    return os.environ.get("ENV", "").lower() == "prod" or any(
        os.environ.get(f"{provider}_MODE") == "sandbox" for provider in ("BOC", "JINIUS")
    )


def open_demo() -> bool:
    """PAYOTO_OPEN_DEMO=1: a public demo where the X-Acting-As header and key-less demo login are allowed."""
    return os.environ.get("PAYOTO_OPEN_DEMO", "").strip() == "1"


def acting_as_enabled() -> bool:
    """X-Acting-As (act as any company with no login) only in local development, never when protected,
    and only when PAYOTO_OPEN_DEMO=1 is set explicitly."""
    return not protected_demo() and open_demo()


def demo_bank_enabled() -> bool:
    """PAYOTO_DEMO_BANK: may the demo login sign in as bank staff.

    Explicit value wins (1/on/true/yes or 0/off/false/no). Unset: on only for local development, that is
    JINIUS_MODE and BOC_MODE both mock and ENV not prod. With either sandbox on, or in prod, it is off."""
    raw = os.environ.get("PAYOTO_DEMO_BANK")
    if raw is not None and raw.strip():
        return raw.strip().lower() not in ("0", "off", "false", "no")
    mocked = all(os.environ.get(f"{p}_MODE", "mock").strip().lower() == "mock" for p in ("JINIUS", "BOC"))
    return mocked and os.environ.get("ENV", "").lower() != "prod"


def secret_key() -> bytes:
    global _warned
    key = os.environ.get("PAYOTO_SECRET_KEY")
    if key:
        return key.encode()
    if protected_demo():
        raise AppError(503, "AUTH_NOT_CONFIGURED", "Configure the PAYOTO signing key")
    return _process_key()


_PROCESS_KEY: bytes | None = None


def _process_key() -> bytes:
    """No PAYOTO_SECRET_KEY: a random key made once per process (tokens die on restart), never a literal."""
    global _PROCESS_KEY, _warned
    if _PROCESS_KEY is None:
        _PROCESS_KEY = secrets.token_bytes(32)
    if not _warned:
        log.warning("PAYOTO_SECRET_KEY is not set: using a random key for this process. Tokens stop working "
                    "after a restart. Set it outside the demo.")
        _warned = True
    return _PROCESS_KEY


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str) -> str:
    return _b64(hmac.new(secret_key(), payload.encode(), hashlib.sha256).digest())


def issue_token(user: Principal, ttl: int = TOKEN_TTL_SECONDS, now: float | None = None, *, demo: bool = False) -> str:
    exp = int((time.time() if now is None else now) + ttl)
    body = {"user_id": user.user_id, "org_id": user.org_id, "roles": list(user.roles), "exp": exp}
    if demo:
        body["demo"] = True
    payload = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    return f"{payload}.{_sign(payload)}"


def _unauthenticated(message: str) -> AppError:
    return AppError(401, "UNAUTHENTICATED", message)


def verify_token(token: str, now: float | None = None) -> Principal:
    """Checks the signature first, then the expiry. Raises a 401 AppError when either fails."""
    payload, dot, signature = token.partition(".")
    if not dot or not hmac.compare_digest(_sign(payload), signature):
        raise _unauthenticated("Bad token signature")
    try:
        body = json.loads(_unb64(payload))
        user_id, org_id, roles, exp = body["user_id"], body["org_id"], list(body["roles"]), int(body["exp"])
    except (ValueError, KeyError, TypeError):
        raise _unauthenticated("Malformed token")
    if exp <= (time.time() if now is None else now):
        raise _unauthenticated("Token expired")
    known = DEMO_USERS.get(user_id)
    return Principal(user_id, org_id, roles, known.name if known else "", demo=body.get("demo") is True)


def principal_for_org(org_id: str, kind: str) -> Principal:
    """The X-Acting-As header: the whole company acts, with its default role."""
    return Principal(f"org:{org_id}", org_id, KIND_ROLES.get(kind, []), "")


def public(user: Principal) -> dict:
    return {"user_id": user.user_id, "org_id": user.org_id, "roles": list(user.roles), "name": user.name}
