"""Browser-binding cookie for OAuth state (login / connect CSRF).

A signed state stops tampering; it does not stop an attacker minting a
state for their own account/tenant and getting a victim's browser to
complete the flow. The start step plants the state's nonce in this
HttpOnly cookie; the callback refuses a state whose nonce the returning
browser does not hold. Lives in core so both identity (Google sign-in)
and customers (Meta connect) use it without a new cross-module edge.
"""

from __future__ import annotations

import secrets

from fastapi import Request, Response

from app.core.config import get_settings

OAUTH_STATE_COOKIE = "oauth_state_nonce"


def _secure_flag() -> bool:
    s = get_settings()
    if s.auth_cookie_secure is None:
        return s.environment != "local"
    return s.auth_cookie_secure


def set_oauth_state_cookie(
    response: Response, nonce: str, *, path: str, max_age: int = 600
) -> None:
    """SameSite=Lax: the callback is a top-level GET navigation from the
    provider, which Lax cookies ride, while a cross-site POST or
    subresource fetch never carries it."""
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        nonce,
        max_age=max_age,
        path=path,
        secure=_secure_flag(),
        samesite="lax",
        httponly=True,
    )


def clear_oauth_state_cookie(response: Response, *, path: str) -> None:
    response.delete_cookie(
        OAUTH_STATE_COOKIE,
        path=path,
        secure=_secure_flag(),
        samesite="lax",
    )


def oauth_state_cookie_matches(request: Request, claims: dict) -> bool:
    """True when this browser holds the nonce the signed state carries."""
    nonce = claims.get("nonce")
    held = request.cookies.get(OAUTH_STATE_COOKIE)
    return bool(isinstance(nonce, str) and nonce and held and secrets.compare_digest(held, nonce))
