"""Buy a tenant the application a ``workspace_gate`` asks for, from real rows.

Several routers declare ``workspace_gate("retail.core")`` once for every endpoint they
carry (``app/modules/pos/router.py:33``, the orders router, ...). A tenant with no
subscription is refused there, and the test sees a bare ``403 not_entitled`` that reads
like a bug in whatever endpoint it was exercising. The gate is right; the fixture was
wrong. ``plans`` is a global catalog the tenant role may only read, so the inclusion row
(tenant-scoped) plus an active subscription are what make THIS account entitled, and the
test transaction rolls both back.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.models import PlanApplicationInclusion
from app.modules.billing.models import Plan, Subscription


async def entitle_core_shop(
    db: AsyncSession, tenant_id: uuid.UUID, application_key: str = "retail.core"
) -> None:
    """Give ``tenant_id`` an active ``basic`` plan that includes ``application_key``."""
    plan_id = (await db.execute(sa.select(Plan.id).where(Plan.code == "basic"))).scalar_one()
    already = (
        await db.execute(
            sa.select(sa.func.count())
            .select_from(PlanApplicationInclusion)
            .where(
                PlanApplicationInclusion.tenant_id == tenant_id,
                PlanApplicationInclusion.application_key == application_key,
            )
        )
    ).scalar_one()
    if already:
        return
    db.add(
        PlanApplicationInclusion(
            tenant_id=tenant_id, plan_id=plan_id, application_key=application_key
        )
    )
    db.add(Subscription(tenant_id=tenant_id, plan_id=plan_id, status="active"))
    await db.flush()
