"""Provider interface for email and push notification delivery.

The notification service stages ``notification.email`` / ``notification.push``
events in the outbox.  The delivery worker (``app.workers.notification_delivery_worker``)
consumes them and hands each to a provider adapter that talks to the outside
world.

Protocols (``EmailProvider``, ``PushProvider``) are the boundary.  Adapters:

* ``ResendEmailProvider`` — production email adapter for Resend
  (https://resend.com).  No real API key is stored here; the key comes from
  ``settings.resend_api_key`` at call time, exactly like the existing
  ``identity/email_delivery.py`` adapter.

* ``FakeEmailProvider`` / ``FakePushProvider`` — in-memory fakes for tests.
  They record every call so a test can assert "the email was sent" without
  touching the network.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

_RESEND_EMAILS_URL = "https://api.resend.com/emails"


class PermanentDeliveryError(RuntimeError):
    """The provider rejected this delivery in a way retrying cannot fix.

    4xx (except 429) means the request itself is wrong — bad address, bad
    payload, dead token. Retrying burns the attempt budget and delays the
    DLQ; the delivery worker maps this to the runtime's PermanentError.
    """


class InvalidPushTokenError(PermanentDeliveryError):
    """FCM says this device token is dead (UNREGISTERED / invalid).

    The token must be pruned, or every future notification repeats the
    failure. Subclass of PermanentDeliveryError: never retry this token.
    """


def is_permanent_http_status(status_code: int) -> bool:
    """4xx except 429 (rate limit) is permanent; 5xx/network is transient."""
    return 400 <= status_code < 500 and status_code != 429


class EmailProvider(Protocol):
    """Boundary for sending a notification email."""

    async def send(
        self, *, to: str, subject: str, body: str, idempotency_key: str | None = None
    ) -> None: ...


class PushProvider(Protocol):
    """Boundary for sending a push notification."""

    async def send(
        self, *, token: str, title: str, body: str, sound: str | None = None
    ) -> None: ...


# ──────────────────────────────────────────────────────────────────────
# Resend email adapter (production)
# ──────────────────────────────────────────────────────────────────────


class ResendEmailProvider:
    """Minimal Resend adapter for notification emails.

    Uses ``settings.resend_api_key`` and ``settings.email_from`` from the app
    config, the same credentials the account-recovery adapter
    (``identity/email_delivery.py``) uses.  When delivery is not configured the
    call is a no-op so the worker can still drain the outbox without errors.
    """

    def __init__(self, client_factory: type[httpx.AsyncClient] | None = None) -> None:
        self._client_factory = client_factory or httpx.AsyncClient

    async def send(
        self, *, to: str, subject: str, body: str, idempotency_key: str | None = None
    ) -> None:
        from app.core.config import get_settings

        settings = get_settings()
        if not settings.auth_email_delivery_configured:
            # F8: loud, and never log the recipient address.
            logger.warning("resend.not_configured — notification email NOT sent")
            return
        payload: dict[str, Any] = {
            "from": settings.email_from,
            "to": [to],
            "subject": subject,
            "text": body,
        }
        try:
            async with self._client_factory(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                headers = {"Authorization": f"Bearer {settings.resend_api_key}"}
                if idempotency_key:
                    # F8: a timeout-then-retry must not double-email; Resend
                    # dedupes on this key (Stripe-style idempotency).
                    headers["Idempotency-Key"] = idempotency_key
                response = await client.post(
                    _RESEND_EMAILS_URL,
                    headers=headers,
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise RuntimeError("resend network error") from exc
        if not response.is_success:
            if is_permanent_http_status(response.status_code):
                raise PermanentDeliveryError(
                    f"resend rejected delivery permanently (http {response.status_code})"
                )
            raise RuntimeError(f"resend rejected delivery (http {response.status_code})")


# ──────────────────────────────────────────────────────────────────────
# Fake providers (tests)
# ──────────────────────────────────────────────────────────────────────


@dataclass
class FakeEmailProvider:
    """In-memory email provider for tests.  Records every send."""

    sent: list[dict[str, str]] = field(default_factory=list)

    async def send(
        self, *, to: str, subject: str, body: str, idempotency_key: str | None = None
    ) -> None:
        self.sent.append(
            {"to": to, "subject": subject, "body": body, "idempotency_key": idempotency_key or ""}
        )


@dataclass
class FakePushProvider:
    """In-memory push provider for tests. Records every send."""

    sent: list[dict[str, str | None]] = field(default_factory=list)

    async def send(self, *, token: str, title: str, body: str, sound: str | None = None) -> None:
        self.sent.append({"token": token, "title": title, "body": body, "sound": sound})


# ──────────────────────────────────────────────────────────────────────
# FCM push adapter (production) — HTTP v1, NOT the legacy API.
# ──────────────────────────────────────────────────────────────────────
#
# VERDICT (gap 5, checked 2026-12-07): the legacy FCM HTTP API
# (``POST https://fcm.googleapis.com/fcm/send`` with a server key) is DEAD.
# Google deprecated it 20 June 2023, began shutting it down 22 July 2024,
# and the endpoint now answers 404 (verified by a live check 21 Oct 2026).
# The old adapter could never have delivered a push even with a token.
# The replacement is the FCM HTTP v1 API — ``POST
# https://fcm.googleapis.com/v1/projects/{project_id}/messages:send`` —
# authorized with a short-lived OAuth 2.0 access token minted from a
# Firebase service-account key (JSON), never with a server key.
#
# What the operator must provide (server-side env, same pattern as Resend):
# ``FCM_PROJECT_ID`` + ``FCM_SERVICE_ACCOUNT_JSON`` (the JSON key file's
# contents). Until both are set the provider is a no-op, exactly like the
# Resend adapter when email is unconfigured. The legacy ``FCM_SERVER_KEY``
# setting is kept as a config field for backwards compatibility but is no
# longer read by this adapter — a server key cannot authorize anything
# since the shutdown.

_FCM_V1_URL = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
_FCM_TOKEN_URL = "https://oauth2.googleapis.com/token"
_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


def _fcm_token_is_dead(response: Any) -> bool:
    """True when FCM v1 says the registration token itself is gone.

    UNREGISTERED (404) = app uninstalled / token rotated; INVALID_ARGUMENT
    with a token complaint = malformed token. Both mean prune, not retry.
    """
    if response.status_code == 404:
        return True
    try:
        error = (response.json() or {}).get("error") or {}
    except Exception:  # noqa: BLE001 — a non-JSON error body is not proof
        return False
    status = str(error.get("status") or "")
    if status == "UNREGISTERED":
        return True
    return status == "INVALID_ARGUMENT" and "token" in str(error.get("message") or "").lower()


class FCMPushProvider:
    """Firebase Cloud Messaging adapter over the HTTP v1 API.

    No credential lives in the class: the project id and the service-account
    JSON come from settings at call time. The OAuth access token is minted
    from the service account (RS256 JWT, ``google-auth``-free — PyJWT only)
    and cached in-memory until shortly before it expires. A
    ``token_factory`` may be injected (tests, or a deployment that mints
    tokens elsewhere); when given, the service-account JSON is never read.
    """

    def __init__(
        self,
        client_factory: type[httpx.AsyncClient] | None = None,
        token_factory: Any | None = None,
    ) -> None:
        self._client_factory = client_factory or httpx.AsyncClient
        self._token_factory = token_factory
        self._cached_token: str | None = None
        self._cached_token_expires_at: float = 0.0

    async def send(self, *, token: str, title: str, body: str, sound: str | None = None) -> None:
        from app.core.config import get_settings

        settings = get_settings()
        if not settings.fcm_configured:
            # F8: loud, and NEVER log the device token (it is a credential
            # for reaching that device).
            logger.warning("fcm.not_configured — push notification NOT sent")
            return
        access_token = await self._access_token(settings)
        message: dict[str, Any] = {
            "token": token,
            "notification": {"title": title, "body": body},
        }
        if sound:
            # The tone rides in data so the client (web service worker or
            # app) can play the channel's sound on arrival; v1 has no
            # cross-platform "sound" field, so data is the portable slot.
            message["data"] = {"sound": sound}
        try:
            async with self._client_factory(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                response = await client.post(
                    _FCM_V1_URL.format(project_id=settings.fcm_project_id),
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                    json={"message": message},
                )
        except httpx.HTTPError as exc:
            raise RuntimeError("fcm network error") from exc
        if not response.is_success:
            if _fcm_token_is_dead(response):
                raise InvalidPushTokenError(
                    f"fcm token unregistered/invalid (http {response.status_code})"
                )
            if is_permanent_http_status(response.status_code):
                raise PermanentDeliveryError(
                    f"fcm rejected delivery permanently (http {response.status_code})"
                )
            raise RuntimeError(f"fcm rejected delivery (http {response.status_code})")

    async def _access_token(self, settings: Any) -> str:
        """A live OAuth access token, minted or injected."""
        import time as _time

        if self._token_factory is not None:
            return await self._token_factory()
        if self._cached_token and _time.time() < self._cached_token_expires_at - 60:
            return self._cached_token
        import json as _json

        import jwt

        try:
            account = _json.loads(settings.fcm_service_account_json)
            private_key = account["private_key"]
            client_email = account["client_email"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("fcm service-account JSON is not usable") from exc
        now = int(_time.time())
        claims = {
            "iss": client_email,
            "sub": client_email,
            "aud": _FCM_TOKEN_URL,
            "scope": _FCM_SCOPE,
            "iat": now,
            "exp": now + 3600,
        }
        assertion = jwt.encode(claims, private_key, algorithm="RS256")
        try:
            async with self._client_factory(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                response = await client.post(
                    _FCM_TOKEN_URL,
                    data={
                        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                        "assertion": assertion,
                    },
                )
        except httpx.HTTPError as exc:
            raise RuntimeError("fcm token network error") from exc
        if not response.is_success:
            raise RuntimeError(f"fcm token exchange rejected (http {response.status_code})")
        data = response.json()
        token = data.get("access_token")
        if not token:
            raise RuntimeError("fcm token exchange returned no access_token")
        self._cached_token = token
        self._cached_token_expires_at = now + int(data.get("expires_in", 3600))
        return token
