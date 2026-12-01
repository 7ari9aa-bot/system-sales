"""Turning a licensed product into an installed one.

Licensing and installation are different questions. A plan says what a business
may use; an installation says what it actually switched on. Until rows exist, a
workspace reads as "not provisioned" and the installation gates cannot speak for
it — so this module is what lets the gate say ``not_installed`` at all.

The rule here is deliberately conservative in both directions:

- install only what the live subscription entitles, so this can never hand out a
  product nobody paid for;
- install it as ``active``, because today a workspace with no rows is let through
  by the installation gates. Writing ``setup_required`` here would close screens
  that are open right now, which is a regression dressed as a cleanup. A product
  is closed on purpose by deactivating its row, not by provisioning it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.manifests import get_manifest, resolve_installation_order
from app.modules.applications.models import WorkspaceAppInstallation
from app.modules.applications.repository import entitled


async def install_entitled(
    session: AsyncSession, *, tenant_id: uuid.UUID, workspace_id: uuid.UUID
) -> list[str]:
    """Install every application the subscription covers, skipping what exists.

    Idempotent: rows already present are left alone, including one a person
    deliberately deactivated, so asking twice never reopens a product somebody
    closed on purpose. Dependencies are installed first, so a workspace never ends
    up with a product whose base application is missing.
    """
    licensed = await entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)
    # get_manifest raises on an unknown key, so a typo in billing can never
    # quietly install a product that does not exist.
    wanted = resolve_installation_order(sorted(key for key in licensed if get_manifest(key)))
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


async def install_entitled_many(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    workspace_ids: list[uuid.UUID],
) -> dict[str, list[str]]:
    """Install for several workspaces of one account, one by one.

    This is the catch-up path for an account whose workspaces finished setup
    before installations existed: it takes the ids rather than reading them, so it
    stays a function of its inputs and cannot quietly widen its own scope.
    """
    installed: dict[str, list[str]] = {}
    for workspace_id in workspace_ids:
        keys = await install_entitled(session, tenant_id=tenant_id, workspace_id=workspace_id)
        if keys:
            installed[str(workspace_id)] = keys
    return installed
