"""The provider seam: FIHRIST decides what to send, a provider only delivers it.

Every message the platform sends leaves through an :class:`EmailProvider`, never
through a direct HTTP call from a queue consumer. The reason is not elegance: the
day Brevo is suspended, a merchant's key expires, or a second provider has to
carry marketing, the queue, the retry policy and the message log must not care.
Only the adapter changes.

Two adapters exist today.

``ResendProvider``
    The live transport for security and account mail. It is a thin, faithful
    move of the HTTP call that used to sit inside ``email_delivery``: same URL,
    same headers, same retryability rules, so a refactor here cannot change what
    Resend receives.

``DryRunProvider``
    Records what would have been sent and touches no network. It is what makes
    ``EMAIL_MODE=dry_run`` and ``allowlist`` possible, and what lets a test assert
    on a rendered message instead of on a mock's call arguments.

Deliberately absent: failover, scoring, per-tenant routing. A provider is chosen
by the caller for a purpose; deciding *which* purpose goes where is a policy
question that belongs in configuration, not in this file.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

RESEND_EMAILS_URL = "https://api.resend.com/emails"


class EmailProviderError(RuntimeError):
    """A delivery the provider did not accept.

    ``retryable`` is the only thing the queue needs to know: a network timeout or
    a 429 is worth another attempt, a 422 is not, and an answer we could not read
    must never be treated as "not sent" (that is how an OTP goes out twice).
    """

    def __init__(self, message: str, *, retryable: bool, unknown: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
        # True when the provider may or may not have accepted the message. Such an
        # attempt is reconciled, never re-sent through another provider.
        self.unknown = unknown


@dataclass(frozen=True, slots=True)
class EmailMessage:
    """One message, fully rendered, in FIHRIST's own shape.

    Rendering happens before this point on purpose: a provider adapter receives
    HTML and text, never a template and a bag of variables. That keeps template
    logic, variable validation and Arabic copy in one place, and keeps a provider
    from ever seeing a token that was not meant to leave the building.
    """

    to: str
    subject: str
    html: str
    text: str
    from_address: str
    # Idempotency is the delivery row's id: a retry after a timeout carries the
    # same key, so the provider can collapse it into the one message it already
    # accepted.
    idempotency_key: str
    purpose: str = "account"
    reply_to: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    name: str
    supports_html: bool = True
    supports_batch: bool = False
    supports_webhooks: bool = False


@runtime_checkable
class EmailProvider(Protocol):
    """What the rest of the system is allowed to assume about a provider."""

    name: str

    async def send(self, message: EmailMessage) -> str | None:
        """Deliver one message; return the provider's id when it gives one."""
        ...

    async def verify_connection(self) -> bool:
        """Can we authenticate and reach the provider right now?"""
        ...

    def capabilities(self) -> ProviderCapabilities:
        ...


class ResendProvider:
    """Resend's ``POST /emails``, behind the interface.

    ``api_key`` is read from settings at send time when not injected, so a key
    rotated in the environment is picked up without rebuilding the worker.
    """

    name = "resend"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        client_factory=httpx.AsyncClient,
    ) -> None:
        self._api_key = api_key
        self._client_factory = client_factory

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name,
            supports_html=True,
            supports_batch=True,
            supports_webhooks=True,
        )

    async def verify_connection(self) -> bool:
        """A key that authenticates against the domains endpoint is a live key."""
        key = self._resolve_key()
        if not key:
            return False
        try:
            async with self._client_factory(
                timeout=httpx.Timeout(10.0, connect=3.0)
            ) as client:
                response = await client.get(
                    "https://api.resend.com/domains",
                    headers={"Authorization": f"Bearer {key}"},
                )
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def send(self, message: EmailMessage) -> str | None:
        key = self._resolve_key()
        if not key:
            raise EmailProviderError("email delivery is not configured", retryable=True)

        payload: dict[str, object] = {
            "from": message.from_address,
            "to": [message.to],
            "subject": message.subject,
            "html": message.html,
            "text": message.text,
        }
        if message.reply_to:
            payload["reply_to"] = message.reply_to
        if message.headers:
            payload["headers"] = dict(message.headers)

        try:
            async with self._client_factory(
                timeout=httpx.Timeout(10.0, connect=3.0)
            ) as client:
                response = await client.post(
                    RESEND_EMAILS_URL,
                    headers={
                        "Authorization": f"Bearer {key}",
                        # Retries after a network timeout must not send the
                        # same message more than once.
                        "Idempotency-Key": message.idempotency_key,
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            # A timeout is the dangerous case: the request may have landed.
            raise EmailProviderError(
                "resend network error", retryable=True, unknown=True
            ) from exc

        if response.is_success:
            return _resend_message_id(response)

        retryable = response.status_code in {408, 409, 425, 429} or response.status_code >= 500
        # The response body is never logged or persisted: it can echo the
        # recipient and credential-adjacent request details.
        raise EmailProviderError(
            f"resend rejected delivery (http {response.status_code})",
            retryable=retryable,
        )

    def _resolve_key(self) -> str:
        if self._api_key is not None:
            return self._api_key.strip()
        return get_settings().resend_api_key.strip()


class DryRunProvider:
    """Accepts everything, sends nothing, remembers what it saw.

    The point is to make "this would have gone to a real customer" visible in a
    test or a staging run without a second code path for rendering. ``sent`` is
    the audit trail of a dry run.
    """

    name = "dry_run"

    def __init__(self, *, label: str = "dry-run") -> None:
        self.label = label
        self.sent: list[EmailMessage] = []

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name=self.name, supports_html=True, supports_batch=False, supports_webhooks=False
        )

    async def verify_connection(self) -> bool:
        return True

    async def send(self, message: EmailMessage) -> str | None:
        self.sent.append(message)
        return f"{self.label}:{uuid.uuid4()}"


def _resend_message_id(response: httpx.Response) -> str | None:
    """Resend's id, when the body is readable JSON. Never a reason to fail a send."""
    try:
        body = response.json()
    except ValueError:
        return None
    if isinstance(body, dict):
        value = body.get("id")
        if isinstance(value, str) and value:
            return value
    return None
