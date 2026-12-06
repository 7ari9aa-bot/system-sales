"""A business that paid for products must arrive with them installed.

Licensing and installation are different questions, and the gap between them was
real: a subscription wrote entitlements and stopped, so every workspace read as
"not provisioned" and the installation gates could not speak for it. These tests
drive the two paths that create the missing side of that pair — a new
subscription (seed the workspaces that exist) and a new workspace (seed what the
subscription already covers) — against real rows, because the thing that was
missing was the seam, not the logic on either side.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.models import PlanApplicationInclusion, WorkspaceAppInstallation
from app.modules.billing.models import Plan
from app.modules.billing.services.subscriptions import BillingService
from app.modules.identity.models import Workspace
from app.modules.identity.services.hierarchy import HierarchyService


async def _inclusions(db: AsyncSession, tenant_id: uuid.UUID, *application_keys: str) -> None:
    """Give the seeded plan these inclusions for THIS account only."""
    plan_id = (await db.execute(select(Plan.id).where(Plan.code == "basic"))).scalar_one()
    for key in application_keys:
        db.add(PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key))
    await db.flush()


async def _workspace(db: AsyncSession, tenant_id: uuid.UUID, name: str) -> Workspace:
    ws = Workspace(tenant_id=tenant_id, name=name, slug=uuid.uuid4().hex[:12])
    db.add(ws)
    await db.flush()
    return ws


async def _enable_multi_branch(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """A second workspace is a second branch: the gate must be on first."""
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_id).set("organization.multi_branch", True, permissions=None)


async def _installed(db: AsyncSession, workspace_id: uuid.UUID) -> dict[str, bool]:
    rows = (
        await db.execute(
            select(
                WorkspaceAppInstallation.application_key,
                WorkspaceAppInstallation.is_active,
            ).where(WorkspaceAppInstallation.workspace_id == workspace_id)
        )
    ).all()
    return {key: active for key, active in rows}


async def test_a_new_subscription_installs_for_the_businesses_that_already_exist(
    db: AsyncSession, tenant_ctx
) -> None:
    """The account that subscribes today must not wait for someone to press a button."""
    tenant_id = tenant_ctx.tenant_id
    first = await _workspace(db, tenant_id, "First shop")
    second = await _workspace(db, tenant_id, "Second shop")
    await _inclusions(db, tenant_id, "retail.core", "retail.purchasing")

    await BillingService.start_trial(db, tenant_id, plan_code="basic")

    for ws in (first, second):
        installed = await _installed(db, ws.id)
        assert installed.get("retail.core") is True, f"{ws.name} did not get the core"
        assert installed.get("retail.purchasing") is True, f"{ws.name} missed a dependency"


async def test_a_subscription_with_no_businesses_yet_installs_nothing_and_does_not_fail(
    db: AsyncSession, tenant_ctx
) -> None:
    """Onboarding order is not fixed: subscribing before creating the shop is legal.

    fe2026120315 — "no businesses yet" no longer exists: every tenant is born
    with its Main workspace, so a trial installs for exactly that one shop and
    nothing else. The empty-install case this test used to prove is now the
    Main workspace alone.
    """
    tenant_id = tenant_ctx.tenant_id
    await _inclusions(db, tenant_id, "retail.core")

    subscription = await BillingService.start_trial(db, tenant_id, plan_code="basic")

    assert subscription.id is not None
    installed = await _installed(db, tenant_ctx.tenant.workspace_id)
    assert installed.get("retail.core") is True
    rows = (
        await db.execute(
            select(WorkspaceAppInstallation.workspace_id).where(
                WorkspaceAppInstallation.tenant_id == tenant_id
            )
        )
    ).all()
    assert rows, "the trial installs for the one shop that exists"
    assert {row[0] for row in rows} == {tenant_ctx.tenant.workspace_id}, (
        "installations exist only for the Main workspace — no other shop was invented"
    )


async def test_a_business_created_after_the_subscription_arrives_installed(
    db: AsyncSession, tenant_ctx
) -> None:
    """The second shop opens with its products on, not as an unprovisioned shell."""
    tenant_id = tenant_ctx.tenant_id
    await _inclusions(db, tenant_id, "retail.core")
    await BillingService.start_trial(db, tenant_id, plan_code="basic")
    await _enable_multi_branch(db, tenant_id)

    created = await HierarchyService.create_workspace(
        db, tenant_id, name="New shop", slug=uuid.uuid4().hex[:12]
    )

    installed = await _installed(db, created.id)
    assert installed.get("retail.core") is True


async def test_a_business_on_an_account_without_a_subscription_gets_no_rows(
    db: AsyncSession, tenant_ctx
) -> None:
    """Creating a shop is not a purchase: nothing is installed for free."""
    tenant_id = tenant_ctx.tenant_id
    await _enable_multi_branch(db, tenant_id)

    created = await HierarchyService.create_workspace(
        db, tenant_id, name="Unpaid shop", slug=uuid.uuid4().hex[:12]
    )

    assert await _installed(db, created.id) == {}


async def test_the_workspace_path_installs_only_what_was_bought(
    db: AsyncSession, tenant_ctx
) -> None:
    """A plan covering one application must not hand over the catalogue.

    Starting the subscription now writes the plan's own inclusions (basic runs a whole
    retail operation), so the test narrows them back to one on purpose: what is being
    proved is that the installer follows the inclusions and nothing else, not what the
    basic plan happens to contain.
    """
    tenant_id = tenant_ctx.tenant_id
    await BillingService.start_trial(db, tenant_id, plan_code="basic")
    await db.execute(
        delete(PlanApplicationInclusion).where(
            PlanApplicationInclusion.tenant_id == tenant_id,
            PlanApplicationInclusion.application_key != "retail.core",
        )
    )
    await db.flush()

    await _enable_multi_branch(db, tenant_id)
    created = await HierarchyService.create_workspace(
        db, tenant_id, name="Core only", slug=uuid.uuid4().hex[:12]
    )

    assert set(await _installed(db, created.id)) == {"retail.core"}
