"""Login routes under /api/v1/auth: demo login (guided demo), Jinius and bank staff sign-in (real app).
Tokens are signed in app/shared/auth.py."""
import os
from urllib.parse import quote
from hmac import compare_digest

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr

from app.core.api import principal
from app.core.store import ORGS
from app.shared import jinius_login, staff
from app.shared.auth import DEMO_USERS, demo_bank_enabled, open_demo, Principal, demo_login_enabled, issue_token, protected_demo, public
from app.shared.errors import AppError, not_found
from app.shared.net import is_local, public_base

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


class DemoLogin(BaseModel):
    user_id: str = Field(description="One of the ids from GET /api/v1/auth/demo-users",
                         examples=["u_bakery_owner"])
    access_key: SecretStr | None = None


@router.get("/demo-users", summary="People you can log in as",
            description="Each user belongs to one company and has one role. The bank analyst is read-only.")
def demo_users():
    return [public(u) for u in DEMO_USERS.values()]


@router.post("/demo-login", summary="Log in as a demo user, get a token",
             description="Returns a signed token valid for 8 hours. Send it as "
                         "`Authorization: Bearer <token>` (or paste it into Swagger's Authorize button). "
                         "Turned off (404) when ENV=prod.",
             responses={404: {"description": "Unknown user, or demo login is off in prod"}})
def demo_login(body: DemoLogin, request: Request):
    if not demo_login_enabled():
        raise AppError(404, "NOT_FOUND", "Demo login is off")
    # On the demo laptop itself (browser and server on the same machine) no access key is needed.
    # Anyone reaching the server from another device or through a host still needs it, unless the
    # host sets PAYOTO_OPEN_DEMO=1 (a public hackathon demo: anyone with the URL can log in).
    if protected_demo() and not is_local(request) and not open_demo():
        configured = os.environ.get("PAYOTO_DEMO_ACCESS_KEY")
        supplied = body.access_key.get_secret_value() if body.access_key else ""
        if not configured or not compare_digest(configured.encode(), supplied.encode()):
            raise AppError(401, "UNAUTHENTICATED", "A valid sandbox demo access key is required")
    user = DEMO_USERS.get(body.user_id)
    if user is None:
        raise not_found("Demo user")
    if user.org_id == "bank" and not demo_bank_enabled():
        raise AppError(403, "FORBIDDEN", "Demo login as bank staff is off (PAYOTO_DEMO_BANK)")
    return {"token": issue_token(user, demo=True), "token_type": "bearer", "user": public(user)}


@router.get("/me", summary="Who the token (or X-Acting-As) says I am",
            responses={401: {"description": "Missing, tampered or expired token"}})
def me(user: Principal = Depends(principal)):
    return public(user)


@router.get("/device-link", summary="Link that lets a phone log in (demo laptop only)",
            description="Only answers a browser on the demo laptop itself. Returns the URL to open on a phone "
                        "(as a QR code) so the phone stores the demo access key once and can then open NFC "
                        "tag links. Without PAYOTO_DEMO_ACCESS_KEY, or outside live mode, no key is needed "
                        "and key_required is false.",
            responses={403: {"description": "Called from another device"}})
def device_link(request: Request):
    if not is_local(request):
        raise AppError(403, "FORBIDDEN", "Open this on the demo laptop itself")
    base = public_base(request)
    key = os.environ.get("PAYOTO_DEMO_ACCESS_KEY", "")
    if not protected_demo():
        return {"url": f"{base}/ui/", "key_required": False, "base": base}
    if not key:
        return {"url": None, "key_required": True, "base": base,
                "message": "Set PAYOTO_DEMO_ACCESS_KEY before starting the server so a phone can log in"}
    # The key rides in the fragment (#unlock=). Browsers never send a fragment to the server, so the
    # key stays out of the access log.
    return {"url": f"{base}/ui/#unlock={quote(key, safe='')}", "key_required": True, "base": base}


# ---- Real app sign-in -------------------------------------------------------------------------------

class JiniusSignIn(BaseModel):
    email: str = Field(min_length=3, max_length=254, description="The Jinius account's email")
    password: SecretStr = Field(description="The Jinius password. Passed once to Jinius, never stored.")


class JiniusChoice(BaseModel):
    ticket: str = Field(min_length=10, max_length=100, description="From POST /auth/jinius")
    org_id: str = Field(description="One of the companies that call returned")


class StaffSignIn(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: SecretStr


def _client(request: Request) -> str:
    return "ip:" + (request.client.host if request.client else "?")


def _session(user: Principal, via: str, login: str) -> dict:
    return {"token": issue_token(user), "token_type": "bearer", "user": public(user), "via": via,
            "login": login, "org_name": "Bank of Cyprus" if user.org_id == "bank" else ORGS.get(user.org_id, {}).get("name", user.org_id)}


@router.post("/jinius", summary="Sign in with Jinius: check the password with Jinius, list your companies",
             description="Passes the email and password once to the Jinius login server and keeps neither. "
                         "Returns the companies Jinius lists for this person, marked with the PAYOTO company "
                         "each one is, and a ticket valid for 5 minutes to pick one with POST /auth/jinius/select. "
                         "Five failed attempts per address or account lock sign-in for 5 minutes.",
             responses={401: {"description": "Jinius rejected the login"}, 429: {"description": "Too many failures"},
                        502: {"description": "Jinius is not answering"}})
def jinius_sign_in(body: JiniusSignIn, request: Request):
    email = body.email.strip().lower()
    keys = (_client(request), "jinius:" + email)
    jinius_login.check_rate(*keys)
    try:
        token = jinius_login.password_token(email, body.password.get_secret_value())
    except AppError as e:
        if e.status == 401:
            jinius_login.note_failure(*keys)
        raise
    choices = jinius_login.match(jinius_login.companies(token), ORGS, DEMO_USERS)
    del token  # not kept: PAYOTO acts with its own per-company Jinius clients, not as this person
    return {"ticket": jinius_login.new_ticket(email, choices), "email": email, "companies": choices}


@router.post("/jinius/select", summary="Pick the company to work as, get a PAYOTO session",
             responses={401: {"description": "Ticket unknown or expired"},
                        403: {"description": "Jinius does not list this company for you"}})
def jinius_select(body: JiniusChoice):
    user_id, email = jinius_login.redeem(body.ticket, body.org_id)
    return _session(DEMO_USERS[user_id], "jinius", email)


@router.get("/staff/enabled", summary="Whether bank staff sign-in is set up on this server")
def staff_enabled():
    return {"enabled": staff.configured()}


@router.post("/staff", summary="Bank staff sign-in",
             description="Checks the username and password against PAYOTO_STAFF_FILE (salted PBKDF2 hashes). "
                         "Operators can act; analysts are read-only.",
             responses={401: {"description": "Wrong username or password"}, 429: {"description": "Too many failures"},
                        503: {"description": "No staff accounts are set up"}})
def staff_sign_in(body: StaffSignIn, request: Request):
    if not staff.configured():
        raise AppError(503, "STAFF_NOT_CONFIGURED", "Bank staff sign-in is not set up on this server")
    username = body.username.strip().lower()
    keys = (_client(request), "staff:" + username)
    jinius_login.check_rate(*keys)
    user_id = staff.check(username, body.password.get_secret_value())
    if not user_id:
        jinius_login.note_failure(*keys)
        raise AppError(401, "UNAUTHENTICATED", "Wrong username or password")
    return _session(DEMO_USERS[user_id], "staff", username)
