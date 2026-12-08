"""The one XFF-aware client-IP resolver.

The rate limiter solved this first; identity's IP allowlist and session
records kept reading the socket peer, which behind the Northflank/Vercel
proxies is the proxy's address — an allowlist that either blocks everyone
or, once the proxy is allowlisted to make it "work", admits everyone
(review team 3, S3-SEC-5). Every caller now shares this resolver; a
guard test forbids reading ``request.client`` anywhere else.
"""

from __future__ import annotations

from fastapi import Request

from app.core.config import get_settings


def client_ip(request: Request, *, trusted_proxy_count: int | None = None) -> str:
    """Client IP that an attacker cannot freely rotate.

    Each of the TRUSTED_PROXY_COUNT proxies in front of this process
    APPENDS the peer it received the connection from, so the chain is::

        [attacker-injectable prefix ..., real-client, P1 ... P(N-1)]

    and the real client sits exactly N entries from the RIGHT. Anything
    further left was injected before the first trusted proxy saw the
    request; a chain SHORTER than N carries no trusted signature at all.
    In both cases the socket peer wins.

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
