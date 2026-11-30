"""Calls to outside services (Bank of Cyprus, Jinius): one place that turns every failure into a clean 502.

Every error raised here is an AppError(502, EXTERNAL_SERVICE_ERROR). Its `not_sent` attribute is True only
when we know the other side did not act on the request, so the caller may safely try again from scratch:
  - the connection was refused or the host name did not resolve (nothing reached the server), or
  - the server answered with a clear refusal (400, 401, 403, 404, 422): nothing was created.
A timeout, a dropped connection, a 5xx or an unreadable reply leave `not_sent` False: the request may have
been acted on, so the caller must check before sending it again.
"""
import http.client
import json
import logging
import socket
import urllib.error
import urllib.parse
import urllib.request

from app.shared.errors import AppError

REFUSED = {400, 401, 403, 404, 422}
log = logging.getLogger("payoto.outbound")


def error(message: str, not_sent: bool = False, status: int | None = None, detail: str = "") -> AppError:
    """A clean 502. `message` is a plain sentence for people; the other side's raw reply never goes in it.
    It stays on the error (upstream_status, upstream_detail) and in the server log."""
    e = AppError(502, "EXTERNAL_SERVICE_ERROR", message)
    e.not_sent = not_sent
    e.upstream_status = status
    e.upstream_detail = detail
    return e


def not_sent(e: Exception) -> bool:
    return bool(getattr(e, "not_sent", False))


def mark_not_sent(e: AppError) -> AppError:
    e.not_sent = True
    return e


def fetch(req: urllib.request.Request, timeout: float, label: str) -> bytes:
    """Send the request and return the raw reply. label is a short name for messages, e.g. 'Bank'."""
    what = f"{label} {req.get_method()} {urllib.parse.urlparse(req.full_url).path}"
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode(errors="replace")[:300]
        except Exception:
            detail = ""
        log.warning("%s returned %s: %s", what, e.code, detail)
        plain = (f"{label} refused the request (error {e.code}). Nothing was changed there."
                 if e.code in REFUSED else f"{label} had a problem with the request (error {e.code}). "
                                           "Check before trying again.")
        raise error(plain, not_sent=e.code in REFUSED, status=e.code, detail=detail) from None
    except urllib.error.URLError as e:
        reason = e.reason
        never_arrived = isinstance(reason, (ConnectionRefusedError, socket.gaierror))
        log.warning("%s failed: %s", what, reason)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise error(f"{label} did not answer in time. Check before trying again.") from None
        raise error(f"{label} could not be reached. Try again in a minute.", not_sent=never_arrived) from None
    except (TimeoutError, socket.timeout):
        log.warning("%s timed out", what)
        raise error(f"{label} did not answer in time. Check before trying again.") from None
    except (OSError, http.client.HTTPException) as e:
        log.warning("%s connection failed: %s", what, type(e).__name__)
        raise error(f"{label} connection failed. Check before trying again.") from None


def parse(raw: bytes, label: str):
    """The reply as JSON ({} when empty). Bad JSON is a clean 502, never a crash."""
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise error(f"{label} sent a reply that is not valid JSON") from None
