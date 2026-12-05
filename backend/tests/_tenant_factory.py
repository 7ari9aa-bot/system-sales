"""Workspace-first tenant creation for tests (fe2026120315).

``tenants.workspace_id`` is NOT NULL, so a bare ``Tenant(slug=...)`` can no
longer be flushed. Every test that needs a second tenant goes through here
(or through the ``make_tenant`` fixture in conftest, which is a thin wrapper
around :func:`make_tenant_row`): the workspace is born standalone and
back-linked after the tenant exists — the same order ``AuthService.register``
uses, because the two rows reference each other.

The caller's GUCs are restored afterwards, so the caller's tenant context is
untouched. The acting user is the currently bound ``app.user_id`` (the
tenant_ctx owner in fixture tests); pass ``owner_user_id`` explicitly when
the session has no user GUC bound (own-engine helpers).
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.ids import uuid7
from app.modules.identity.models import Tenant, Workspace


async def make_tenant_row(
    db: AsyncSession,
    *,
    slug: str | None = None,
    name: str = "Other",
    owner_user_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> Tenant:
    """Create a tenant that satisfies the one-workspace-per-store rule.

    ``tenant_id`` may be supplied when the caller already generated one
    (committed-tenant fixtures that purge by id in teardown).
    """
    tid = tenant_id or uuid.uuid4()
    workspace_id = uuid7()
    prev: dict[str, str | None] = {}
    for guc in ("app.tenant_id", "app.user_id", "app.workspace_id", "app.location_id"):
        prev[guc] = (
            await db.execute(sa.text("SELECT current_setting(:g, true)"), {"g": guc})
        ).scalar() or None
    # The workspace is born standalone (tenant_id NULL) and back-linked after
    # the tenant exists — a workspace pre-linked to a not-yet-existing tenant
    # trips workspaces_tenant_id_fkey. The user GUC must be bound before the
    # workspace insert: INSERT ... RETURNING admits the tenant-less row only
    # via the owner branch (owner_user_id = app.user_id).
    owner_id = owner_user_id or (prev["app.user_id"] and uuid.UUID(prev["app.user_id"]))
    assert owner_id, "make_tenant_row needs app.user_id bound or owner_user_id passed"
    if owner_user_id is not None:
        await db.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"),
            {"uid": str(owner_user_id)},
        )
    await bind_tenant(db, tid)
    workspace = Workspace(
        id=workspace_id,
        tenant_id=None,
        owner_user_id=owner_id,
        name=f"{name} Main Workspace",
        slug="main",
    )
    db.add(workspace)
    await db.flush()
    tenant = Tenant(
        id=tid,
        slug=slug or f"t-{uuid.uuid4().hex[:10]}",
        name=name,
        workspace_id=workspace_id,
    )
    db.add(tenant)
    await db.flush()
    workspace.tenant_id = tid
    await db.flush()
    for guc, value in prev.items():
        await db.execute(
            sa.text("SELECT set_config(:g, :v, true)"), {"g": guc, "v": value}
        )
    return tenant
