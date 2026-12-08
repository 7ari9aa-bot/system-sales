"""The one client-IP answer, shared by every gate that keys on an address.

The rate limiter learned this first (see ``app.core.middleware``): behind
the platform proxy the socket peer is the proxy, not the person, and
X-Forwarded-For is trusted only down to the configured trusted-proxy
depth. The login lockout, the IP allowlist, Turnstile and the audit trail
each read ``request.client.host`` on their own, so in production they all
keyed on the proxy's address — the allowlist could never match a real
shop IP, and every login failure landed in one shared bucket. One helper,
one answer.
"""

from __future__ import annotations

import ipaddress

from app.core.config import get_settings


def client_ip(request, *, trusted_proxy_count: int | None = None) -> str:
    """Client IP that an attacker cannot freely rotate.

    Each of the TRUSTED_PROXY_COUNT proxies in front of this process
    APPENDS the peer it received the connection from, so the real client
    sits exactly N entries from the RIGHT of X-Forwarded-For; anything
    further left was injected before the first trusted proxy saw the
    request, and a chain shorter than N carries no trusted signature at
    all. In both cases the socket peer wins.
    """
    headers = getattr(request, "headers", None) or {}
    forwarded = headers.get("x-forwarded-for", "") if hasattr(headers, "get") else ""
    if forwarded:
        trusted = (
            get_settings().trusted_proxy_count
            if trusted_proxy_count is None
            else trusted_proxy_count
        )
        if trusted >= 1:
            hops = [h.strip() for h in forwarded.split(",") if h.strip()]
            if len(hops) >= trusted and hops[-trusted]:
                return hops[-trusted]
    client = getattr(request, "client", None)
    return client.host if client else "unknown"


def ip_allowed(ip: str, allowlist) -> bool:
    """True when ``ip`` matches an allowlist entry (exact address or CIDR).

    The settings validator accepts CIDR entries (``_validate_ip_or_cidr``),
    so the gate must understand them — an exact-string compare made every
    CIDR entry a lockout. A malformed entry matches nothing; a malformed
    client address matches nothing either (fail closed).
    """
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    for entry in allowlist or []:
        if not isinstance(entry, str) or not entry.strip():
            continue
        try:
            network = ipaddress.ip_network(entry.strip(), strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


#: Review team 2 spelled the same check this way; one implementation.
ip_in_allowlist = ip_allowed
