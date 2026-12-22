"""Platform subscription payments: checkout, portal, webhook application.

The shop pays FIHRIST for its plan. Polar hosts the checkout and the
customer portal and is the merchant of record; this service creates those
sessions and applies Polar's webhooks onto the existing plans /
subscriptions / entitlements rows. Access is granted from webhooks only —
the success redirect proves nothing.

Webhook application is idempotent twice over: the ingress row in
``webhook_events`` (unique provider + webhook-id) refuses a redelivery,
and applying the same subscription state twice converges to the same row.
Out-of-order deliveries converge too because every event carries the full
subscription object, not a delta.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
from app.modules.billing.models import (
    LIVE_SUBSCRIPTION_STATUSES,
    Entitlement,
    Invoice,
    Plan,
    Subscription,
)
from app.modules.billing.payments import (
    ProviderSubscription,
    normalise_polar_subscription,
    parse_provider_dt,
    payment_provider,
    polar_product_map,
)

logger = logging.getLogger(__name__)

_EVENT_BY_STATUS = {
    "active": "billing.subscription.activated",
    "trialing": "billing.subscription.activated",
    "past_due": "billing.subscription.past_due",
    "canceled": "billing.subscription.canceled",
    "expired": "billing.subscription.revoked",
}


def _frontend_base() -> str:
    base = get_settings().frontend_public_url.strip().rstrip("/")
    if not base:
        raise ValidationError(
            "FRONTEND_PUBLIC_URL is not configured; checkout has nowhere to return to"
        )
    return base


class PaymentService:
    """Checkout/portal sessions and provider webhook application."""

    @staticmethod
    async def sellable_plan_codes(session: AsyncSession) -> list[str]:
        """Plans a shop can actually buy online right now.

        Both halves must hold: a provider is configured AND the plan is
        mapped to a provider product. Either alone would render a buy
        button that cannot complete.
        """
        if not payment_provider().configured:
            return []
        env_map = polar_product_map()
        rows = (
            await session.execute(
                select(Plan.code, Plan.polar_product_id)
                .where(Plan.is_active.is_(True))
                .order_by(Plan.price)
            )
        ).all()
        return [code for code, product_id in rows if product_id or env_map.get(code)]

    @staticmethod
    async def create_checkout(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        plan_code: str,
        customer_email: str | None,
    ) -> dict:
        provider = payment_provider()
        if not provider.configured:
            raise ValidationError("online checkout is not configured yet")
        plan = (
            await session.execute(select(Plan).where(Plan.code == plan_code))
        ).scalar_one_or_none()
        if plan is None or not plan.is_active:
            raise NotFoundError(f"unknown plan: {plan_code}")
        product_id = polar_product_map().get(plan.code) or plan.polar_product_id
        if not product_id:
            raise ValidationError(
                "this plan is not sold online; it stays a contact-sales plan",
                details={"plan": plan_code},
            )
        # A shop with a live provider subscription changes plan in the
        # portal (prorated); a second checkout would double-charge it.
        live_paid = (
            await session.execute(
                select(Subscription.id)
                .where(
                    Subscription.tenant_id == tenant_id,
                    Subscription.provider == provider.name,
                    Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if live_paid is not None:
            raise ValidationError(
                "this shop already has an online subscription; change plan "
                "from manage subscription & payment instead"
            )
        base = _frontend_base()
        checkout = await provider.create_checkout(
            product_id=product_id,
            tenant_id=tenant_id,
            customer_email=customer_email,
            success_url=f"{base}/settings/plan?checkout=success",
            return_url=f"{base}/settings/plan?tab=compare",
            # Copied by Polar onto the order AND the subscription, so the
            # webhook can name the tenant and plan even before the customer
            # link exists.
            metadata={"tenant_id": str(tenant_id), "plan_code": plan.code},
        )
        return {"checkout_id": checkout.id, "url": checkout.url, "plan": plan.code}

    @staticmethod
    async def create_portal_session(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        provider = payment_provider()
        if not provider.configured:
            raise ValidationError("online billing is not configured yet")
        # Only a shop that has actually paid has a provider customer; a
        # portal session for a trial-only tenant would 404 at Polar and
        # read as our bug. Say so plainly instead.
        paid = (
            await session.execute(
                select(Subscription.id)
                .where(
                    Subscription.tenant_id == tenant_id,
                    Subscription.provider == provider.name,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if paid is None:
            raise ValidationError("this shop has no online subscription to manage yet")
        portal = await provider.create_portal_session(
            tenant_id=tenant_id,
            return_url=f"{_frontend_base()}/settings/plan?tab=compare",
        )
        return {"url": portal.url}

    # ------------------------------------------------------------------
    # Webhook application
    # ------------------------------------------------------------------

    @staticmethod
    async def handle_polar_webhook(
        session: AsyncSession, *, webhook_id: str, payload: dict
    ) -> dict:
        """Apply one signature-verified Polar delivery. Caller owns the tx.

        Returns a small result dict for logging/response. Unknown event
        types and unattributable deliveries are acknowledged, never
        errored: a non-2xx makes Polar retry work that can never succeed.
        """
        event_type = str(payload.get("type") or "")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

        if event_type.startswith("subscription."):
            normalised = normalise_polar_subscription(data)
            if normalised is None:
                # incomplete: checkout started, payment unconfirmed.
                # Grants nothing, creates nothing.
                return {"ok": True, "ignored": event_type}
            if normalised.tenant_id is None:
                logger.warning("polar.webhook.unattributed type=%s", event_type)
                return {"ok": True, "ignored": "unattributed"}
            await bind_tenant(session, normalised.tenant_id)
            if not await PaymentService._record_ingress(
                session, webhook_id=webhook_id, tenant_id=normalised.tenant_id, payload=payload
            ):
                return {"ok": True, "duplicate": True}
            applied = await PaymentService.apply_subscription(
                session, normalised, event_timestamp=payload.get("timestamp")
            )
            return {"ok": True, "applied": applied is not None}

        if event_type == "order.paid":
            tenant_id = PaymentService._tenant_from_order(data)
            if tenant_id is None:
                logger.warning("polar.webhook.unattributed type=%s", event_type)
                return {"ok": True, "ignored": "unattributed"}
            await bind_tenant(session, tenant_id)
            if not await PaymentService._record_ingress(
                session, webhook_id=webhook_id, tenant_id=tenant_id, payload=payload
            ):
                return {"ok": True, "duplicate": True}
            invoice = await PaymentService.record_paid_order(session, tenant_id, data)
            return {"ok": True, "invoice": str(invoice.id) if invoice else None}

        return {"ok": True, "ignored": event_type or "unknown"}

    @staticmethod
    def _tenant_from_order(data: dict) -> uuid.UUID | None:
        customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        raw = customer.get("external_id") or metadata.get("tenant_id")
        if not raw:
            return None
        try:
            return uuid.UUID(str(raw))
        except ValueError:
            return None

    @staticmethod
    async def _record_ingress(
        session: AsyncSession, *, webhook_id: str, tenant_id: uuid.UUID, payload: dict
    ) -> bool:
        """Durable ingress + replay guard. False = this delivery already ran.

        Same pattern as the channel webhooks: webhook_events is FORCE-RLS,
        so the tenant GUC is bound by the caller before this insert, and
        the (provider, external_event_id) unique index makes Polar's
        retries (same webhook-id) a no-op instead of a double grant.
        """
        # Raw SQL rather than the platform model: billing must not grow a
        # new cross-module import for one insert (module-boundary ratchet),
        # and the table contract here is three columns plus the unique
        # index. Payload is bound as JSON text, never interpolated.
        import json as _json

        inserted = (
            await session.execute(
                text(
                    "INSERT INTO webhook_events "
                    "(id, provider, external_event_id, tenant_id, signature_valid, "
                    "payload, processing_status, processed_at) "
                    "VALUES (gen_random_uuid(), 'polar', :webhook_id, :tenant_id, true, "
                    "CAST(:payload AS jsonb), 'processed', now()) "
                    "ON CONFLICT (provider, external_event_id) DO NOTHING "
                    "RETURNING id"
                ),
                {
                    "webhook_id": webhook_id,
                    "tenant_id": tenant_id,
                    "payload": _json.dumps(payload),
                },
            )
        ).scalar_one_or_none()
        return inserted is not None

    @staticmethod
    async def apply_subscription(
        session: AsyncSession,
        incoming: ProviderSubscription,
        *,
        event_timestamp: object = None,
    ) -> Subscription | None:
        """Converge the local row onto the provider's subscription state."""
        tenant_id = incoming.tenant_id
        if tenant_id is None or not incoming.provider_subscription_id:
            return None
        plan = None
        if incoming.product_id:
            env_codes = [c for c, pid in polar_product_map().items() if pid == incoming.product_id]
            if env_codes:
                plan = (
                    await session.execute(select(Plan).where(Plan.code == env_codes[0]))
                ).scalar_one_or_none()
            if plan is None:
                plan = (
                    await session.execute(
                        select(Plan).where(Plan.polar_product_id == incoming.product_id)
                    )
                ).scalar_one_or_none()
        if plan is None and incoming.metadata.get("plan_code"):
            plan = (
                await session.execute(
                    select(Plan).where(Plan.code == str(incoming.metadata["plan_code"]))
                )
            ).scalar_one_or_none()
        if plan is None:
            # A product we do not map to a plan grants nothing. Logged
            # loudly: this is the owner selling something FIHRIST cannot
            # honour, and silence would hide it.
            logger.warning(
                "polar.subscription.unmapped_product product=%s tenant=%s",
                incoming.product_id,
                tenant_id,
            )
            return None

        subscription = (
            await session.execute(
                select(Subscription).where(
                    Subscription.provider == incoming.provider,
                    Subscription.provider_subscription_id == incoming.provider_subscription_id,
                )
            )
        ).scalar_one_or_none()
        if subscription is not None and subscription.tenant_id != tenant_id:
            # The provider ids and the external tenant id disagree. Never
            # move a subscription between tenants on a webhook's say-so.
            logger.warning(
                "polar.subscription.tenant_mismatch provider_sub=%s",
                incoming.provider_subscription_id,
            )
            return None
        event_at = parse_provider_dt(event_timestamp) if event_timestamp else None
        if (
            subscription is not None
            and event_at is not None
            and subscription.provider_event_at is not None
            and event_at < subscription.provider_event_at
        ):
            # Deliveries are usually ordered, not guaranteed. An event
            # older than the last applied provider state must not
            # resurrect access a newer revocation ended.
            logger.info(
                "polar.subscription.stale_event provider_sub=%s",
                incoming.provider_subscription_id,
            )
            return subscription
        if subscription is None:
            # First paid event for this tenant: convert the live trial row
            # in place so usage history and entitlements keep one home.
            subscription = (
                await session.execute(
                    select(Subscription)
                    .where(
                        Subscription.tenant_id == tenant_id,
                        Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES),
                    )
                    .order_by(Subscription.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        previous_status = subscription.status if subscription else None
        previous_plan_id = subscription.plan_id if subscription else None
        if subscription is None:
            subscription = Subscription(tenant_id=tenant_id, plan_id=plan.id)
            session.add(subscription)
        subscription.plan_id = plan.id
        subscription.status = incoming.status
        subscription.current_period_start = incoming.current_period_start
        subscription.current_period_end = incoming.current_period_end
        subscription.provider = incoming.provider
        subscription.provider_subscription_id = incoming.provider_subscription_id
        subscription.provider_customer_id = incoming.provider_customer_id
        subscription.cancel_at_period_end = incoming.cancel_at_period_end
        if event_at is not None:
            subscription.provider_event_at = event_at
        await session.flush()

        if previous_plan_id != plan.id:
            await PaymentService._rebuild_entitlements(session, tenant_id, subscription, plan)
            from app.modules.billing.services.subscriptions import BillingService

            await BillingService.apply_plan_inclusions(session, tenant_id, plan.code)

        event_type = _EVENT_BY_STATUS.get(incoming.status, "billing.subscription.updated")
        if incoming.status in ("active", "trialing") and previous_status in (
            "active",
            "trialing",
        ):
            event_type = "billing.subscription.updated"
        await add_outbox_event(
            session,
            aggregate_type="subscription",
            aggregate_id=subscription.id,
            event_type=event_type,
            tenant_id=tenant_id,
            payload={
                "plan_code": plan.code,
                "status": incoming.status,
                "provider": incoming.provider,
                "provider_subscription_id": incoming.provider_subscription_id,
                "cancel_at_period_end": incoming.cancel_at_period_end,
            },
            producer="billing.payments",
        )
        return subscription

    @staticmethod
    async def _rebuild_entitlements(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        subscription: Subscription,
        plan: Plan,
    ) -> None:
        await session.execute(
            delete(Entitlement).where(
                Entitlement.tenant_id == tenant_id,
                Entitlement.subscription_id == subscription.id,
            )
        )
        for feature, limit in (plan.features or {}).items():
            if feature in ("channels", "custom"):
                continue
            session.add(
                Entitlement(
                    tenant_id=tenant_id,
                    subscription_id=subscription.id,
                    feature=feature,
                    limit_value=int(limit) if isinstance(limit, int) else None,
                    is_unlimited=limit is None,
                )
            )
        await session.flush()

    @staticmethod
    async def record_paid_order(
        session: AsyncSession, tenant_id: uuid.UUID, data: dict
    ) -> Invoice | None:
        """Mirror a paid Polar order as a local invoice, once.

        Polar is merchant of record and issues the tax invoice; this row is
        the shop's in-app receipt and the audit link, not a second tax
        document. Amounts arrive in minor units.
        """
        order_id = str(data.get("id") or "")
        if not order_id:
            return None
        existing = (
            await session.execute(
                select(Invoice).where(
                    Invoice.tenant_id == tenant_id,
                    Invoice.provider == "polar",
                    Invoice.provider_ref == order_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        subscription = (
            await session.execute(
                select(Subscription)
                .where(
                    Subscription.tenant_id == tenant_id,
                    Subscription.provider == "polar",
                )
                .order_by(Subscription.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        total_minor = data.get("total_amount", data.get("amount", 0))
        tax_minor = data.get("tax_amount", 0)
        total = (Decimal(str(total_minor or 0)) / Decimal(100)).quantize(Decimal("0.01"))
        tax = (Decimal(str(tax_minor or 0)) / Decimal(100)).quantize(Decimal("0.01"))
        now = datetime.now(UTC)
        invoice = Invoice(
            tenant_id=tenant_id,
            subscription_id=subscription.id if subscription else None,
            number=f"POLAR-{order_id[:8].upper()}",
            status="paid",
            subtotal=total - tax,
            tax=tax,
            total=total,
            currency=str(data.get("currency") or "usd").upper(),
            issued_at=now,
            paid_at=now,
            provider="polar",
            provider_ref=order_id,
        )
        session.add(invoice)
        await session.flush()
        return invoice
