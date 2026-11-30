"""Where a phone on the same network can reach this server, for NFC tag links."""
import os
import socket

from fastapi import Request

LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")


def is_local(request: Request) -> bool:
    """The caller is on this machine (browser and server on the demo laptop).

    Loopback, or the laptop opening itself through its own network address: then the connection's
    source and destination addresses are the same.
    """
    if request.client is None:
        return False
    # Behind a proxy (Azure) uvicorn takes client.host from X-Forwarded-For, which the visitor can write.
    # A request that came through any proxy is never the laptop itself.
    if any(h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip")):
        return False
    if request.client.host in ("127.0.0.1", "::1"):
        return True
    server = request.scope.get("server")
    return bool(server) and server[0] == request.client.host


def lan_ip() -> str | None:
    """This machine's address on the local network. Connecting a UDP socket sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))  # TEST-NET-1, never routed
            return s.getsockname()[0]
    except OSError:
        return None


def public_base(request: Request) -> str:
    """Base URL to put on a tag. PAYOTO_PUBLIC_URL wins; a localhost request gets the LAN address."""
    configured = os.environ.get("PAYOTO_PUBLIC_URL", "").strip().rstrip("/")
    if configured:
        return configured
    if (request.url.hostname or "") in LOCAL_HOSTS:
        ip = lan_ip()
        if ip:
            port = request.url.port
            return f"{request.url.scheme}://{ip}" + (f":{port}" if port else "")
    return str(request.base_url).rstrip("/")
