"""Reads the commercial tables into the facts the gate decides on.

SQL here, judgement in access.py: two queries, no policy.
"""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.access import AccessFacts
from app.modules.applications.models import (
    PlanApplicationInclusion,
    SubscriptionItem,
    WorkspaceAppInstallation,
)
from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES, Subscription
from app.modules.identity.models import Tenant, Workspace
from app.modules.identity.services.lifecycle import TENANT_OPERATIONAL_STATES

#: States that still grant what was sold. Owned by billing so the two cannot drift.
LIVE = LIVE_SUBSCRIPTION_STATUSES


async def entitled(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID | None
) -> frozenset[str]:
    """What the live subscription entitles: plan inclusions plus bought items.

    An item with no workspace covers the account; one with a workspace covers
    only that business, which is how two shops end up with different products.
    """
    live = Subscription.tenant_id == tenant_id, Subscription.status.in_(LIVE)
    if workspace_id is not None:
        # A subscription can be pinned to one business. Reading every live row of the
        # account let a plan sold to one shop hand its applications to its neighbour,
        # which is the exact leak the workspace boundary exists to stop.
        live += (
            or_(Subscription.workspace_id.is_(None), Subscription.workspace_id == workspace_id),
        )
    subs = (await session.execute(select(Subscription.id, Subscription.plan_id).where(*live))).all()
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
    return frozenset(keys)


async def tenant_operational(session: AsyncSession, *, tenant_id: uuid.UUID) -> bool:
    """Is the account in a state that still operates?

    The gate has always claimed to check this and never did: ``AccessFacts``
    defaults the flag to True and nothing overwrote it, so a suspended account
    passed every application check. A missing row is False for the same reason an
    unknown application denies - a typo must not read as "no restriction".
    """
    state = (
        await session.execute(select(Tenant.lifecycle_state).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    return state in TENANT_OPERATIONAL_STATES if state else False


async def workspace_active(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID
) -> bool:
    """Is this workspace live, and does it belong to this account?

    The tenant filter is the point: a workspace id from another account must not
    let a request read that account's application state.
    """
    active = (
        await session.execute(
            select(Workspace.is_active).where(
                Workspace.id == workspace_id, Workspace.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    return bool(active)


async def installed(session: AsyncSession, *, workspace_id: uuid.UUID) -> dict[str, str]:
    """Every application this workspace has a row for, with its state."""
    rows = (
        await session.execute(
            select(WorkspaceAppInstallation.application_key, WorkspaceAppInstallation.state).where(
                WorkspaceAppInstallation.workspace_id == workspace_id
            )
        )
    ).all()
    return {key: state for key, state in rows}


async def gather_facts(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    application_key: str,
) -> AccessFacts:
    """The facts one gate needs.

    Every field ``decide_access`` reads is filled here, including the two that
    used to be left at their optimistic defaults (account operational, workspace
    active). A gate whose facts never arrive is not a gate.
    """
    operational = await tenant_operational(session, tenant_id=tenant_id)
    active = (
        await workspace_active(session, tenant_id=tenant_id, workspace_id=workspace_id)
        if workspace_id is not None
        else True
    )
    states = await installed(session, workspace_id=workspace_id) if workspace_id else {}
    return AccessFacts(
        application_key=application_key,
        tenant_operational=operational,
        workspace_active=active,
        entitled_applications=await entitled(
            session, tenant_id=tenant_id, workspace_id=workspace_id
        ),
        installation_states=states,
    )
