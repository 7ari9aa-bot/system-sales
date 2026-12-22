"""Payment-provider boundary for platform subscriptions.

Shops pay FIHRIST for their plan through a hosted checkout; FIHRIST never
touches a card. This module is the seam: the billing service speaks in
provider-neutral terms (checkout session, portal session, subscription
state) and one adapter per provider translates. Polar (polar.sh) is the
first adapter — chosen by the owner 2026-12-22; it is the merchant of
record, pays out to Egypt via Stripe Connect Express, and links customers
by our tenant id as ``external_customer_id``.

Nothing here writes rows. State changes land in
``services/payments.py`` inside the caller's transaction, with outbox
events, exactly like every other mutation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import ExternalProviderError, ValidationError
from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES

POLAR_API_VERSION = "2026-10"
POLAR_BASE_URLS = {
    "production": "https://api.polar.sh",
    "sandbox": "https://sandbox-api.polar.sh",
}

#: Polar subscription status -> local subscription status. Local vocabulary
#: is trialing|active|past_due|canceled|expired (plus trial_expired for the
#: trial lock). ``incomplete`` grants nothing and maps to no local row yet;
#: it is handled by the caller, not here.
POLAR_STATUS_MAP: dict[str, str] = {
    # Polar spells the live states exactly as the local vocabulary does;
    # derive those identity entries from the one owner of that tuple
    # (billing.models) instead of copying it here.
    **{status: status for status in LIVE_SUBSCRIPTION_STATUSES},
    "paused": "past_due",
    "canceled": "canceled",
    "trial_ended": "expired",
    "incomplete_expired": "expired",
    "unpaid": "expired",
}


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    url: str


@dataclass(frozen=True)
class PortalSession:
    url: str


@dataclass(frozen=True)
class ProviderSubscription:
    """One provider subscription, normalised for the billing service."""

    provider: str
    provider_subscription_id: str
    provider_customer_id: str | None
    tenant_id: uuid.UUID | None
    product_id: str | None
    status: str  # local vocabulary, already mapped
    raw_status: str
    current_period_start: datetime | None
    current_period_end: datetime | None
    cancel_at_period_end: bool = False
    metadata: dict = field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    @property
    def configured(self) -> bool: ...

    async def create_checkout(
        self,
        *,
        product_id: str,
        tenant_id: uuid.UUID,
        customer_email: str | None,
        success_url: str,
        return_url: str,
        metadata: dict[str, str],
    ) -> CheckoutSession: ...

    async def create_portal_session(
        self, *, tenant_id: uuid.UUID, return_url: str
    ) -> PortalSession: ...


def parse_provider_dt(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def normalise_polar_subscription(data: dict) -> ProviderSubscription | None:
    """Map one Polar subscription object (webhook ``data``) to local terms.

    Returns None for a status that grants nothing and must not create a
    local row (``incomplete`` — checkout started, payment not confirmed).
    """
    raw_status = str(data.get("status") or "")
    status = POLAR_STATUS_MAP.get(raw_status)
    if status is None:
        return None
    customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
    external_id = customer.get("external_id") or data.get("external_customer_id")
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    if not external_id:
        external_id = metadata.get("tenant_id")
    tenant_id: uuid.UUID | None = None
    if external_id:
        try:
            tenant_id = uuid.UUID(str(external_id))
        except ValueError:
            tenant_id = None
    return ProviderSubscription(
        provider="polar",
        provider_subscription_id=str(data.get("id") or ""),
        provider_customer_id=str(data["customer_id"]) if data.get("customer_id") else None,
        tenant_id=tenant_id,
        product_id=str(data["product_id"]) if data.get("product_id") else None,
        status=status,
        raw_status=raw_status,
        current_period_start=parse_provider_dt(data.get("current_period_start")),
        current_period_end=parse_provider_dt(data.get("current_period_end")),
        cancel_at_period_end=bool(data.get("cancel_at_period_end")),
        metadata=metadata,
    )


def verify_standard_webhook(
    raw_body: bytes,
    *,
    webhook_id: str,
    webhook_timestamp: str,
    webhook_signature: str,
    secret: str,
    now: float | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Standard Webhooks verification, as Polar signs deliveries.

    Signature is ``v1,`` + base64(HMAC-SHA256(key,
    ``{webhook-id}.{webhook-timestamp}.{raw-body}``)). Secrets generated
    on/after 2026-09-08 are ``whsec_`` + base64 key material; older Polar
    secrets key the HMAC with the UTF-8 bytes of the full secret string.
    Both key forms are tried so a secret rotation across that boundary
    cannot silently break ingress. The timestamp window is the replay
    guard; the durable replay guard is the webhook_events unique index.
    """
    if not secret or not webhook_id or not webhook_signature:
        return False
    try:
        timestamp = int(webhook_timestamp)
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    if abs(current - timestamp) > tolerance_seconds:
        return False
    signed = f"{webhook_id}.{webhook_timestamp}.".encode() + raw_body
    keys: list[bytes] = []
    if secret.startswith("whsec_"):
        try:
            keys.append(base64.b64decode(secret[len("whsec_") :], validate=True))
        except (binascii.Error, ValueError):
            pass
    keys.append(secret.encode())
    # The header may carry several space-separated signatures during a
    # secret rotation; any one match verifies.
    presented = []
    for part in webhook_signature.split(" "):
        version, _, value = part.partition(",")
        if version == "v1" and value:
            presented.append(value)
    if not presented:
        return False
    for key in keys:
        expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
        for value in presented:
            if hmac.compare_digest(value.encode(), expected.encode()):
                return True
    return False


class PolarProvider:
    """Polar adapter. Server-side only; the token never reaches a browser."""

    name = "polar"

    def __init__(self, settings: Settings | None = None, *, transport=None) -> None:
        self._settings = settings or get_settings()
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._settings.polar_access_token.strip())

    @property
    def webhook_configured(self) -> bool:
        return bool(self._settings.polar_webhook_secret.strip())

    def _base_url(self) -> str:
        environment = self._settings.polar_environment.strip().lower()
        base = POLAR_BASE_URLS.get(environment)
        if base is None:
            raise ValidationError(
                "POLAR_ENVIRONMENT must be 'sandbox' or 'production'",
                details={"polar_environment": environment},
            )
        return base

    async def _post(self, path: str, payload: dict) -> dict:
        if not self.configured:
            raise ExternalProviderError("Polar is not configured")
        headers = {
            "Authorization": f"Bearer {self._settings.polar_access_token.strip()}",
            "Polar-Version": POLAR_API_VERSION,
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url(), timeout=20.0, transport=self._transport
            ) as client:
                response = await client.post(path, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ExternalProviderError(f"Polar request failed: {exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            # Never echo the provider body to the shop: it can carry
            # organisation detail. The status is enough to act on.
            raise ExternalProviderError(
                f"Polar rejected the request (HTTP {response.status_code})",
                details={"provider": "polar", "status": response.status_code},
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise ExternalProviderError("Polar returned a non-JSON response") from exc
        if not isinstance(body, dict):
            raise ExternalProviderError("Polar returned an unexpected response shape")
        return body

    async def create_checkout(
        self,
        *,
        product_id: str,
        tenant_id: uuid.UUID,
        customer_email: str | None,
        success_url: str,
        return_url: str,
        metadata: dict[str, str],
    ) -> CheckoutSession:
        payload: dict[str, object] = {
            "products": [product_id],
            # The tenant id IS the external customer id: webhooks then name
            # the tenant without a lookup table, and the id is immutable.
            "external_customer_id": str(tenant_id),
            "success_url": success_url,
            "return_url": return_url,
            "metadata": metadata,
            # The trial already happened in FIHRIST; a second Polar trial
            # would double-grant it.
            "allow_trial": False,
        }
        if customer_email:
            payload["customer_email"] = customer_email
        body = await self._post("/v1/checkouts/", payload)
        url = body.get("url")
        if not url:
            raise ExternalProviderError("Polar checkout response carried no url")
        return CheckoutSession(id=str(body.get("id") or ""), url=str(url))

    async def create_portal_session(
        self, *, tenant_id: uuid.UUID, return_url: str
    ) -> PortalSession:
        body = await self._post(
            "/v1/customer-sessions/",
            {"external_customer_id": str(tenant_id), "return_url": return_url},
        )
        url = body.get("customer_portal_url")
        if not url:
            raise ExternalProviderError("Polar portal session carried no url")
        return PortalSession(url=str(url))


def payment_provider(settings: Settings | None = None) -> PolarProvider:
    """The configured provider. One place to swap when a second lands."""
    return PolarProvider(settings)


def polar_product_map(settings: Settings | None = None) -> dict[str, str]:
    """Plan code -> Polar product id from POLAR_PRODUCT_IDS.

    Malformed pairs are ignored rather than crashing checkout: a typo in
    one pair must not take the other plans' checkout down with it.
    """
    raw = (settings or get_settings()).polar_product_ids
    mapping: dict[str, str] = {}
    for pair in raw.split(","):
        code, sep, product_id = pair.partition("=")
        code, product_id = code.strip(), product_id.strip()
        if sep and code and product_id:
            mapping[code] = product_id
    return mapping
