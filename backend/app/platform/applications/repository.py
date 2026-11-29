"""Reads the commercial tables into the facts the gate decides on.

SQL here, judgement in access.py: two queries, no policy.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.applications.access import AccessFacts
from app.platform.applications.manifests import normalize_key
from app.platform.applications.models import (
    PlanApplicationInclusion,
    SubscriptionItem,
    WorkspaceAppInstallation,
)

#: States that still grant what was sold.
LIVE = ("trialing", "active", "past_due")


async def entitled(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID | None
) -> frozenset[str]:
    """What the live subscription entitles: plan inclusions plus bought items.

    An item with no workspace covers the account; one with a workspace covers
    only that business, which is how two shops end up with different products.
    """
    # Imported here, not at module scope: applications -> billing -> identity -> platform is
    # a cycle the boundary test refuses, and a lazy import is the cheapest place to break it.
    from app.platform.billing.models import Subscription

    # A trial ends by its own date, not by a job that has to run: the free subscription a
    # signup gets has no period end and never lapses, while the Pro one it gets on top
    # stops counting the moment `current_period_end` passes. Without this an expired trial
    # would keep granting Pro for as long as nobody swept it.
    now = datetime.now(UTC)
    subs = (
        await session.execute(
            select(Subscription.id, Subscription.plan_id).where(
                Subscription.tenant_id == tenant_id,
                Subscription.status.in_(LIVE),
                or_(
                    Subscription.current_period_end.is_(None),
                    Subscription.current_period_end > now,
                ),
            )
        )
    ).all()
    if not subs:
        return frozenset()
    ids = [row[0] for row in subs]
    plans = [row[1] for row in subs if row[1]]
    keys: set[str] = set()
    if plans:
        keys |= set(
            (
                await session.execute(
                    select(PlanApplicationInclusion.application_key).where(
                        PlanApplicationInclusion.plan_id.in_(plans)
                    )
                )
            )
            .scalars()
            .all()
        )
    scope = SubscriptionItem.workspace_id.is_(None)
    if workspace_id is not None:
        scope = or_(scope, SubscriptionItem.workspace_id == workspace_id)
    keys |= set(
        (
            await session.execute(
                select(SubscriptionItem.application_key).where(
                    SubscriptionItem.subscription_id.in_(ids), scope
                )
            )
        )
        .scalars()
        .all()
    )
    return frozenset(normalize_key(key) for key in keys)


async def installed(session: AsyncSession, *, workspace_id: uuid.UUID) -> dict[str, str]:
    """Every application this workspace has a row for, with its state."""
    rows = (
        await session.execute(
            select(WorkspaceAppInstallation.application_key, WorkspaceAppInstallation.state).where(
                WorkspaceAppInstallation.workspace_id == workspace_id
            )
        )
    ).all()
    return {normalize_key(key): state for key, state in rows}


async def default_workspace(session: AsyncSession, *, tenant_id: uuid.UUID) -> uuid.UUID | None:
    """The tenant's only workspace, or None when it has none or several.

    A single-branch shop should never be asked to choose a workspace before its own menu
    appears: there is nothing to choose between. A tenant with several is left to the
    ``X-Workspace-Id`` header, because guessing which branch someone meant is exactly the
    silent widening §151 forbids. Read through SQL: applications may not import identity.
    """
    rows = (
        (
            await session.execute(
                text("SELECT id FROM workspaces WHERE tenant_id = :tenant_id LIMIT 2"),
                {"tenant_id": tenant_id},
            )
        )
        .scalars()
        .all()
    )
    return rows[0] if len(rows) == 1 else None


async def gather_facts(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    application_key: str,
) -> AccessFacts:
    """The facts one gate needs."""
    states = await installed(session, workspace_id=workspace_id) if workspace_id else {}
    return AccessFacts(
        application_key=application_key,
        entitled_applications=await entitled(
            session, tenant_id=tenant_id, workspace_id=workspace_id
        ),
        installation_states=states,
        has_live_subscription=await _has_live_subscription(session, tenant_id=tenant_id),
    )


async def _has_live_subscription(session: AsyncSession, *, tenant_id: uuid.UUID) -> bool:
    """Whether anything was ever sold to this account.

    An account with no live subscription is a signup that has not been sold to yet:
    the gate must not read that as "this workspace lost its licence" and refuse the
    screens the signup itself needs. A shop that HAS a subscription and lacks the
    application is refused exactly as before - that is the case the refusal exists
    for.
    """
    from app.platform.billing.models import Subscription

    return (
        await session.execute(
            select(Subscription.id)
            .where(Subscription.tenant_id == tenant_id, Subscription.status.in_(LIVE))
            .limit(1)
        )
    ).first() is not None
