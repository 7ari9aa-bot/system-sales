"""Reads the commercial tables into the facts the gate decides on.

SQL here, judgement in access.py: two queries, no policy.
"""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.application_entitlements import register_application_entitlements_provider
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
    live = [Subscription.tenant_id == tenant_id, Subscription.status.in_(LIVE)]
    if workspace_id is not None:
        # A subscription can be pinned to one business. Reading every live row of the
        # account let a plan sold to one shop hand its applications to its neighbour,
        # which is the exact leak the workspace boundary exists to stop.
        live.append(
            or_(Subscription.workspace_id.is_(None), Subscription.workspace_id == workspace_id)
        )
    item_scope = SubscriptionItem.workspace_id.is_(None)
    if workspace_id is not None:
        item_scope = or_(item_scope, SubscriptionItem.workspace_id == workspace_id)
    # Plan inclusions and bought items in ONE union query: this gate runs
    # on every analytics/dashboard request, and the three sequential
    # reads (subscriptions, inclusions, items) were pure latency on an
    # account with no data at all.
    plan_keys = (
        select(PlanApplicationInclusion.application_key)
        .join(Subscription, Subscription.plan_id == PlanApplicationInclusion.plan_id)
        .where(*live)
    )
    item_keys = (
        select(SubscriptionItem.application_key)
        .join(Subscription, Subscription.id == SubscriptionItem.subscription_id)
        .where(*live, item_scope)
    )
    keys = (await session.execute(union(plan_keys, item_keys))).scalars().all()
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


async def shop_profile(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID | None
) -> tuple[str | None, frozenset[str]]:
    """The shop's vertical and the capabilities switched on for this workspace.

    Both were left at the dataclass defaults (no industry, no capabilities), so two of
    the gates in ``decide_access`` could never close: an application meant for one trade
    was offered to every trade, and an application that needs a capability was refused
    even to the shop that had switched that capability on. They are read through the
    same resolver the screens use, so a gate and a screen cannot disagree about what the
    shop can do.

    Imported inside the function on purpose: the settings module reaches back into
    tenancy, and this keeps the application gate out of that cycle at import time.
    """
    from app.modules.settings.capabilities import shop_capabilities

    profile = await shop_capabilities(session, tenant_id, workspace_id=workspace_id)
    vertical = profile.get("vertical")
    capabilities = profile.get("capabilities") or {}
    return (
        vertical if isinstance(vertical, str) and vertical else None,
        frozenset(name for name, on in capabilities.items() if on is True),
    )


async def gather_facts(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    application_key: str,
    lifecycle_state: str | None = None,
) -> AccessFacts:
    """The facts one gate needs.

    Every field ``decide_access`` reads is filled here, including the four that used
    to be left at their optimistic defaults (account operational, workspace active,
    industry, enabled capabilities). A gate whose facts never arrive is not a gate.
    """
    # The request context already read the lifecycle state to admit the
    # request; re-reading the same row here taxed every gated request.
    # Callers without a context (tenant_gate) pass nothing and pay the read.
    operational = (
        lifecycle_state in TENANT_OPERATIONAL_STATES
        if lifecycle_state is not None
        else await tenant_operational(session, tenant_id=tenant_id)
    )
    active = (
        await workspace_active(session, tenant_id=tenant_id, workspace_id=workspace_id)
        if workspace_id is not None
        else True
    )
    states = await installed(session, workspace_id=workspace_id) if workspace_id else {}
    industry, capabilities = await shop_profile(
        session, tenant_id=tenant_id, workspace_id=workspace_id
    )
    return AccessFacts(
        application_key=application_key,
        tenant_operational=operational,
        workspace_active=active,
        entitled_applications=await entitled(
            session, tenant_id=tenant_id, workspace_id=workspace_id
        ),
        installation_states=states,
        industry=industry,
        enabled_capabilities=capabilities,
    )


# Billing/marketing read this through core's registry instead of importing
# applications directly (dependency inversion; no new cross-module edges).
register_application_entitlements_provider(entitled)
