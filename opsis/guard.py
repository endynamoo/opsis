"""Browser guards for a server that only listens on loopback.

Binding to 127.0.0.1 keeps the LAN out, not a web page the user has open in a
browser. Any page can send a form POST to `http://127.0.0.1:8765/...` without a
CORS preflight, and a page on a DNS name that later resolves to 127.0.0.1 can
read the answers. The app's own UI is same-origin, so it passes both checks;
curl, the tests and the worker send no browser headers and are allowed, because
running them already takes access to this machine.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _host_of(raw: str) -> tuple[str, int | None] | None:
    try:
        parts = urlsplit(f"//{raw.strip()}")
        return (parts.hostname or "").lower(), parts.port
    except ValueError:
        return None


def is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def host_ok(host_header: str, client: str) -> bool:
    """Refuse a rebound DNS name: a loopback client must address us by a loopback name.

    A client that is not on loopback (the test client) cannot be a rebinding page,
    so its Host is not checked.
    """
    if not is_loopback(client):
        return True
    parsed = _host_of(host_header)
    return parsed is not None and is_loopback(parsed[0])


def same_origin(headers) -> bool:
    """Whether an unsafe request came from this app rather than another site."""
    site = (headers.get("sec-fetch-site") or "").strip().lower()
    if site and site not in {"same-origin", "none"}:
        return False
    origin = (headers.get("origin") or "").strip()
    if not origin:
        return True
    if origin == "null":
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    header = _host_of(headers.get("host") or "")
    if not parts.hostname or header is None or not header[0]:
        return False
    try:
        origin_port = parts.port
    except ValueError:
        return False
    return parts.hostname.lower() == header[0] and origin_port == header[1]


def refusal(method: str, headers, client: str) -> str | None:
    """The reason to refuse this request, or None to let it through."""
    if not host_ok(headers.get("host") or "", client):
        return "Unexpected host header."
    if method.upper() not in SAFE_METHODS and not same_origin(headers):
        return "Refused: this request came from another site."
    return None
