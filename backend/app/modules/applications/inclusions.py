"""Turn a plan's applications into the inclusion rows the gate reads.

A plan is a promise and an inclusion row is that promise written down. Nothing wrote
one, so ``entitled()`` answered "nothing" for every account, the installer had nothing
to install, and the gate refused the core of a shop that was already selling. The rows
are written when a subscription starts and by the backfill migration for accounts that
subscribed before the promise was written down.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plan_applications import inclusions_for
from app.modules.applications.models import PlanApplicationInclusion
from app.modules.billing.models import Plan


async def seed_plan_inclusions(
    session: AsyncSession, *, tenant_id: uuid.UUID, plan_code: str | None
) -> list[str]:
    """Write the plan's applications for this account; return the keys written.

    Idempotent by (plan, key): asking twice writes nothing the second time, so a
    re-run of a subscription start cannot duplicate a promise. An unknown plan, or one
    the environment never provisioned, writes nothing and says so by returning empty —
    the caller reports it instead of failing a sale on a seeding problem.
    """
    wanted = inclusions_for(plan_code)
    if not wanted:
        return []
    plan_id = (
        await session.execute(select(Plan.id).where(Plan.code == plan_code).limit(1))
    ).scalar_one_or_none()
    if plan_id is None:
        return []
    existing = set(
        (
            await session.execute(
                select(PlanApplicationInclusion.application_key).where(
                    PlanApplicationInclusion.tenant_id == tenant_id,
                    PlanApplicationInclusion.plan_id == plan_id,
                )
            )
        )
        .scalars()
        .all()
    )
    fresh = sorted(wanted - existing)
    for key in fresh:
        session.add(
            PlanApplicationInclusion(tenant_id=tenant_id, plan_id=plan_id, application_key=key)
        )
    if fresh:
        await session.flush()
    return fresh
