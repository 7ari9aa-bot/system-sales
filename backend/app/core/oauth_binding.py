"""Browser binding for OAuth authorization flows (RFC 9700 §4.7).

A signed ``state`` token proves only "we minted this sometime" — any
browser presenting code+state could complete the flow, which is login
CSRF (victim signed in as the attacker) for Google and forced channel
linking for Meta. The established pattern (RFC 9700, OWASP OAuth cheat
sheet): mint a ≥128-bit random nonce per flow, keep it in an HttpOnly
cookie in the browser that STARTED the flow, embed only its hash in the
signed state, compare exactly at the callback, and clear the cookie so
the state is single-use. For Google, PKCE (RFC 7636, S256) rides along:
the verifier lives in the same cookie, the challenge goes to Google, and
the verifier is presented at token exchange, binding the code to this
browser too. Meta's manual login dialog does not document PKCE for the
server flow, so Meta gets the nonce binding only.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass

from fastapi import Request, Response

from app.core.config import get_settings

OAUTH_BINDING_COOKIE = "oauth_binding"
#: The state claim carrying sha256(nonce) — never the nonce itself, so a
#: leaked state URL does not reveal the cookie value that must match it.
BINDING_CLAIM = "bh"


@dataclass(frozen=True, slots=True)
class Binding:
    cookie_value: str
    claim_hash: str
    code_challenge: str | None = None


def _hash_nonce(nonce: str) -> str:
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def mint_binding(*, with_pkce: bool = False) -> Binding:
    """One fresh binding: 256-bit nonce (+ PKCE verifier when asked)."""
    nonce = secrets.token_urlsafe(32)
    if not with_pkce:
        return Binding(cookie_value=nonce, claim_hash=_hash_nonce(nonce))
    verifier = secrets.token_urlsafe(48)  # 64 chars, inside RFC 7636's 43..128
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return Binding(
        cookie_value=f"{nonce}.{verifier}",
        claim_hash=_hash_nonce(nonce),
        code_challenge=challenge,
    )


def verify_binding(request: Request, claims: dict) -> str | None:
    """The PKCE verifier ("" when the flow has none) iff this browser
    started the flow the state was minted for; None on any mismatch —
    missing cookie, missing claim, or a nonce that does not hash to the
    claim. Callers must refuse the callback on None and clear the cookie
    either way (single-use)."""
    expected = claims.get(BINDING_CLAIM)
    raw = request.cookies.get(OAUTH_BINDING_COOKIE) or ""
    if not expected or not raw:
        return None
    nonce, _, verifier = raw.partition(".")
    if not secrets.compare_digest(_hash_nonce(nonce), str(expected)):
        return None
    return verifier


def _secure_flag() -> bool:
    s = get_settings()
    if s.auth_cookie_secure is None:
        return s.environment != "local"
    return s.auth_cookie_secure


def _cookie_kwargs(path: str) -> dict:
    secure = _secure_flag()
    return {
        "path": path,
        "secure": secure,
        # SameSite=None+Secure where the dashboard is cross-site (the Meta
        # start call is an XHR from the frontend origin and must be able
        # to SET this cookie; the callback is a top-level GET and sends it
        # either way). Local http gets Lax, which top-level callbacks send.
        "samesite": "none" if secure else "lax",
        "httponly": True,
    }


def set_binding_cookie(response: Response, binding: Binding, *, path: str, max_age: int) -> None:
    response.set_cookie(
        OAUTH_BINDING_COOKIE, binding.cookie_value, max_age=max_age, **_cookie_kwargs(path)
    )


def clear_binding_cookie(response: Response, *, path: str) -> None:
    response.delete_cookie(OAUTH_BINDING_COOKIE, **_cookie_kwargs(path))
