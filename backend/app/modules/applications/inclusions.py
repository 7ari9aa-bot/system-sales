"""Turn a plan's applications into the inclusion rows the gate reads.

A plan is a promise and an inclusion row is that promise written down. Nothing wrote
one, so ``entitled()`` answered "nothing" for every account, the installer had nothing
to install, and the gate refused the core of a shop that was already selling. The rows
are written when a subscription starts and by the backfill migration for accounts that
subscribed before the promise was written down.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plan_applications import PLAN_APPLICATIONS, inclusions_for
from app.modules.applications.models import PlanApplicationInclusion
from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES, Plan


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


def reconcile_statements(*, tenant_id: uuid.UUID | None = None) -> list[tuple[str, dict]]:
    """The two statements that make a live account's rights equal its plan's promise.

    The promise lives in code; the rows live in the database, and the two drift: an
    account can hold rows for applications no manifest declares (the gate can never
    grant them) and can be missing rows its plan promises (the gate refuses what was
    paid for). Both are invisible until someone reads the applications screen, so the
    reconciliation is written once here and run by a migration and by tests instead of
    being a one-off SQL session.

    Deletes before inserts: a row for an undeclared application is not a right, and
    leaving it would make the account look entitled to something that has no screen.
    """
    wanted = [
        (plan_code, key)
        for plan_code, keys in sorted(PLAN_APPLICATIONS.items())
        for key in sorted(keys)
    ]
    all_declared = sorted({key for keys in PLAN_APPLICATIONS.values() for key in keys})
    values = ", ".join(f"(CAST(:p{i} AS text), CAST(:k{i} AS text))" for i in range(len(wanted)))
    params: dict[str, str] = {}
    for index, (plan_code, key) in enumerate(wanted):
        params[f"p{index}"] = plan_code
        params[f"k{index}"] = key
    params["live"] = list(LIVE_SUBSCRIPTION_STATUSES)
    scope = " AND s.tenant_id = :tid" if tenant_id is not None else ""
    if tenant_id is not None:
        params["tid"] = str(tenant_id)
    # The tenants join is the FK in SQL form: a subscription whose tenant is
    # gone (a test purge that disabled FK checks, never a production delete)
    # must not make the INSERT write an inclusion for a tenant that does not
    # exist — that is a crash-looping deploy, the 0316/0515 failure class.
    live = (
        "SELECT DISTINCT s.tenant_id, s.plan_id, p.code AS plan_code "
        "FROM subscriptions s JOIN plans p ON p.id = s.plan_id "
        "JOIN tenants t ON t.id = s.tenant_id "
        f"WHERE s.status = ANY(:live){scope}"
    )
    delete = (
        "DELETE FROM plan_application_inclusions i "
        f"USING ({live}) l "
        f"WHERE i.tenant_id = l.tenant_id AND i.plan_id = l.plan_id "
        "AND NOT EXISTS (SELECT 1 FROM (VALUES " + values + ") AS w(plan_code, application_key) "
        "WHERE w.plan_code = l.plan_code AND w.application_key = i.application_key)"
    )
    insert = (
        "INSERT INTO plan_application_inclusions "
        "(id, tenant_id, plan_id, application_key, created_at, updated_at) "
        "SELECT gen_random_uuid(), l.tenant_id, l.plan_id, w.application_key, now(), now() "
        f"FROM ({live}) l JOIN (VALUES " + values + ") AS w(plan_code, application_key) "
        "ON w.plan_code = l.plan_code "
        "WHERE NOT EXISTS (SELECT 1 FROM plan_application_inclusions i "
        "WHERE i.tenant_id = l.tenant_id AND i.plan_id = l.plan_id "
        "AND i.application_key = w.application_key)"
    )
    declared = ", ".join(f"CAST(:d{index} AS text)" for index in range(len(all_declared)))
    for index, key in enumerate(all_declared):
        params[f"d{index}"] = key
    # An undeclared key is not a right for anyone: no manifest can grant it, and leaving
    # it on an account that is not subscribed today hands it to that account the moment
    # it subscribes, because starting a subscription only adds the keys it is missing.
    purge = f"DELETE FROM plan_application_inclusions WHERE application_key NOT IN ({declared})"
    return [(purge, params), (delete, params), (insert, params)]


async def reconcile_plan_inclusions(
    session: AsyncSession, *, tenant_id: uuid.UUID | None = None
) -> None:
    """Run the reconciliation on this session's transaction (all accounts by default)."""
    for statement, params in reconcile_statements(tenant_id=tenant_id):
        await session.execute(text(statement), params)
