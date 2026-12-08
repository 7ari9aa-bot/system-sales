"""Proxy-aware client IP — ONE implementation for every security decision.

The rate limiter, the login lockout, the IP allowlist and the audit trail
must all name the SAME client. They used not to: the middleware read
``X-Forwarded-For`` down to the trusted-proxy depth while the identity
routers read ``request.client.host`` — the proxy's own address behind
Northflank/Vercel — so the lockout keyed every user to one proxy IP (an
attacker could lock a victim out for everyone) and the IP allowlist
compared the proxy against the owner's list.
"""

from __future__ import annotations

import ipaddress

from starlette.requests import Request

from app.core.config import get_settings


def client_ip(request: Request, *, trusted_proxy_count: int | None = None) -> str:
    """Client IP that an attacker cannot freely rotate.

    Each of the TRUSTED_PROXY_COUNT proxies in front of this process APPENDS
    the peer it received the connection from, so the chain is::

        [attacker-injectable prefix ..., real-client, P1 ... P(N-1)]

    and the real client sits exactly N entries from the RIGHT. Anything
    further left was injected before the first trusted proxy saw the request;
    a chain SHORTER than N carries no trusted signature at all. In both cases
    the socket peer wins.

    Taking the LAST entry keyed every user behind a proxy CHAIN (e.g.
    Cloudflare → Vercel → app) to the inner proxy's edge IP and
    mass-throttled them; TRUSTED_PROXY_COUNT selects the correct hop.
    ``trusted_proxy_count`` overrides the setting (test injection point).
    """
    forwarded = request.headers.get("x-forwarded-for", "")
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
    return request.client.host if request.client else "unknown"


def ip_in_allowlist(client: str, allowlist: list) -> bool:
    """True when ``client`` matches an exact-IP or CIDR allowlist entry.

    The settings registry validates entries as IP-or-CIDR
    (``_validate_ip_or_cidr``), so the check must understand both — an
    exact string compare made every CIDR entry a silent lockout. A
    malformed client or entry never matches (fail closed).
    """
    try:
        address = ipaddress.ip_address(str(client).strip())
    except ValueError:
        return False
    for entry in allowlist or []:
        try:
            network = ipaddress.ip_network(str(entry).strip(), strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


__all__ = ["client_ip", "ip_in_allowlist"]
