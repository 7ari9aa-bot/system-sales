"""Subscription and usage management service for Billing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, RateLimitExceededError, ValidationError
from app.modules.billing.models import (
    LIVE_SUBSCRIPTION_STATUSES,
    Entitlement,
    Invoice,
    Plan,
    Subscription,
    UsageRecord,
)

from ._common import _DERIVED_USAGE

# The plans a visitor may buy (and therefore trial) without talking to
# Sales — the self-serve catalogue (scripts/provision.py PLANS minus
# enterprise). See resolve_signup_plan for why this is a code allowlist
# rather than a price test.
SELF_SERVE_PLAN_CODES = frozenset({"starter", "basic", "pro", "business"})


class BillingService:
    """Subscription lifecycle, plan verification, and usage metering."""

    @staticmethod
    async def start_trial(
        session: AsyncSession, tenant_id: uuid.UUID, *, plan_code: str = "starter", days: int = 14
    ) -> Subscription:
        plan = (
            await session.execute(select(Plan).where(Plan.code == plan_code))
        ).scalar_one_or_none()
        if plan is None:
            raise NotFoundError(f"unknown plan: {plan_code}")
        existing = (
            await session.execute(
                select(Subscription).where(
                    Subscription.tenant_id == tenant_id,
                    Subscription.status.in_(LIVE_SUBSCRIPTION_STATUSES),
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ValidationError("tenant already has an active subscription")
        subscription = Subscription(
            tenant_id=tenant_id,
            plan_id=plan.id,
            status="trialing",
            current_period_start=datetime.now(UTC),
            current_period_end=datetime.now(UTC) + timedelta(days=days),
        )
        session.add(subscription)
        await session.flush()
        # copy plan features as entitlements (None limit = unlimited flag off)
        features = plan.features or {}
        for feature, limit in features.items():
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
        await BillingService.apply_plan_inclusions(session, tenant_id, plan.code)
        return subscription

    @staticmethod
    async def apply_plan_inclusions(
        session: AsyncSession, tenant_id: uuid.UUID, plan_code: str
    ) -> None:
        """Seed a plan's application inclusions and install what's entitled.

        Shared by trial start and paid-plan changes (payments webhook) so
        both grant exactly the same rights. The plan's applications come
        before anything is installed: an inclusion is the right behind a
        product, and the installer reads them to decide what to install.
        A subscription licenses products; a workspace only shows one once
        an installation row exists. Imported here rather than at module
        scope so the billing service does not depend on the commercial
        layer at import time.
        """
        from app.modules.applications.inclusions import seed_plan_inclusions

        await seed_plan_inclusions(session, tenant_id=tenant_id, plan_code=plan_code)
        from app.modules.applications.install import install_entitled_many
        from app.modules.identity.models import Workspace

        workspace_ids = [
            row[0]
            for row in (
                await session.execute(select(Workspace.id).where(Workspace.tenant_id == tenant_id))
            ).all()
        ]
        if workspace_ids:
            await install_entitled_many(session, tenant_id=tenant_id, workspace_ids=workspace_ids)

    @staticmethod
    async def get_subscription(session: AsyncSession, tenant_id: uuid.UUID) -> Subscription | None:
        return (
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

    @staticmethod
    async def has_any_subscription(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
        """Does this tenant have a subscription row in ANY state?"""
        return (
            await session.execute(
                select(Subscription.id).where(Subscription.tenant_id == tenant_id).limit(1)
            )
        ).scalar_one_or_none() is not None

    @staticmethod
    async def auto_renew_enabled(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
        """The tenant's ``billing.auto_renew`` preference — and only an
        EXPLICIT choice counts.

        Read with direct SQL, not through settings: billing -> settings would
        grow the cyclic SCC (the same reason trial_expiry reads it this way).
        The settings page lets the owner toggle it; the subscription read
        carries it so the plan panel can say honestly whether the plan
        renews, instead of inferring it from a cancel flag no route writes.

        A tenant that never touched the toggle has no stored row, and that
        reads as False: the trial-expiry sweep locks exactly that tenant, so
        reporting the registry default (True) here was the lie behind the
        billing page showing auto-renew ON next to "trial ends — no
        auto-charge". This is the one rule; ``trial_expiry._should_lock``
        calls this method rather than re-reading the row with its own
        default, so the API, the page and the sweep can never disagree
        again.
        """
        row = (
            await session.execute(
                text(
                    "SELECT value->'v' FROM tenant_settings "
                    "WHERE tenant_id = :t AND key = 'billing.auto_renew' AND scope = 'tenant'"
                ),
                {"t": tenant_id},
            )
        ).scalar_one_or_none()
        if row is None:
            return False
        return bool(row)

    @staticmethod
    async def plan_exists(session: AsyncSession, plan_code: str) -> bool:
        """Is this a real plan code? Lets a caller probe before ``start_trial``."""
        return (
            await session.execute(select(Plan.id).where(Plan.code == plan_code).limit(1))
        ).scalar_one_or_none() is not None

    @staticmethod
    async def resolve_signup_plan(session: AsyncSession, requested: str | None) -> str:
        """The plan a self-serve signup trials on (audit F16).

        The pricing page links ``/register?plan=<code>``, and the code used to
        be dropped on the floor — every signup trialled on starter no matter
        which card was clicked. A requested code is honoured only when it is a
        plan a visitor may actually buy themselves: it exists, it is active,
        and it is one of the self-serve catalogue codes. Enterprise is
        contact-sales (its catalogue price is 0 — audit F4) and an unknown code
        is a stale link, so both fall back to starter rather than failing the
        signup or handing out a plan nobody sells. The fallback is logged by
        the caller.

        The "buyable" test is the code allowlist, not the price: a future
        priced-but-not-sold-online plan (enterprise with a custom price) must
        not become triallable through ``?plan=``. The sales-channel test would
        be ``polar_product_id IS NOT NULL``, but the seeded catalogue carries
        NULL there for every plan (no payment provider is configured yet), so
        that test would refuse pro/business today; the allowlist is the same
        invariant until Polar is wired, and then it should move to the
        product id.
        """
        if requested:
            plan = (
                await session.execute(select(Plan).where(Plan.code == requested))
            ).scalar_one_or_none()
            if plan is not None and plan.is_active and plan.code in SELF_SERVE_PLAN_CODES:
                return plan.code
        return "starter"

    @staticmethod
    async def check_entitlement(
        session: AsyncSession, tenant_id: uuid.UUID, feature: str, *, requested: int = 1
    ) -> bool:
        """True when usage within limit; raises RateLimitExceededError otherwise."""
        subscription = await BillingService.get_subscription(session, tenant_id)
        if subscription is None:
            return True
        entitlement = (
            await session.execute(
                select(Entitlement).where(
                    Entitlement.tenant_id == tenant_id,
                    Entitlement.subscription_id == subscription.id,
                    Entitlement.feature == feature,
                )
            )
        ).scalar_one_or_none()
        if entitlement is None or entitlement.is_unlimited or entitlement.limit_value is None:
            return True
        used = await BillingService.used_this_period(session, tenant_id, feature)
        if used + requested > entitlement.limit_value:
            raise RateLimitExceededError(
                f"plan limit reached for {feature}",
                details={"used": used, "limit": entitlement.limit_value},
            )
        return True

    @staticmethod
    async def used_this_period(session: AsyncSession, tenant_id: uuid.UUID, feature: str) -> int:
        derived = _DERIVED_USAGE.get(feature)
        if derived == "tenant_users":
            # Seats = members + pending unexpired invitations. Counting
            # members alone let an owner under the limit mint unlimited
            # invitations (each invite-time check saw the same member count)
            # and every acceptance landed past the plan limit with no
            # re-check. A pending invitation reserves its seat — the
            # invite-time gate is the only gate, by design (see
            # identity/routers/tenants.py), so it must bound the total.
            return int(
                (
                    await session.execute(
                        text(
                            "SELECT (SELECT COUNT(*) FROM tenant_users "
                            "WHERE tenant_id = :tenant_id) + "
                            "(SELECT COUNT(*) FROM invitations "
                            "WHERE tenant_id = :tenant_id AND status = 'pending' "
                            "AND expires_at > now())"
                        ),
                        {"tenant_id": tenant_id},
                    )
                ).scalar_one()
                or 0
            )

        subscription = await BillingService.get_subscription(session, tenant_id)
        start = subscription.current_period_start if subscription else None
        stmt = select(UsageRecord.quantity).where(
            UsageRecord.tenant_id == tenant_id, UsageRecord.feature == feature
        )
        if start is not None:
            stmt = stmt.where(UsageRecord.period_date >= start.date())
        rows = (await session.execute(stmt)).scalars().all()
        return int(sum(rows))

    @staticmethod
    async def record_usage(
        session: AsyncSession, tenant_id: uuid.UUID, *, feature: str, quantity: Decimal
    ) -> None:
        """Append one metering row."""
        session.add(
            UsageRecord(
                tenant_id=tenant_id,
                feature=feature,
                quantity=quantity,
                period_date=datetime.now(UTC).date(),
            )
        )
        await session.flush()

    # ------------------------------------------------------------------
    # Section 19 read models — what the Settings Center's plan pages show
    # ------------------------------------------------------------------

    @staticmethod
    async def plan_for(session: AsyncSession, subscription: Subscription | None) -> Plan | None:
        """The plan row behind a subscription, or None when there is none.

        Read as its own query rather than a relationship: ``Subscription.plan_id`` is a
        plain FK column with no ORM relationship, and a lazy load inside an async session
        would raise on first access.
        """
        if subscription is None:
            return None
        return (
            await session.execute(select(Plan).where(Plan.id == subscription.plan_id))
        ).scalar_one_or_none()

    @staticmethod
    async def usage_summary(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict[str, object]]:
        """Every metered feature the tenant has a limit for, with what it has used.

        The number the shop is judged against is the same one the gate uses:
        ``used_this_period`` (which knows that a seat count is a live row count, not an
        accumulator) compared with the entitlement's ``limit_value``. A feature with no
        entitlement row is not listed: an empty limit would read as "zero allowed", which
        is the opposite of "unrestricted".
        """
        subscription = await BillingService.get_subscription(session, tenant_id)
        if subscription is None:
            return []
        entitlements = (
            (
                await session.execute(
                    select(Entitlement)
                    .where(
                        Entitlement.tenant_id == tenant_id,
                        Entitlement.subscription_id == subscription.id,
                    )
                    .order_by(Entitlement.feature)
                )
            )
            .scalars()
            .all()
        )
        rows: list[dict[str, object]] = []
        listed: set[str] = set()
        for entitlement in entitlements:
            used = await BillingService.used_this_period(session, tenant_id, entitlement.feature)
            listed.add(entitlement.feature)
            rows.append(
                {
                    "feature": entitlement.feature,
                    "used": used,
                    "limit": entitlement.limit_value,
                    "is_unlimited": bool(entitlement.is_unlimited),
                }
            )
        # A feature the tenant has consumed this period but has NO entitlement for is
        # listed too, with no ceiling: the page is a usage report, and hiding real
        # consumption because the plan does not meter it would make the number the shop
        # sees disagree with what it was actually charged for. ``limit=None`` plus
        # ``is_unlimited`` says "no ceiling", which is what an absent entitlement means —
        # it never means "zero allowed".
        period_start = subscription.current_period_start
        metered = (
            (
                await session.execute(
                    select(UsageRecord.feature)
                    .where(
                        UsageRecord.tenant_id == tenant_id,
                        UsageRecord.period_date >= period_start.date(),
                    )
                    .group_by(UsageRecord.feature)
                    .order_by(UsageRecord.feature)
                )
            )
            .scalars()
            .all()
        )
        for feature in metered:
            if feature in listed:
                continue
            rows.append(
                {
                    "feature": feature,
                    "used": await BillingService.used_this_period(session, tenant_id, feature),
                    "limit": None,
                    "is_unlimited": True,
                }
            )
        return rows

    @staticmethod
    async def list_invoices(
        session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 25, offset: int = 0
    ) -> list[Invoice]:
        """This tenant's invoices, newest first.

        A closed period's snapshot and an ordinary invoice share the table, so both are
        returned: to the shop they are the same document. ``limit`` is clamped by the
        caller's dependency, never trusted from the query string.

        "Newest" is the invoice's own date (``issued_at``), not the row's ``created_at``:
        two invoices raised in one go share a transaction timestamp to the microsecond, so
        ordering by the row timestamp left their order to the uuid tiebreak. ``issued_at``
        is nullable (a draft), and Postgres puts NULLs last on a DESC order, which is where
        an undated draft belongs. The row timestamp and the id stay as tiebreaks so paging
        can never show the same invoice twice.
        """
        return (
            (
                await session.execute(
                    select(Invoice)
                    .where(Invoice.tenant_id == tenant_id)
                    .order_by(
                        Invoice.issued_at.desc().nullslast(),
                        Invoice.created_at.desc(),
                        Invoice.id.desc(),
                    )
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
