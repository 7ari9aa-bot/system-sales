"""A new signup gets a shop that works, and a trial that ends by itself.

Before this, a tenant created while `plans` was empty got no subscription at all: `entitled()`
returned nothing, `install_entitled` installed nothing, and every gated route answered
`workspace_not_configured`. The store was born dead and nothing said so — the only trace was
a warning in a log.

The owner's decision (2026-11-29) is what these tests pin down: the free plan is permanent,
Pro is fourteen days on top of it, and the trial stops counting on its own date rather than
waiting for a sweep to run.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.platform.billing.services.plans import (
    FREE_INCLUSIONS,
    FREE_PLAN,
    TRIAL_DAYS,
    TRIAL_INCLUSIONS,
    TRIAL_PLAN,
)


def test_the_free_plan_is_permanent_and_the_trial_is_not() -> None:
    assert FREE_PLAN.price == 0.0, "the free tier has to actually be free"
    assert TRIAL_PLAN.price > 0, "the trial is a paid plan being lent, not a second free tier"
    assert TRIAL_DAYS == 14


def test_free_is_a_subset_of_the_trial() -> None:
    """Nobody may lose the shop itself when the trial ends."""
    assert set(FREE_INCLUSIONS) <= set(TRIAL_INCLUSIONS)
    assert "apparel" in FREE_INCLUSIONS, "the shop is not an add-on"
    assert set(TRIAL_INCLUSIONS) - set(FREE_INCLUSIONS), "the trial must turn something on"


def test_the_paid_add_ons_are_not_in_the_free_tier() -> None:
    paid = {"apparel.purchasing", "apparel.warehouse", "apparel.inventory_advanced"}
    assert not (paid & set(FREE_INCLUSIONS)), "free would be the paid tier then"
    assert paid <= set(TRIAL_INCLUSIONS)


def test_trial_days_is_not_a_limit_anyone_can_exhaust() -> None:
    """It is a duration, so it must not become an entitlement row like `max_users`."""
    assert "trial_days" in FREE_PLAN.features
    assert "trial_days" not in FREE_INCLUSIONS


# --- behaviour, when a database is reachable -----------------------------------------


@pytest.mark.asyncio
async def test_a_fresh_tenant_is_entitled_to_its_shop(db, tenant_ctx) -> None:
    from app.platform.applications.repository import entitled
    from app.platform.billing.service import BillingService

    result = await BillingService.provision_signup(db, tenant_ctx.tenant.id)
    assert result["provisioned"] is True, "a new tenant must get its plan here"

    keys = await entitled(db, tenant_id=tenant_ctx.tenant.id, workspace_id=None)
    assert "apparel" in keys, "a new shop that cannot open is the bug this fixes"
    assert "apparel.purchasing" in keys, "the trial should be on"


@pytest.mark.asyncio
async def test_provisioning_twice_does_not_duplicate_the_subscription(db, tenant_ctx) -> None:
    from app.platform.billing.service import BillingService

    first = await BillingService.provision_signup(db, tenant_ctx.tenant.id)
    second = await BillingService.provision_signup(db, tenant_ctx.tenant.id)
    assert first["provisioned"] is True
    assert second == {"provisioned": False, "reason": "already_subscribed"}


@pytest.mark.asyncio
async def test_the_trial_stops_granting_when_its_date_passes(db, tenant_ctx) -> None:
    """The downgrade is a date, not a job: nothing has to run for the free tier to remain."""
    import sqlalchemy as sa

    from app.platform.applications.repository import entitled
    from app.platform.billing.service import BillingService

    await BillingService.provision_signup(db, tenant_ctx.tenant.id)
    await db.execute(
        sa.text(
            "UPDATE subscriptions SET current_period_end = :past "
            "WHERE tenant_id = :t AND status = 'trialing'"
        ),
        {"past": datetime.now(UTC) - timedelta(days=1), "t": str(tenant_ctx.tenant.id)},
    )
    keys = await entitled(db, tenant_id=tenant_ctx.tenant.id, workspace_id=None)
    assert "apparel" in keys, "the free plan has no end date and must survive the trial"
    assert "apparel.purchasing" not in keys, "an expired trial must stop granting Pro"
