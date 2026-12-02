"""A plan that sells a shop includes the shop — in code, in the DB, and through the gate.

The gate's last question is "does the subscription include this?", and nothing ever wrote
an inclusion, so every plan entitled nothing: the live dashboard printed ``not_entitled``
over a store that had been selling, the installer had nothing to install, and a paying
account would have been refused its own core. These tests hold the three parts together:
the mapping names real applications, starting a subscription writes them, and the gate
then opens the core while still closing what the plan does not include.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.plan_applications import PLAN_APPLICATIONS, inclusions_for
from app.modules.applications.access import AccessFacts
from app.modules.applications.dependencies import evaluate
from app.modules.applications.inclusions import seed_plan_inclusions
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
