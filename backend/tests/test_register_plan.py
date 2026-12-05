"""Registration carries the pricing plan through to the tenant's trial
(audit F16).

Before this, ``/register?plan=pro`` was dropped on the floor — every signup
trialled on starter no matter which pricing card was clicked. These tests pin
the carry-through: a real priced plan is honoured, an unknown code and the
contact-sales-only enterprise tier fall back to starter, and a malformed code
never refuses the signup.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.models import Plan
from app.modules.billing.service import BillingService
from app.modules.identity.schemas import RegisterRequest
from app.modules.identity.services.auth import AuthService


async def _require_seeded_plan(db: AsyncSession, code: str) -> Plan:
    """The plan rows come from ``scripts/provision.py`` (the seed catalogue:
    starter 0, basic 590, pro 1500, business 3500, enterprise 0).

    ``plans`` is SELECT-only for the runtime role — the app can never insert
    a plan — so tests must not plant rows through the test session the way
    other fixtures do. If the catalogue is missing, the database was never
    provisioned; say so instead of failing on a permission error.
    """
    plan = (await db.execute(select(Plan).where(Plan.code == code))).scalar_one_or_none()
    assert plan is not None, f"plan {code!r} missing — run scripts/provision.py"
    return plan


async def _trial_plan_code(db: AsyncSession, tenant_id: uuid.UUID) -> str | None:
    subscription = await BillingService.get_subscription(db, tenant_id)
    if subscription is None:
        return None
    plan = (await db.execute(select(Plan).where(Plan.id == subscription.plan_id))).scalar_one()
    return plan.code


def _email() -> str:
    return f"plan-{uuid.uuid4().hex[:8]}@test.local"


async def test_register_with_plan_code_trials_on_that_plan(db: AsyncSession):
    await _require_seeded_plan(db, "starter")
    await _require_seeded_plan(db, "pro")

    _user, tenant = await AuthService.register(
        db,
        tenant_name="Plan Tenant",
        tenant_slug=f"plan-{uuid.uuid4().hex[:8]}",
        email=_email(),
        password="Str0ng-Test-Passphrase-2026",
        full_name="Plan Owner",
        plan_code="pro",
    )

    assert await _trial_plan_code(db, tenant.id) == "pro"


async def test_register_with_unknown_plan_falls_back_to_starter(db: AsyncSession):
    await _require_seeded_plan(db, "starter")

    _user, tenant = await AuthService.register(
        db,
        tenant_name="Plan Tenant",
        tenant_slug=f"plan-{uuid.uuid4().hex[:8]}",
        email=_email(),
        password="Str0ng-Test-Passphrase-2026",
        full_name="Plan Owner",
        plan_code="no-such-plan",
    )

    assert await _trial_plan_code(db, tenant.id) == "starter"


async def test_register_with_enterprise_plan_falls_back_to_starter(db: AsyncSession):
    # Enterprise is contact-sales (catalogue price 0, not starter) — a
    # self-serve signup must not trial on it.
    await _require_seeded_plan(db, "starter")
    await _require_seeded_plan(db, "enterprise")

    _user, tenant = await AuthService.register(
        db,
        tenant_name="Plan Tenant",
        tenant_slug=f"plan-{uuid.uuid4().hex[:8]}",
        email=_email(),
        password="Str0ng-Test-Passphrase-2026",
        full_name="Plan Owner",
        plan_code="enterprise",
    )

    assert await _trial_plan_code(db, tenant.id) == "starter"


async def test_register_without_plan_trials_on_starter(db: AsyncSession):
    await _require_seeded_plan(db, "starter")

    _user, tenant = await AuthService.register(
        db,
        tenant_name="Plan Tenant",
        tenant_slug=f"plan-{uuid.uuid4().hex[:8]}",
        email=_email(),
        password="Str0ng-Test-Passphrase-2026",
        full_name="Plan Owner",
    )

    assert await _trial_plan_code(db, tenant.id) == "starter"


def test_register_request_drops_a_malformed_plan_code():
    request = RegisterRequest(
        email="a@b.co",
        password="Str0ng-Test-Passphrase-2026",
        plan_code="PRO!!",
    )
    assert request.plan_code is None


def test_register_request_keeps_a_wellformed_plan_code():
    request = RegisterRequest(
        email="a@b.co",
        password="Str0ng-Test-Passphrase-2026",
        plan_code="pro",
    )
    assert request.plan_code == "pro"
