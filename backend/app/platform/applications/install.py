"""Turning a licensed product into an installed one.

Licensing and installation are different questions. A plan says what a business
may use; an installation says what it actually switched on, and how far its setup
got. Until this module ran, every workspace was unconfigured, which is why the
route gates let everyone through.

The rule here is deliberately conservative: install only what the live
subscription entitles, and install it as active because the activity setup just
finished. A workspace that bought nothing gets no rows and stays unconfigured
rather than being handed a product it never paid for.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity_setup import register_setup_completed_hook
from app.core.workspace_hooks import (
    register_licence_granted_hook,
    register_workspace_created_hook,
)
from app.platform.applications.manifests import get_manifest
from app.platform.applications.models import WorkspaceAppInstallation
from app.platform.applications.repository import entitled


async def install_entitled(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID
) -> list[str]:
    """Install every application the subscription covers, skipping what exists.

    Idempotent: rows already present are left alone, including one a person
    deliberately deactivated, so finishing setup twice never reopens a product
    somebody closed on purpose.
    """
    licensed = await entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)
    # get_manifest raises on an unknown key, so a typo in billing can never
    # quietly install a product that does not exist.
    wanted = sorted(key for key in licensed if get_manifest(key))
    if not wanted:
        return []

    existing = set(
        (
            await session.execute(
                select(WorkspaceAppInstallation.application_key).where(
                    WorkspaceAppInstallation.workspace_id == workspace_id,
                    WorkspaceAppInstallation.application_key.in_(wanted),
                )
            )
        )
        .scalars()
        .all()
    )
    fresh = [key for key in wanted if key not in existing]
    for key in fresh:
        session.add(
            WorkspaceAppInstallation(
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                application_key=key,
                state="active",
                is_active=True,
                installed_at=datetime.now(UTC),
            )
        )
    await session.flush()
    return fresh


async def _install_after_workspace_created(session, *, tenant_id, workspace_id) -> None:
    """A new workspace is licensed immediately, not when the setup dialog closes.

    The gate refuses a workspace with no installation rows, and the setup screens
    are themselves gated, so waiting for setup completion deadlocked a fresh shop.
    ``install_entitled`` is idempotent and installs only what the plan covers, so
    calling it here costs one query per workspace and never reopens a product
    somebody closed on purpose.
    """
    await install_entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)


async def _install_after_setup(ctx, result: dict) -> None:
    """Hook for core's setup completion: licensed products become installed ones."""
    workspace_id = getattr(ctx, "workspace_id", None)
    if workspace_id is None:
        return
    result["applications_installed"] = await install_entitled(
        ctx.session, tenant_id=ctx.tenant_id, workspace_id=workspace_id
    )


register_setup_completed_hook(_install_after_setup)
register_workspace_created_hook(_install_after_workspace_created)


async def _install_after_licence_granted(session, *, tenant_id) -> None:
    """The plan was sold a moment after the workspace existed; install it now.

    Registration seeds the workspace, then the trial subscription, then the plan's
    inclusions - so the workspace-created hook above ran while `entitled()` was
    still empty. Without this second pass a fresh shop keeps a subscription and no
    installation rows, and every gated route answers `workspace_not_configured`.
    Idempotent for the same reason the first pass is.
    """
    # Read through SQL rather than importing the identity layer's models:
    # applications may not import identity, and test_module_boundaries says so.
    workspace_ids = (
        (
            await session.execute(
                sa_text("SELECT id FROM workspaces WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
        )
        .scalars()
        .all()
    )
    for workspace_id in workspace_ids:
        await install_entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)


async def _write_plan_inclusions(session, *, tenant_id) -> None:
    """Give the tenant the rows its subscription says it bought, before anything installs.

    Registered ahead of the install hook on purpose: `install_entitled` reads `entitled()`,
    which reads these rows, so writing them after would install nothing. A licence that is
    granted without them is the dead-store bug this hook exists to prevent.

    The keys come from the sector the account opened on (`app.core.sectors`), so a clothing
    store gets its shop and its customers and nothing else. A sector with no keys yet is a
    sector that is not open for signup; identity refuses it before this runs.
    """
    from app.core.sectors import sector_for
    from app.platform.applications.models import PlanApplicationInclusion
    from app.platform.billing.models import Plan, Subscription

    # Read through SQL, like the workspace ids above: applications may not import identity,
    # and `Tenant` never lived in billing. This line used to name it there, so the import
    # raised inside the licence hook and every signup rolled back — every new customer got a
    # dead store instead of a subscription. tests/test_imports_resolve.py now holds every
    # `from app.… import …` in the tree to a name that exists.
    application_key = (
        await session.execute(
            sa_text("SELECT application_key FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
    ).scalar_one_or_none()
    specs = {
        "active": sector_for(application_key).free,
        "trialing": (*sector_for(application_key).free, *sector_for(application_key).trial),
    }
    rows = (
        await session.execute(
            sa.select(Subscription.plan_id, Subscription.status)
            .join(Plan, Plan.id == Subscription.plan_id)
            .where(
                Subscription.tenant_id == tenant_id,
                Subscription.status.in_(["trialing", "active", "past_due"]),
            )
        )
    ).all()
    for plan_id, status in rows:
        keys = specs.get("trialing" if status == "trialing" else "active", ())
        if not keys:
            continue
        existing = set(
            (
                await session.execute(
                    sa.select(PlanApplicationInclusion.application_key).where(
                        PlanApplicationInclusion.tenant_id == tenant_id,
                        PlanApplicationInclusion.plan_id == plan_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for key in keys:
            if key in existing:
                continue
            session.add(
                PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key)
            )
    await session.flush()


register_licence_granted_hook(_write_plan_inclusions)
register_licence_granted_hook(_install_after_licence_granted)


async def ensure_plan_inclusions(
    session, *, tenant_id, plan_id, keys: list[str] | tuple[str, ...]
) -> int:
    """Write the plan's inclusion rows for one tenant, if they are not there yet.

    This lives here, not in billing, because `plan_application_inclusions` is this layer's
    table and `apparel.purchasing` is this layer's vocabulary. Billing only knows a plan has
    inclusions; what they are called is not its business.
    """
    from app.platform.applications.models import PlanApplicationInclusion

    existing = set(
        (
            await session.execute(
                sa.select(PlanApplicationInclusion.application_key).where(
                    PlanApplicationInclusion.tenant_id == tenant_id,
                    PlanApplicationInclusion.plan_id == plan_id,
                )
            )
        )
        .scalars()
        .all()
    )
    written = 0
    for key in keys:
        if key in existing:
            continue
        session.add(
            PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key)
        )
        written += 1
    await session.flush()
    return written


async def install_entitled_many(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_ids: list[uuid.UUID],
) -> dict[str, list[str]]:
    """Install for every workspace of an account, one by one.

    The hook only fires when setup finishes, so an account that finished setup
    before this module existed has no rows and the gate cannot speak for it. This
    is the path that catches those up: it takes the workspace ids rather than
    reading them, so it stays a function of its inputs and cannot quietly widen
    its own scope.
    """
    installed: dict[str, list[str]] = {}
    for workspace_id in workspace_ids:
        keys = await install_entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)
        if keys:
            installed[str(workspace_id)] = keys
    return installed
