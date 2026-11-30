"""Sign in with Jinius, for the real app.

1. The person types their Jinius email and password. PAYOTO passes them once to the Jinius login server
   (Keycloak, realm platform-integration, the Jinius portal's own client) and keeps neither.
2. With the Jinius token it asks Jinius which companies this person can act for
   (LegalEntityServiceOrchestration/GetLegalEntityOptionsByUserId), then drops the token.
3. The person picks one of those companies that is on PAYOTO; PAYOTO issues its own session token.

Why a password and not a redirect: the Jinius sandbox accepts redirects only to the Jinius portal's own
addresses and has the device flow switched off, so a third-party app cannot use either today. In
production Jinius would register PAYOTO as a client and this becomes an OpenID Connect redirect: the
password then never reaches PAYOTO. Standard library only.
"""
import os
import re
import secrets
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import json

from app.shared.errors import AppError

BASE = os.environ.get("JINIUS_PORTAL_BASE", "https://b2b.integration.platform.cy")
REALM = "platform-integration"
CLIENT_ID = "b2b-portal-client"
PKG = "cy.jinius.b2b_orchestration.v1"
TIMEOUT = 15
TICKET_TTL = 300  # seconds to pick a company after a good password

_lock = threading.Lock()
_tickets: dict[str, dict] = {}


def _post(url: str, data: bytes, headers: dict) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (fixed https host)
        return r.read(), dict(r.headers)


def password_token(email: str, password: str) -> str:
    """Jinius access token, or a 401 AppError when Jinius rejects the login."""
    form = urllib.parse.urlencode({"grant_type": "password", "client_id": CLIENT_ID, "scope": "openid",
                                   "username": email, "password": password}).encode()
    try:
        body, _ = _post(f"{BASE}/auth/realms/{REALM}/protocol/openid-connect/token", form,
                        {"Content-Type": "application/x-www-form-urlencoded"})
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):
            raise AppError(401, "JINIUS_LOGIN_FAILED", "Jinius did not accept this email and password")
        raise AppError(502, "JINIUS_UNAVAILABLE", f"Jinius sign-in is not answering ({e.code})")
    except (urllib.error.URLError, TimeoutError):
        raise AppError(502, "JINIUS_UNAVAILABLE", "Jinius sign-in is not answering")
    return json.loads(body)["access_token"]


def _fields(buf: bytes):
    """Minimal protobuf reader: yields (field number, wire type, value) for varint and bytes fields."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            val, i = _varint(buf, i)
        elif wt == 2:
            n, i = _varint(buf, i)
            val, i = buf[i:i + n], i + n
        elif wt == 5:
            val, i = buf[i:i + 4], i + 4
        elif wt == 1:
            val, i = buf[i:i + 8], i + 8
        else:
            raise ValueError("unsupported wire type")
        yield num, wt, val


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def parse_companies(msg: bytes) -> list[dict]:
    """GetLegalEntityOptionsByUserIdQueryResponse: 1 = repeated {1 id, 2 name, 3 status}."""
    out = []
    for num, wt, val in _fields(msg):
        if num == 1 and wt == 2:
            item = {"id": "", "name": "", "status": 0}
            for n, w, v in _fields(val):
                if n == 1 and w == 2:
                    item["id"] = v.decode()
                elif n == 2 and w == 2:
                    item["name"] = v.decode()
                elif n == 3 and w == 0:
                    item["status"] = v
            out.append(item)
    return out


def companies(token: str) -> list[dict]:
    """The companies Jinius says this person can act for."""
    headers = {"authorization": "Bearer " + token, "content-type": "application/grpc-web+proto",
               "x-grpc-web": "1", "x-user-agent": "grpc-web-javascript/0.1"}
    url = f"{BASE}/api/{PKG}.LegalEntityServiceOrchestration/GetLegalEntityOptionsByUserId"
    try:
        raw, resp_headers = _post(url, b"\x00\x00\x00\x00\x00", headers)  # one empty request frame
    except (urllib.error.URLError, TimeoutError):
        raise AppError(502, "JINIUS_UNAVAILABLE", "Jinius did not return your companies")
    status = {k.lower(): v for k, v in resp_headers.items()}.get("grpc-status")
    i, msg = 0, b""
    while i + 5 <= len(raw):
        flag, n = raw[i], struct.unpack(">I", raw[i + 1:i + 5])[0]
        chunk, i = raw[i + 5:i + 5 + n], i + 5 + n
        if flag & 0x80:
            m = re.search(rb"grpc-status:\s*(\d+)", chunk)
            status = m.group(1).decode() if m else status
        else:
            msg = chunk
    if status not in (None, "0"):
        raise AppError(502, "JINIUS_UNAVAILABLE", "Jinius did not return your companies")
    return parse_companies(msg)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def match(jinius_companies: list[dict], orgs: dict, users: dict) -> list[dict]:
    """Pair each Jinius company with the PAYOTO company of the same name and that company's user."""
    by_name = {_norm(o["name"]): oid for oid, o in orgs.items() if o.get("kind") in ("sme", "buyer")}
    out = []
    for c in jinius_companies:
        org_id = by_name.get(_norm(c["name"]))
        user = next((u for u in users.values() if u.org_id == org_id), None) if org_id else None
        out.append({"name": c["name"], "org_id": org_id if user else None,
                    "user_id": user.user_id if user else None,
                    "kind": orgs[org_id]["kind"] if user else None})
    return out


def new_ticket(email: str, choices: list[dict]) -> str:
    ticket = secrets.token_urlsafe(24)
    now = time.time()
    with _lock:
        for k in [k for k, t in _tickets.items() if t["exp"] < now]:
            del _tickets[k]
        _tickets[ticket] = {"email": email, "users": {c["org_id"]: c["user_id"] for c in choices if c["org_id"]},
                            "exp": now + TICKET_TTL}
    return ticket


def redeem(ticket: str, org_id: str) -> tuple[str, str]:
    """(user_id, email) for a company this ticket may act for. Single use."""
    with _lock:
        t = _tickets.pop(ticket, None)
    if not t or t["exp"] < time.time():
        raise AppError(401, "SIGN_IN_EXPIRED", "Sign in again: the company choice timed out")
    user_id = t["users"].get(org_id)
    if not user_id:
        raise AppError(403, "FORBIDDEN", "Jinius does not list this company for your account")
    return user_id, t["email"]


# Failed sign-ins per client address and per account, to slow down password guessing.
_fails: dict[str, list[float]] = {}
MAX_FAILS, WINDOW = 5, 300


def check_rate(*keys: str) -> None:
    now = time.time()
    with _lock:
        for k in keys:
            recent = [t for t in _fails.get(k, []) if now - t < WINDOW]
            _fails[k] = recent
            if len(recent) >= MAX_FAILS:
                raise AppError(429, "TOO_MANY_ATTEMPTS", "Too many failed sign-ins. Wait five minutes and try again.")


def note_failure(*keys: str) -> None:
    with _lock:
        for k in keys:
            _fails.setdefault(k, []).append(time.time())


def reset_for_tests() -> None:
    with _lock:
        _tickets.clear()
        _fails.clear()
