"""Google OAuth social sign-in routes.

The flow:
1. Frontend links to GET /auth/google/authorize → 302 to Google consent
2. User consents on Google → 302 back to GET /auth/google/callback?code=...
3. Backend exchanges the code for the profile and hands the *proven* address to
   ``AuthService.login_with_google``, which applies the same gates as a password
   login (workspace state, MFA, session recording) and creates a full workspace
   for a brand-new address.

The CSRF ``state`` is a short-lived signed token (not an in-memory dict) so the
flow survives several API instances and restarts. It also carries the things
that must survive the round trip to Google: where to send the user afterwards,
which website visitor this is (for the owner-console signup funnel), and — for
a brand-new account — the store/brand name the person typed on the sign-up
page. The name has to travel with the flow because the callback is what
creates the account, and a store is never named after the email address:
Slack asks for the workspace name after Google sign-in rather than skipping
the step, and a Google sign-up with no store name is refused the same way.
"""

from __future__ import annotations

import logging
import re
import secrets
from urllib.parse import parse_qsl, quote, urlencode, urlparse

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from app.core import oauth_cookie
from app.core.config import get_settings
from app.core.errors import PermissionDeniedError, ValidationError
from app.core.security import create_oauth_state_token, decode_token
from app.modules.identity import cookies
from app.modules.identity import service as service
from app.modules.identity.deps import DbSession
from app.modules.identity.routers._deps import _client_meta
from app.modules.identity.service import GoogleMfaRequired

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

_PROVIDER = "google"
_DEFAULT_LANDING = "/dashboard"
_VISITOR_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
# Same shape as RegisterRequest.plan_code: a malformed code is dropped.
_PLAN_CODE_RE = re.compile(r"[a-z0-9-]{1,31}")


def _google_config() -> tuple[str, str]:
    settings = get_settings()
    return settings.google_client_id, settings.google_client_secret


def _public_base() -> str | None:
    """The configured public origin (API_PUBLIC_BASE_URL), or None if unset or unsafe.

    The callback URL must match, character for character, the one registered in Google Cloud.
    Behind a proxy the Host the app sees is the platform's internal address, and a client-controlled
    Host header is not something to build a redirect from, so the configured origin wins.
    """
    base = (get_settings().api_public_base_url or "").strip().rstrip("/")
    parsed = urlparse(base)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return None
    return base


def _redirect_uri(request: Request) -> str:
    base = _public_base()
    if base is None:  # local development: no public origin configured
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("host") or request.url.netloc
        base = f"{proto}://{host}"
    return f"{base}/api/v1/auth/google/callback"


def safe_return_to(raw: str | None) -> str:
    """A same-origin path or the dashboard. Mirrors frontend ``safeReturnTo``.

    ``//evil.com`` and ``/\\evil.com`` look like paths but browsers treat them as
    another host, so only a single leading slash with no backslash is allowed.
    """
    if not raw or not raw.startswith("/") or raw.startswith("//") or "\\" in raw:
        return _DEFAULT_LANDING
    if any(ord(ch) < 0x20 for ch in raw) or len(raw) > 512:
        return _DEFAULT_LANDING
    return raw


def _login_error(code: str) -> RedirectResponse:
    return RedirectResponse(url=f"/login?error={quote(code)}", status_code=302)


def state_cookie_matches(request: Request, claims: dict) -> bool:
    """The state must belong to THIS browser, not just be well-signed.

    A signed state alone stops tampering; it does not stop login CSRF —
    an attacker starts the flow with their own Google account, captures
    the callback URL, and a victim opening it is signed into the
    attacker's store. The authorize step plants the nonce in an
    HttpOnly cookie; only the browser that started the flow holds it.
    """
    return cookies.oauth_state_cookie_matches(request, claims)


def _register_error(code: str) -> RedirectResponse:
    """The sign-UP page, not the sign-in page (round 5, UX-M3): a Google
    sign-up that fails for want of a store name lands where the name is
    supplied — /login has no name field, only a footer link back, and the
    typed name died with the OAuth state, so the old redirect looped."""
    return RedirectResponse(url=f"/register?error={quote(code)}", status_code=302)


def _with_google_marker(url: str) -> str:
    """Append the one-time ``google_signed_in=1`` proof to the success redirect.

    The frontend consumes it once on landing and clears the stored
    workspace scope only then: by that point the session is proven (the
    auth cookies are set and /auth/me answers), and a returning session —
    which lands with no marker — never wipes its remembered workspace.
    Error and MFA paths never carry it, so a failed Google attempt clears
    nothing. Any existing query survives; a stale marker is replaced, not
    duplicated.
    """
    parsed = urlparse(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key != "google_signed_in"
    ]
    query.append(("google_signed_in", "1"))
    return parsed._replace(query=urlencode(query)).geturl()


@router.get("/auth/google/authorize")
async def google_authorize(
    request: Request,
    returnTo: str = "",
    visitor_id: str = "",
    shop_name: str = "",
    # The app the person chose before the round trip, carried through the
    # signed state so it still applies when the callback creates the
    # account: the vertical (app card), the plan card, and the country.
    # Each is validated like every other claim — a value that is not live
    # is dropped, never invented — so a stale card link cannot create an
    # app the product does not ship.
    vertical: str = "",
    plan_code: str = "",
    country_code: str = "",
) -> RedirectResponse:
    """Redirect the browser to Google's consent screen."""
    client_id, _ = _google_config()
    if not client_id:
        return _login_error("google_not_configured")

    # The store name a new account will be created under, typed on the
    # sign-up page before the round trip. Cleaned and capped like any other
    # claim: a malformed value is dropped, never invented — and a missing one
    # is refused at the callback, not replaced by the email address.
    cleaned_shop = " ".join((shop_name or "").split())[:255] or None
    from app.core.country import SUPPORTED_COUNTRIES
    from app.core.verticals import is_live_vertical

    cleaned_vertical = (vertical or "").strip().lower()
    nonce = secrets.token_urlsafe(32)
    # PKCE S256 (review team 3, S3-SEC-2): the verifier rides in the
    # binding cookie, the challenge goes to Google.
    verifier, challenge = oauth_cookie.mint_pkce()
    claims = {
        "provider": _PROVIDER,
        "nonce": nonce,
        "pkce": True,
        "return_to": safe_return_to(returnTo),
        # Same rule as /auth/register: a malformed id is dropped, never invented.
        "visitor_id": visitor_id if _VISITOR_ID.fullmatch(visitor_id or "") else None,
        "shop_name": cleaned_shop,
        "vertical": cleaned_vertical if is_live_vertical(cleaned_vertical) else None,
        "plan_code": (
            plan_code.strip().lower()
            if _PLAN_CODE_RE.fullmatch(plan_code.strip().lower() or "")
            else None
        ),
        "country_code": (
            country_code.strip().upper()
            if country_code.strip().upper() in SUPPORTED_COUNTRIES
            else None
        ),
    }
    state = create_oauth_state_token(_PROVIDER, claims, ttl_seconds=600)
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": _redirect_uri(request),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    response = RedirectResponse(url=f"{_GOOGLE_AUTH_URL}?{query}", status_code=302)
    cookies.set_oauth_state_cookie(response, f"{nonce}.{verifier}")
    return response


@router.get("/auth/google/callback")
async def google_callback(
    request: Request,
    session: DbSession,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    response = await _google_callback(request, session, code=code, state=state, error=error)
    # Single-use state (review team 3, S3-SEC-2): clear the binding
    # cookie on EVERY outcome, not just success, so the same
    # code+state cannot be replayed in this browser.
    cookies.clear_oauth_state_cookie(response)
    return response


async def _google_callback(
    request: Request,
    session: DbSession,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """Handle Google's redirect: exchange the code, then sign in through the service."""
    if error:
        return _login_error("google_denied")
    if not code or not state:
        return _login_error("google_invalid_state")
    try:
        claims = decode_token(state)
    except Exception:
        return _login_error("google_invalid_state")
    if claims.get("type") != "oauth_state" or claims.get("provider") != _PROVIDER:
        return _login_error("google_invalid_state")
    if not state_cookie_matches(request, claims):
        return _login_error("google_invalid_state")
    verifier = oauth_cookie.oauth_pkce_verifier(request, claims)
    if verifier is None:
        return _login_error("google_invalid_state")

    client_id, client_secret = _google_config()
    if not client_id or not client_secret:
        return _login_error("google_not_configured")

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            token_data = {
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": _redirect_uri(request),
                "grant_type": "authorization_code",
            }
            if verifier:
                token_data["code_verifier"] = verifier
            token_res = await client.post(_GOOGLE_TOKEN_URL, data=token_data)
            if token_res.status_code != 200:
                return _login_error("google_token_exchange")
            access_token = token_res.json().get("access_token")
            if not access_token:
                return _login_error("google_no_token")

            profile_res = await client.get(
                _GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
            )
            if profile_res.status_code != 200:
                return _login_error("google_profile")
            profile = profile_res.json()

    except httpx.HTTPError:
        # Google unreachable or answering garbage: a retry is the right advice, not a JSON 500.
        logger.warning("google_callback.network_error", exc_info=True)
        return _login_error("google_token_exchange")

    email = (profile.get("email") or "").strip()
    if not email:
        return _login_error("google_no_email")

    user_agent, ip = _client_meta(request)
    try:
        pair, _user, _tenant_id = await service.AuthService.login_with_google(
            session,
            email=email,
            # OIDC userinfo says `email_verified`; the old v2 endpoint said
            # `verified_email`. Accept only an explicit true.
            email_verified=profile.get("email_verified") is True,
            tenant_name=claims.get("shop_name"),
            full_name=(profile.get("name") or None),
            visitor_id=claims.get("visitor_id"),
            vertical=claims.get("vertical"),
            plan_code=claims.get("plan_code"),
            country_code=claims.get("country_code"),
            user_agent=user_agent,
            ip=ip,
        )
    except GoogleMfaRequired:
        return _login_error("google_mfa_required")
    except ValidationError:
        # A brand-new Google address with no store name: register refuses
        # rather than naming the store after the email, and the sign-up page
        # is where the name is supplied.
        return _register_error("google_store_name_required")
    except PermissionDeniedError as exc:
        reason = str(exc)
        if "not verified" in reason:
            return _login_error("google_email_unverified")
        return _login_error("google_account_unavailable")
    except Exception as exc:
        # Anything else is OUR failure (a database or provisioning error while creating or
        # reading the account), not the user's. It used to surface as a bare JSON 500 on a page
        # with no way back. Log it the way the global handler does, so the request id on the
        # screen finds the traceback, and send the person back to the login page.
        #
        # The rollback is not optional: `get_db` commits when the route returns normally, so a
        # swallowed error would otherwise commit a half-created workspace.
        await session.rollback()
        logger.error(
            "unhandled_error",
            extra={
                "path": request.url.path,
                "error": exc.__class__.__name__,
                "request_id": getattr(request.state, "request_id", None),
            },
            exc_info=exc,
        )
        return _login_error("google_failed")

    response = RedirectResponse(
        url=_with_google_marker(safe_return_to(claims.get("return_to"))), status_code=302
    )
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    response.headers["Cache-Control"] = "no-store"
    return response
