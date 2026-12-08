"""Browser-binding cookie for OAuth state (login / connect CSRF).

A signed state stops tampering; it does not stop an attacker minting a
state for their own account/tenant and getting a victim's browser to
complete the flow. The start step plants the state's nonce in this
HttpOnly cookie; the callback refuses a state whose nonce the returning
browser does not hold. Lives in core so both identity (Google sign-in)
and customers (Meta connect) use it without a new cross-module edge.
"""

from __future__ import annotations

import base64
import hashlib
import secrets

from fastapi import Request, Response

from app.core.config import get_settings

OAUTH_STATE_COOKIE = "oauth_state_nonce"


def _secure_flag() -> bool:
    s = get_settings()
    if s.auth_cookie_secure is None:
        return s.environment != "local"
    return s.auth_cookie_secure


def _samesite() -> str:
    # SameSite=None+Secure where the dashboard is cross-site (the Meta
    # start call is an XHR from the frontend origin and must be able to
    # SET this cookie; the callback is a top-level GET and sends it
    # either way). Local http gets Lax, which top-level callbacks send.
    # (Review team 3, S3-SEC-2; the landed Lax-only cookie could be
    # dropped as third-party on a cross-site dashboard.)
    return "none" if _secure_flag() else "lax"


def set_oauth_state_cookie(
    response: Response, nonce: str, *, path: str, max_age: int = 600
) -> None:
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        nonce,
        max_age=max_age,
        path=path,
        secure=_secure_flag(),
        samesite=_samesite(),
        httponly=True,
    )


def clear_oauth_state_cookie(response: Response, *, path: str) -> None:
    """Clear on EVERY callback outcome: the state is single-use
    (review team 3, S3-SEC-2), so a replayed callback in the same
    browser finds no cookie and is refused."""
    response.delete_cookie(
        OAUTH_STATE_COOKIE,
        path=path,
        secure=_secure_flag(),
        samesite=_samesite(),
    )


def _held_nonce(request: Request) -> str:
    held = request.cookies.get(OAUTH_STATE_COOKIE) or ""
    # Google's cookie value is "nonce.verifier" (PKCE rides along);
    # Meta's is the bare nonce.
    return held.partition(".")[0]


def oauth_state_cookie_matches(request: Request, claims: dict) -> bool:
    """True when this browser holds the nonce the signed state carries."""
    nonce = claims.get("nonce")
    held = _held_nonce(request)
    return bool(isinstance(nonce, str) and nonce and held and secrets.compare_digest(held, nonce))


def mint_pkce() -> tuple[str, str]:
    """(verifier, S256 challenge) for Google (RFC 7636; review team 3).

    The verifier lives only in the binding cookie; the challenge goes
    to Google and the verifier is presented at token exchange, binding
    the code to this browser too."""
    verifier = secrets.token_urlsafe(48)  # 64 chars, inside RFC 7636's 43..128
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def oauth_pkce_verifier(request: Request, claims: dict) -> str | None:
    """The PKCE verifier iff the state demands one and this browser
    holds it; "" when the flow has none; None = refuse the callback."""
    if not claims.get("pkce"):
        return ""
    held = request.cookies.get(OAUTH_STATE_COOKIE) or ""
    _nonce, _, verifier = held.partition(".")
    return verifier or None
