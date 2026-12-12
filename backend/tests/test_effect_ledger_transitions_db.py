"""Effect ledger transitions against real Postgres (fe2026121210).

The regression: fd2026100409 froze ``effect_ledger`` as INSERT+SELECT
for ``sales_app``, but ``EffectService`` lifecycle transitions are
UPDATEs, so every mark_* died with ``permission denied for table
effect_ledger`` (first seen in ``test_db_store_gate_round_trip``).

The fix is not a broad UPDATE grant: transitions go through the
SECURITY DEFINER ``public.effect_ledger_transition``, which enforces
the bound tenant GUC and the legal state edges and writes only the
lifecycle columns. These tests run as ``sales_app`` with RLS enforced
(the ``tenant_ctx`` fixture) and pin all three halves:

1. the lifecycle works end to end through the service;
2. direct UPDATE/DELETE on the table is still refused;
3. another tenant — or no bound tenant — cannot transition the row,
   and illegal edges (AMBIGUOUS -> EXECUTING above all) are refused
   without changing the row.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import bind_tenant
from app.core.errors import ConflictError, NotFoundError
from app.modules.effects.service import EffectService


async def _record(ctx, operation: str = "marketing.publish"):
    return await EffectService.record_intent(
        ctx.session,
        ctx.tenant_id,
        operation=operation,
        arguments={"post_id": "p-1"},
        workflow_id="wf-1",
        task_id=f"t-{uuid.uuid4().hex[:8]}",
    )


@pytest.mark.asyncio
async def test_gate_lifecycle_round_trip(tenant_ctx):
    """PENDING -> EXECUTING -> COMPLETED, the publish-gate happy path."""
    effect = await _record(tenant_ctx)
    assert effect.status == "PENDING"

    effect = await EffectService.mark_executing(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    assert effect.status == "EXECUTING"
    assert effect.attempts == 1
    assert effect.last_attempt_at is not None
    assert effect.resolved_at is None

    effect = await EffectService.mark_completed(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        effect.effect_id,
        result={"status": "published"},
        provider_reference="meta-123",
    )
    assert effect.status == "COMPLETED"
    assert effect.result == {"status": "published"}
    assert effect.provider_reference == "meta-123"
    assert effect.resolved_at is not None
    # Identity/audit columns are not transition-writable.
    assert effect.arguments == {"post_id": "p-1"}
    assert effect.operation == "marketing.publish"


@pytest.mark.asyncio
async def test_cancel_and_retry_edges(tenant_ctx):
    """PENDING -> FAILED (cancel/expire), FAILED -> EXECUTING (proven
    retry, resolved_at cleared, attempts keep counting), and
    COMPLETED -> FAILED (native-scheduled cancel)."""
    effect = await _record(tenant_ctx)
    effect = await EffectService.mark_failed(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        effect.effect_id,
        error_details={"reason": "cancelled before publish"},
    )
    assert effect.status == "FAILED"
    assert effect.resolved_at is not None

    effect = await EffectService.mark_executing(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    assert effect.status == "EXECUTING"
    assert effect.attempts == 1
    assert effect.resolved_at is None

    effect = await EffectService.mark_completed(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    effect = await EffectService.mark_failed(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        effect.effect_id,
        error_details={"reason": "native-scheduled post cancelled"},
    )
    assert effect.status == "FAILED"


@pytest.mark.asyncio
async def test_ambiguous_exits_only_through_reconcile(tenant_ctx):
    effect = await _record(tenant_ctx)
    await EffectService.mark_executing(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    effect = await EffectService.mark_ambiguous(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        effect.effect_id,
        error_details={"reason": "provider outcome unknown"},
    )
    assert effect.status == "AMBIGUOUS"
    assert effect.resolved_at is None

    for verb in ("mark_executing", "mark_completed", "mark_failed"):
        with pytest.raises(ConflictError):
            await getattr(EffectService, verb)(
                tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
            )
    unchanged = await EffectService.get(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    assert unchanged.status == "AMBIGUOUS"
    assert unchanged.attempts == 1

    effect = await EffectService.reconcile_effect(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        effect.effect_id,
        resolution_status="COMPLETED",
        provider_reference="meta-found-1",
        result={"reconciled": True},
    )
    assert effect.status == "COMPLETED"
    assert effect.resolved_at is not None


@pytest.mark.asyncio
async def test_completed_effect_is_never_reexecuted(tenant_ctx):
    effect = await _record(tenant_ctx)
    await EffectService.mark_executing(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    await EffectService.mark_completed(
        tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
    )
    with pytest.raises(ConflictError):
        await EffectService.mark_executing(
            tenant_ctx.session, tenant_ctx.tenant_id, effect.effect_id
        )


@pytest.mark.asyncio
async def test_direct_update_and_delete_are_refused(tenant_ctx):
    """The freeze stays: sales_app holds no UPDATE/DELETE on the table,
    so no code path can rewrite audit columns around the function."""
    effect = await _record(tenant_ctx)
    session = tenant_ctx.session
    for statement in (
        "UPDATE effect_ledger SET status = 'COMPLETED' WHERE effect_id = :id",
        "UPDATE effect_ledger SET arguments = '{}' WHERE effect_id = :id",
        "UPDATE effect_ledger SET attempts = 0 WHERE effect_id = :id",
        "DELETE FROM effect_ledger WHERE effect_id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with session.begin_nested():
                await session.execute(text(statement), {"id": effect.effect_id})


@pytest.mark.asyncio
async def test_other_tenant_cannot_transition(tenant_ctx):
    effect = await _record(tenant_ctx)
    session = tenant_ctx.session
    other_tenant = uuid.uuid4()

    # Bound to another tenant: RLS hides the row from the service...
    await bind_tenant(session, other_tenant)
    with pytest.raises(NotFoundError):
        await EffectService.mark_executing(session, tenant_ctx.tenant_id, effect.effect_id)

    # ...and naming the owning tenant at the function directly is
    # refused by the function's own GUC check, not just by RLS.
    outcome = (
        await session.execute(
            text(
                "SELECT public.effect_ledger_transition("
                ":id, :tenant, 'EXECUTING', false, NULL, NULL, NULL)"
            ),
            {"id": effect.effect_id, "tenant": tenant_ctx.tenant_id},
        )
    ).scalar_one()
    assert outcome == "tenant_mismatch"

    # Unbound session: transitions nothing.
    await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
    outcome = (
        await session.execute(
            text(
                "SELECT public.effect_ledger_transition("
                ":id, :tenant, 'EXECUTING', false, NULL, NULL, NULL)"
            ),
            {"id": effect.effect_id, "tenant": tenant_ctx.tenant_id},
        )
    ).scalar_one()
    assert outcome == "tenant_mismatch"

    await bind_tenant(session, tenant_ctx.tenant_id)
    unchanged = await EffectService.get(session, tenant_ctx.tenant_id, effect.effect_id)
    assert unchanged.status == "PENDING"
    assert unchanged.attempts == 0
