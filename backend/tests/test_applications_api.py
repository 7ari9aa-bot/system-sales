"""The surface the settings screen reads: what this workspace has, and installing it.

The route had been deleted in the November revert while the interface kept calling
it, so the "applications in this business" card was asking a 404. These tests drive
the two handlers against real rows, because the thing that broke was the seam
between the manifest registry, the billing tables and the installation rows.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.install import install_entitled, install_entitled_many
from app.modules.applications.manifests import all_manifests
from app.modules.applications.models import PlanApplicationInclusion, WorkspaceAppInstallation
from app.modules.applications.router import install_applications, list_applications
from app.modules.billing.models import Plan, Subscription
from app.modules.identity.deps import TenantContext
from app.modules.identity.models import Workspace


async def _workspace(db: AsyncSession, tenant_id: uuid.UUID, name: str = "Shop") -> Workspace:
    ws = Workspace(tenant_id=tenant_id, name=name, slug=uuid.uuid4().hex[:12])
    db.add(ws)
    await db.flush()
    return ws


async def _entitle(db: AsyncSession, tenant_id: uuid.UUID, *application_keys: str) -> None:
    """Give the seeded plan these inclusions for THIS account only.

    ``plans`` is a global catalog the tenant role may only read; inclusions are
    tenant-scoped rows, so adding them here changes what this account bought and
    nothing else. The test transaction rolls them back.
    """
    plan_id = (await db.execute(select(Plan.id).where(Plan.code == "basic"))).scalar_one()
    db.add(Subscription(tenant_id=tenant_id, plan_id=plan_id, status="active"))
    for key in application_keys:
        db.add(PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key))
    await db.flush()


def _ctx(tenant_ctx, workspace: Workspace | None) -> TenantContext:
    return TenantContext(
        session=tenant_ctx.session,
        user=tenant_ctx.user,
        tenant_id=tenant_ctx.tenant_id,
        role_code=tenant_ctx.role.code,
        permission_codes=set(),
        workspace_id=workspace.id if workspace else None,
    )


async def _states(db: AsyncSession, workspace_id: uuid.UUID) -> dict[str, str]:
    rows = (
        await db.execute(
            select(WorkspaceAppInstallation.application_key, WorkspaceAppInstallation.state).where(
                WorkspaceAppInstallation.workspace_id == workspace_id
            )
        )
    ).all()
    return {key: state for key, state in rows}


async def test_install_records_only_what_the_subscription_covers(
    db: AsyncSession, tenant_ctx
) -> None:
    ws = await _workspace(db, tenant_ctx.tenant_id)
    await _entitle(db, tenant_ctx.tenant_id, "retail.core")

    result = await install_applications(_ctx(tenant_ctx, ws))

    assert result["installed"] == ["retail.core"]
    assert await _states(db, ws.id) == {"retail.core": "active"}


async def test_install_installs_dependencies_first(db: AsyncSession, tenant_ctx) -> None:
    """A product whose base application is missing would be unusable, so order matters."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    await _entitle(db, tenant_ctx.tenant_id, "retail.warehouse", "retail.core")

    result = await install_applications(_ctx(tenant_ctx, ws))

    assert result["installed"].index("retail.core") < result["installed"].index("retail.warehouse")


async def test_install_is_idempotent_and_never_reopens_a_closed_product(
    db: AsyncSession, tenant_ctx
) -> None:
    """Asking twice is a no-op, and a product somebody switched off stays off."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    await _entitle(db, tenant_ctx.tenant_id, "retail.core")
    await install_applications(_ctx(tenant_ctx, ws))

    again = await install_applications(_ctx(tenant_ctx, ws))
    assert again["installed"] == []

    row = (
        await db.execute(
            select(WorkspaceAppInstallation).where(
                WorkspaceAppInstallation.workspace_id == ws.id,
                WorkspaceAppInstallation.application_key == "retail.core",
            )
        )
    ).scalar_one()
    row.is_active = False
    row.state = "disabled"
    await db.flush()

    third = await install_applications(_ctx(tenant_ctx, ws))
    assert third["installed"] == []
    assert (await _states(db, ws.id))["retail.core"] == "disabled"


async def test_install_without_a_workspace_is_a_conflict(db: AsyncSession, tenant_ctx) -> None:
    """No workspace in the context means there is no business to install into."""
    with pytest.raises(HTTPException) as refused:
        await install_applications(_ctx(tenant_ctx, None))
    assert refused.value.status_code == 409


async def test_install_many_catches_up_every_workspace_of_the_account(
    db: AsyncSession, tenant_ctx
) -> None:
    first = await _workspace(db, tenant_ctx.tenant_id, "First")
    second = await _workspace(db, tenant_ctx.tenant_id, "Second")
    await _entitle(db, tenant_ctx.tenant_id, "retail.core")

    installed = await install_entitled_many(
        db, tenant_id=tenant_ctx.tenant_id, workspace_ids=[first.id, second.id]
    )

    assert installed == {str(first.id): ["retail.core"], str(second.id): ["retail.core"]}


async def test_a_workspace_that_bought_nothing_gets_no_rows(db: AsyncSession, tenant_ctx) -> None:
    """No subscription, no installations: the account is not handed a free product."""
    ws = await _workspace(db, tenant_ctx.tenant_id)

    assert await install_entitled(db, tenant_id=tenant_ctx.tenant_id, workspace_id=ws.id) == []
    assert await _states(db, ws.id) == {}


async def test_the_list_judges_every_manifest_for_this_workspace(
    db: AsyncSession, tenant_ctx
) -> None:
    """The screen gets one row per application, and the closed ones say why."""
    ws = await _workspace(db, tenant_ctx.tenant_id)
    await _entitle(db, tenant_ctx.tenant_id, "retail.core")
    await install_applications(_ctx(tenant_ctx, ws))

    payload = await list_applications(_ctx(tenant_ctx, ws))
    rows = {row["key"]: row for row in payload["applications"]}

    assert set(rows) == {m.key for m in all_manifests()}
    assert rows["retail.core"]["allowed"] is True
    assert rows["retail.purchasing"]["allowed"] is False
    assert rows["retail.purchasing"]["reason"] == "not_entitled"
    assert rows["retail.purchasing"]["title_ar"]


async def test_the_list_reports_an_unsubscribed_workspace_as_closed(
    db: AsyncSession, tenant_ctx
) -> None:
    ws = await _workspace(db, tenant_ctx.tenant_id)
    payload = await list_applications(_ctx(tenant_ctx, ws))

    rows = {row["key"]: row for row in payload["applications"]}
    assert all(row["allowed"] is False for row in rows.values())
    assert rows["retail.core"]["reason"] == "not_entitled"


def test_the_routes_are_mounted_on_the_app() -> None:
    """The card asked a 404 for three days: a handler nobody mounted is not a route."""
    from app.main import create_app

    # The app holds included routers lazily, so the published schema is what proves
    # a path exists rather than walking app.routes.
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/applications" in paths
    assert "/api/v1/applications/install" in paths
