"""A plan that sells a shop includes the shop — in code, in the DB, and through the gate.

The gate's last question is "does the subscription include this?", and nothing ever wrote
an inclusion, so every plan entitled nothing: the live dashboard printed ``not_entitled``
over a store that had been selling, the installer had nothing to install, and a paying
account would have been refused its own core. These tests hold the three parts together:
the mapping names real applications, starting a subscription writes them, and the gate
then opens the core while still closing what the plan does not include.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.plan_applications import PLAN_APPLICATIONS, inclusions_for
from app.modules.applications.access import AccessFacts
from app.modules.applications.dependencies import evaluate
from app.modules.applications.inclusions import (
    reconcile_plan_inclusions,
    seed_plan_inclusions,
)
from app.modules.applications.manifests import REGISTRY
from app.modules.applications.models import PlanApplicationInclusion
from app.modules.applications.repository import entitled
from app.modules.billing.services.subscriptions import BillingService

pytestmark = pytest.mark.asyncio


def test_every_plan_names_only_applications_that_exist() -> None:
    for plan_code, keys in PLAN_APPLICATIONS.items():
        unknown = keys - set(REGISTRY)
        assert not unknown, (
            f"{plan_code} includes applications that do not exist: {sorted(unknown)}"
        )


def test_a_plan_that_sells_a_shop_includes_the_core() -> None:
    for plan_code in PLAN_APPLICATIONS:
        assert "retail.core" in inclusions_for(plan_code), f"{plan_code} cannot run a shop"


def test_a_plan_that_sells_ai_agents_includes_the_sales_assistant() -> None:
    """UX pass 1, bug 2: the starter plan sells "1 AI agent" (its ``ai_agents``
    limit, rendered on the pricing page) and the sidebar offers the sales
    assistant to every user — but the ladder gave starter/basic/pro no
    ``ai.business_intelligence``, so the gate answered ``not_entitled`` and a
    fresh owner was told to "contact the shop owner" while being the owner.
    A plan that sells an agent must entitle the merchant-facing one; the
    customer-facing assistant (``ai.customer_support``) stays a paid-tier add-on.
    """
    import importlib.util  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    backend = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("provision", backend / "scripts" / "provision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for code, _name, _price, features in module.PLANS:
        if features.get("ai_agents") is None:
            continue  # unlimited agents: enterprise, already the whole release
        assert features["ai_agents"] >= 1, f"{code} sells no AI agent at all"
        assert "ai.business_intelligence" in inclusions_for(code), (
            f"{code} sells {features['ai_agents']} AI agent(s) but the gate "
            "would refuse the sales assistant as not_entitled"
        )


def test_enterprise_includes_the_whole_release() -> None:
    assert inclusions_for("enterprise") == frozenset(REGISTRY)


def test_an_unknown_plan_includes_nothing() -> None:
    """Unknown denies: a plan code nobody defined must not read as everything."""
    assert inclusions_for("platinum") == frozenset()
    assert inclusions_for(None) == frozenset()


async def test_starting_a_subscription_writes_the_plans_applications(db, tenant_ctx) -> None:
    written = await seed_plan_inclusions(db, tenant_id=tenant_ctx.tenant_id, plan_code="starter")

    assert sorted(written) == sorted(inclusions_for("starter"))
    rows = (
        await db.execute(
            select(PlanApplicationInclusion.application_key).where(
                PlanApplicationInclusion.tenant_id == tenant_ctx.tenant_id
            )
        )
    ).scalars()
    assert set(rows) == set(inclusions_for("starter"))


async def test_seeding_twice_writes_nothing_the_second_time(db, tenant_ctx) -> None:
    await seed_plan_inclusions(db, tenant_id=tenant_ctx.tenant_id, plan_code="pro")

    again = await seed_plan_inclusions(db, tenant_id=tenant_ctx.tenant_id, plan_code="pro")

    assert again == []
    rows = (
        await db.execute(
            select(PlanApplicationInclusion.application_key).where(
                PlanApplicationInclusion.tenant_id == tenant_ctx.tenant_id
            )
        )
    ).scalars()
    assert len(list(rows)) == len(inclusions_for("pro"))


async def test_the_gate_opens_the_core_and_still_closes_what_was_not_sold(db, tenant_ctx) -> None:
    """The real chain: subscription start -> inclusions -> entitled() -> verdict."""
    subscription = await BillingService.start_trial(
        db, tenant_ctx.tenant_id, plan_code="starter", days=14
    )
    assert subscription is not None

    licensed = await entitled(db, tenant_id=tenant_ctx.tenant_id, workspace_id=None)
    assert "retail.core" in licensed
    assert "growth.marketing" not in licensed

    # `provisioned=False` is what the route dependency passes for a workspace with no
    # installation rows, which is this account: onboarding has not run yet.
    opened = evaluate(
        AccessFacts(application_key="retail.core", entitled_applications=licensed),
        "retail.core",
        provisioned=False,
    )
    assert opened.allowed, opened.reason

    denied = evaluate(
        AccessFacts(application_key="growth.marketing", entitled_applications=licensed),
        "growth.marketing",
        provisioned=False,
    )
    assert not denied.allowed
    assert denied.reason == "not_entitled"


async def test_two_accounts_on_one_plan_each_hold_their_own_inclusion(
    db: AsyncSession, tenant_ctx
) -> None:
    """The same plan's application for two accounts is two rows, not a collision.

    The constraint that shipped with the table was (plan_id, application_key), which
    let the first account to subscribe take the plan's slot for every other account:
    the second one hit a unique violation. Production had already been given the
    three-column constraint by hand, so the shipped shape only showed up when a
    backfill ran against the live schema and the API crash-looped at boot.
    """
    first = tenant_ctx.tenant_id
    second = uuid.uuid4()
    await db.execute(
        text(
            "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
            "is_active, created_at, updated_at) VALUES "
            "(CAST(md5(:slug || '::ws') AS UUID), NULL, 'WS', :slug || '-ws', "
            "true, now(), now())) "
            "INSERT INTO tenants (id, slug, name, lifecycle_state, workspace_id) "
            "VALUES (:id, :slug, :name, 'active', CAST(md5(:slug || '::ws') AS UUID))"
        ),
        {"id": str(second), "slug": f"second-{second.hex[:8]}", "name": "Second account"},
    )
    await db.flush()

    await bind_tenant(db, first)
    await BillingService.start_trial(db, first, plan_code="starter")
    await bind_tenant(db, second)
    await BillingService.start_trial(db, second, plan_code="starter")

    for tenant_id in (first, second):
        # Bound to the account being read: RLS hides the other one's rows, which is the
        # isolation working, not a missing inclusion.
        await bind_tenant(db, tenant_id)
        keys = (
            (
                await db.execute(
                    text(
                        "SELECT application_key FROM plan_application_inclusions "
                        "WHERE tenant_id = :tid"
                    ),
                    {"tid": str(tenant_id)},
                )
            )
            .scalars()
            .all()
        )
        assert set(keys) == set(inclusions_for("starter")), f"{tenant_id} lost its rights"


async def test_reconciliation_drops_undeclared_applications_and_restores_promised_ones(
    db: AsyncSession, tenant_ctx
) -> None:
    """A live account's rows become exactly its plan's promise.

    Production carried seven `apparel.*` keys per plan — a sector, not an application —
    and every plan carried the same set, so a free account held the paid applications.
    `growth.marketing` was missing from plans that promise it. The gate reads these rows,
    so the drift is a wrong answer on the applications screen, not cosmetic data.
    """
    tenant_id = tenant_ctx.tenant_id
    await BillingService.start_trial(db, tenant_id, plan_code="starter")
    plan_id = (await db.execute(text("SELECT id FROM plans WHERE code = 'starter'"))).scalar_one()

    await db.execute(
        text(
            "INSERT INTO plan_application_inclusions "
            "(id, tenant_id, plan_id, application_key, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :tid, :pid, 'apparel.ai_support', now(), now())"
        ),
        {"tid": str(tenant_id), "pid": str(plan_id)},
    )
    await db.execute(
        text(
            "DELETE FROM plan_application_inclusions "
            "WHERE tenant_id = :tid AND application_key = 'retail.core'"
        ),
        {"tid": str(tenant_id)},
    )

    # An account with no live subscription keeps undeclared rows until the purge runs,
    # and those rows would be read by the gate the moment it subscribes.
    await db.execute(
        text(
            "INSERT INTO plan_application_inclusions "
            "(id, tenant_id, plan_id, application_key, created_at, updated_at) "
            "VALUES (gen_random_uuid(), :tid, :pid, 'apparel.customers', now(), now())"
        ),
        {"tid": str(tenant_id), "pid": str(plan_id)},
    )

    await reconcile_plan_inclusions(db, tenant_id=tenant_id)

    keys = set(
        (
            await db.execute(
                text(
                    "SELECT application_key FROM plan_application_inclusions WHERE tenant_id = :tid"
                ),
                {"tid": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )
    assert keys == set(inclusions_for("starter"))
    assert "apparel.ai_support" not in keys
    assert "apparel.customers" not in keys
    assert "retail.core" in keys
