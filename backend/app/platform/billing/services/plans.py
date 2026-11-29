"""The plan a new shop actually gets, and what "free" and "trial" mean here.

The owner's decision (2026-11-29): a new signup starts on a free plan that is permanent,
plus fourteen days of Pro on top. The free plan is not a trial — the shop keeps working
after the fourteen days, with fewer things turned on — and the trial is not a separate
account state, it is a second subscription row that stops counting when its period ends.

Until now the catalog was an environment fact: if `provision.py` had not run, `plans` was
empty, the bootstrap skipped the subscription with a warning, `entitled()` returned nothing
and the brand-new shop answered `workspace_not_configured` on every gated route. A customer
who has just signed up must never be that warning. So the two plans are written on demand,
idempotently, at the moment a tenant is created.

The split is deliberately conservative and easy to move later: everything a clothing shop
needs to sell (the `apparel` application and its customers) is free; the paid add-ons
(purchasing, warehouse, advanced inventory) come with Pro and go away with it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.applications.models import PlanApplicationInclusion
from app.platform.billing.models import Plan


@dataclass(frozen=True)
class PlanSpec:
    code: str
    name: str
    price: float
    features: dict = field(default_factory=dict)
    inclusions: tuple[str, ...] = ()
    interval: str = "month"
    currency: str = "EGP"


#: What a clothing shop cannot function without: the shop itself, and its customers.
FREE_INCLUSIONS: tuple[str, ...] = ("apparel", "apparel.customers")

#: What the fourteen days turn on. Nothing here is deleted when they end — the inclusion
#: rows belong to the Pro plan, so the free subscription simply stops being the one that
#: is read.
TRIAL_INCLUSIONS: tuple[str, ...] = (
    *FREE_INCLUSIONS,
    "apparel.purchasing",
    "apparel.warehouse",
    "apparel.inventory_advanced",
)

#: The permanent free tier. Limits are placeholders chosen to be useful rather than
#: generous: one shop, three people, one agent.
FREE_PLAN = PlanSpec(
    code="starter",
    name="Free",
    price=0.0,
    features={"max_users": 3, "ai_agents": 1, "branches": 1, "trial_days": 14},
    inclusions=FREE_INCLUSIONS,
)

TRIAL_PLAN = PlanSpec(
    code="pro",
    name="Pro",
    price=1500.0,
    features={"max_users": 15, "ai_agents": 10, "branches": 5},
    inclusions=TRIAL_INCLUSIONS,
)

TRIAL_DAYS = 14


async def _ensure_plan(session: AsyncSession, spec: PlanSpec) -> Plan:
    plan = (
        await session.execute(sa.select(Plan).where(Plan.code == spec.code))
    ).scalar_one_or_none()
    if plan is None:
        plan = Plan(
            code=spec.code,
            name=spec.name,
            price=spec.price,
            currency=spec.currency,
            interval=spec.interval,
            features=dict(spec.features),
            is_active=True,
        )
        session.add(plan)
        await session.flush()
    return plan


async def _ensure_inclusions(session: AsyncSession, tenant_id, plan: Plan, keys: tuple[str, ...]):
    existing = set(
        (
            await session.execute(
                sa.select(PlanApplicationInclusion.application_key).where(
                    PlanApplicationInclusion.tenant_id == tenant_id,
                    PlanApplicationInclusion.plan_id == plan.id,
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
            PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan.id, application_key=key)
        )
    await session.flush()


async def ensure_catalog(session: AsyncSession, tenant_id) -> tuple[Plan, Plan]:
    """Both plans exist and are included for this tenant; returns (free, trial)."""
    free = await _ensure_plan(session, FREE_PLAN)
    trial = await _ensure_plan(session, TRIAL_PLAN)
    await _ensure_inclusions(session, tenant_id, free, FREE_PLAN.inclusions)
    await _ensure_inclusions(session, tenant_id, trial, TRIAL_PLAN.inclusions)
    return free, trial
