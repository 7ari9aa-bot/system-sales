"""Spec §165: centralized CanX enforcement — one place, not per-module.

Flow: Auth → Tenant → Permission → Entitlement → Domain rule.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimitExceededError
from app.core.plan_applications import inclusions_for
from app.modules.billing.models import Plan

from ._common import (
    _CAPABILITY_APPLICATION,
    _CAPABILITY_FEATURE,
    _UNRESTRICTED_CAPABILITIES,
    KNOWN_CAPABILITIES,
)
from .subscriptions import BillingService


class EntitlementService:
    """Spec §165: centralized CanX enforcement — one place, not per-module.

    Flow: Auth → Tenant → Permission → Entitlement → Domain rule.
    """

    @staticmethod
    async def plan_channels(session: AsyncSession, tenant_id: uuid.UUID):
        """The plan's `channels` value: a list of allowed names, or "*".

        Returns None when there is no active subscription or the plan does not
        mention channels — meaning "unrestricted".
        """
        subscription = await BillingService.get_subscription(session, tenant_id)
        if subscription is None:
            # F-C-214: an expired or cancelled subscription has a row, so it is on the free
            # plan's channel list; only a tenant with no row at all is "not yet onboarded".
            if not await BillingService.has_any_subscription(session, tenant_id):
                return None
            return (await BillingService.free_plan_features(session)).get("channels")
        plan = (
            await session.execute(select(Plan).where(Plan.id == subscription.plan_id))
        ).scalar_one_or_none()
        if plan is None:
            return None
        return (plan.features or {}).get("channels")

    @staticmethod
    async def channel_allowed(
        session: AsyncSession, tenant_id: uuid.UUID, channel: str | None
    ) -> bool:
        """Whether the plan includes `channel` (None = "any channel at all").

        `channels` is stored as an allowlist of names (starter: whatsapp +
        webchat, pro: five channels, enterprise: "*"), so it cannot be expressed
        as the numeric limit `check_entitlement` compares against a usage
        counter — which is why it was skipped entirely and the channel gate was
        decorative.
        """
        allowed = await EntitlementService.plan_channels(session, tenant_id)
        if allowed is None or allowed == "*":
            return True
        if not isinstance(allowed, list):
            # Unrecognised shape: do not block on a value we cannot read.
            return True
        if channel is None:
            return len(allowed) > 0
        return channel in allowed

    @staticmethod
    async def ensure_channel_allowed(
        session: AsyncSession, tenant_id: uuid.UUID, channel: str | None
    ) -> None:
        if not await EntitlementService.channel_allowed(session, tenant_id, channel):
            raise RateLimitExceededError(
                "plan does not include this channel",
                details={"channel": channel},
            )

    @staticmethod
    async def can(session: AsyncSession, tenant_id: uuid.UUID, capability: str) -> bool:
        """Canonical capability checks. Unknown capabilities are allowed by
        default; known ones consult plan entitlements + tenant status.

        This is a PREDICATE and must never raise. BillingService.check_entitlement
        raises RateLimitExceededError when a limit is exceeded, so it is caught
        here: a caller writing `if not await can(...)` would otherwise crash
        instead of taking the "not allowed" branch. Use ensure() when the error
        is what you want.
        """
        # The one fact needed from identity is whether the tenant is switched
        # on. Reading `Tenant` for it means importing another domain's mapped
        # class inside the hot authorization path, so the flag is selected
        # directly — same single-value statement as the seat count.
        is_active = (
            await session.execute(
                text("SELECT is_active FROM tenants WHERE id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
        ).scalar_one_or_none()
        if not is_active:
            return False

        if capability in KNOWN_CAPABILITIES:
            if capability in _UNRESTRICTED_CAPABILITIES:
                # Deliberately open, with a written reason in `_common`.
                return True
            application = _CAPABILITY_APPLICATION.get(capability)
            if application is not None:
                # A product, not a counter: the ladder decides (F-C-213).
                return await EntitlementService.application_allowed(
                    session, tenant_id, application
                )
            feature = _CAPABILITY_FEATURE[capability]
            if feature == "channels":
                # An allowlist, not a numeric limit.
                return await EntitlementService.channel_allowed(session, tenant_id, None)
            try:
                return await BillingService.check_entitlement(
                    session, tenant_id, feature, requested=1
                )
            except RateLimitExceededError:
                return False
        return True

    @staticmethod
    async def application_allowed(
        session: AsyncSession, tenant_id: uuid.UUID, application_key: str
    ) -> bool:
        """Does this tenant's plan include `application_key`?

        Read from the same ladder the application gate is seeded from
        (`app/core/plan_applications.py`, through `Plan.code`), so the capability answer and
        the route answer cannot drift. Billing does not import the applications module: the
        ladder lives in `core` for exactly this reason.

        F-C-214: a subscription row that exists but is not live is NOT "unlimited" — it falls
        back to the free plan. Only a tenant with no subscription row at all (not yet onboarded)
        buys nothing and is therefore refused a product.
        """
        plan_code = await BillingService.effective_plan_code(session, tenant_id)
        if plan_code is None:
            return False
        return application_key in inclusions_for(plan_code)

    @staticmethod
    async def ensure(session: AsyncSession, tenant_id: uuid.UUID, capability: str) -> None:
        if not await EntitlementService.can(session, tenant_id, capability):
            raise RateLimitExceededError(
                f"plan does not allow: {capability}",
                details={"capability": capability},
            )
