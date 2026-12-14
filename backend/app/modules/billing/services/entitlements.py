"""Spec §165: centralized CanX enforcement — one place, not per-module.

Flow: Auth → Tenant → Permission → Entitlement → Domain rule.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimitExceededError
from app.core.plan_applications import PLAN_APPLICATIONS
from app.modules.billing.models import Plan

from ._common import _CAPABILITY_FEATURE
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
            return None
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
            names = {
                "whatsapp": "واتساب",
                "messenger": "ماسنجر",
                "facebook": "صفحة فيسبوك",
                "instagram": "إنستجرام",
                "telegram": "تيليجرام",
                "webchat": "شات الموقع",
            }
            name = names.get(channel or "", "هذه القناة")
            raise RateLimitExceededError(
                f"خطتك الحالية لا تشمل قناة {name}. رقّي الخطة من صفحة الفوترة "
                "لإضافة القناة، ثم ارجع واربطها.",
                details={"channel": channel, "upgrade_required": True},
            )

    @staticmethod
    async def ensure_channel_connectable(
        session: AsyncSession, tenant_id: uuid.UUID, channel: str
    ) -> None:
        """Refuse a NEW channel the plan excludes BEFORE any provider dialog opens.

        The gate used to live only at connect completion, so an owner on a
        plan without Facebook/Messenger finished Meta's whole OAuth consent
        and was rejected afterwards. Reconnecting an existing channel stays
        allowed after a downgrade (create-only gate, as everywhere else).
        Each channel is checked by its own name: Messenger and Facebook are
        separate plan entries, never one shared "Meta" allowance.
        """
        existing = (
            await session.execute(
                text(
                    "SELECT 1 FROM integrations WHERE tenant_id = :tenant_id "
                    "AND provider = :provider AND kind = 'channel' LIMIT 1"
                ),
                {"tenant_id": tenant_id, "provider": channel},
            )
        ).scalar_one_or_none()
        if existing is None:
            await EntitlementService.ensure_channel_allowed(session, tenant_id, channel)

    @staticmethod
    def channel_required_plans(plans) -> dict:
        """Lowest plan that opens each channel, from the live catalogue.

        The channels settings page renders a lock + this plan's name on a
        channel the current plan excludes (HAMED 2026-12-09), so the map
        is computed server-side from the same `features.channels`
        allowlists the entitlement gate enforces — never restated in the
        frontend. Ladder order is the catalogue order; unknown codes sort
        after it by price.
        """
        ladder = {"starter": 0, "basic": 1, "pro": 2, "business": 3, "enterprise": 4}
        ordered = sorted(
            plans,
            key=lambda p: (ladder.get(p.code, 99), float(p.price or 0), p.code),
        )
        required: dict[str, dict] = {}
        for plan in ordered:
            channels = (plan.features or {}).get("channels")
            names = (
                ["whatsapp", "messenger", "facebook", "instagram", "telegram", "webchat"]
                if channels == "*"
                else channels
                if isinstance(channels, list)
                else []
            )
            for channel in names:
                required.setdefault(channel, {"code": plan.code, "name": plan.name})
        return required

    @staticmethod
    async def channel_plans(session: AsyncSession) -> dict:
        plans = (
            (await session.execute(select(Plan).where(Plan.is_active.is_(True)))).scalars().all()
        )
        return EntitlementService.channel_required_plans(plans)

    @staticmethod
    def application_required_plans(plans) -> dict:
        """Lowest active plan that includes each application.

        ``PLAN_APPLICATIONS`` is the plan promise materialised into the
        per-account inclusion rows the application gate reads. The sidebar
        and deep-link screens use this map only to name the upgrade; the
        backend gate remains the authority on actual entitlement.
        """
        ladder = {"starter": 0, "basic": 1, "pro": 2, "business": 3, "enterprise": 4}
        ordered = sorted(
            plans,
            key=lambda p: (ladder.get(p.code, 99), float(p.price or 0), p.code),
        )
        required: dict[str, dict] = {}
        for plan in ordered:
            for application_key in PLAN_APPLICATIONS.get(plan.code, frozenset()):
                required.setdefault(
                    application_key, {"code": plan.code, "name": plan.name}
                )
        return required

    @staticmethod
    async def application_plans(session: AsyncSession) -> dict:
        plans = (
            (await session.execute(select(Plan).where(Plan.is_active.is_(True)))).scalars().all()
        )
        return EntitlementService.application_required_plans(plans)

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

        if capability in (
            "CanUseAI",
            "CanSendCampaign",
            "CanUseVoice",
            "CanUseAPI",
            "CanCreateChannel",
            "CanAddUser",
        ):
            feature = _CAPABILITY_FEATURE.get(capability)
            if feature is None:
                # Unmapped capability -> unrestricted.
                return True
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
    async def ensure(session: AsyncSession, tenant_id: uuid.UUID, capability: str) -> None:
        if not await EntitlementService.can(session, tenant_id, capability):
            raise RateLimitExceededError(
                f"plan does not allow: {capability}",
                details={"capability": capability},
            )
