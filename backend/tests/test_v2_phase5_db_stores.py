"""FIHRIST v2 Phase 5 (Team B): DB plan/approval/execution store hardening.

Phase 3 shipped DbPlanStore/DbApprovalStore/DbExecutionStore with no direct
tests. This module pins the Phase 5 contract:

* session boundary -- every operation binds the tenant GUC first,
  rebinding a stale GUC (the Phase-3 #311/#340 contract), then filters
  by tenant_id as an independent guard;
* idempotency -- full immutable-content equality, not hash-only; a live
  key bound to different content conflicts, in DB and in-memory alike;
* approval kind by risk -- L4 is EXPLICIT + screen-confirmed, never
  GROUPED; L2 takes no approval;
* UNKNOWN -- resolvable only by a conclusive probe; neither
  mark_confirmed nor mark_failed_before_submit can manufacture an
  outcome for an unproven submitted effect; list_unknown is the bounded
  tenant-scoped listing the probe scheduler consumes.

Unit tests run anywhere; the ``tenant_ctx`` tests are real-Postgres (RLS
GUC + rows) and skip -- visibly, not green -- without a database.
Flags stay OFF; nothing here executes an effect.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.ai.kernel.approval import (
    ApprovalError,
    ApprovalStatus,
    InMemoryApprovalStore,
    PlanApproval,
)
from app.modules.ai.kernel.contract import ProbeSpec, Reversibility, RiskLevel
from app.modules.ai.kernel.db_stores import DbApprovalStore, DbExecutionStore, DbPlanStore
from app.modules.ai.kernel.execution import (
    ExecutionError,
    ExecutionStatus,
    InMemoryExecutionStore,
)
from app.modules.ai.kernel.plan import Change, InMemoryPlanStore, PlanError, PlanStatus, build_plan
from app.modules.ai.kernel.policy import ApprovalKind
from app.modules.ai.kernel.unknown import ProbeOutcome

# No module-level NOW: collection imports this file long before its tests
# run in a shard, and a plan/approval minted from the import instant is
# already expired by the time a late-shard test reaches mark_approved.
TENANT = str(uuid.uuid4())
OTHER = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())


def make_plan(tenant=TENANT, risk=RiskLevel.L3_INTERNAL_WRITE, summary="set receipt_footer", **kw):
    return build_plan(
        tenant_id=tenant,
        workspace_id=kw.pop("workspace_id", WORKSPACE),
        task_id=kw.pop("task_id", "task-1"),
        step_id=kw.pop("step_id", "step-1"),
        capability="settings.set_single",
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={"setting_key": "receipt_footer"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="price",
                before="old",
                after="new",
                amount_minor=1000,
            ),
        ),
        summary=summary,
        read_set={"key": "receipt_footer", "value": "old", "history_id": "h1"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=kw.pop("now", datetime.now(UTC)),
        **kw,
    )


def make_approval(plan, *, kind=ApprovalKind.GROUPED, screen=False, status=ApprovalStatus.APPROVED):
    now = datetime.now(UTC)
    return PlanApproval(
        approval_id=str(uuid.uuid4()),
        plan_id=plan.plan_id,
        changes_hash=plan.changes_hash,
        tenant_id=plan.tenant_id,
        task_id=plan.task_id,
        approver_user_id=str(uuid.uuid4()),
        kind=kind,
        channel="chat",
        screen_confirmed=screen,
        status=status,
        decided_at=now,
        expires_at=min(plan.expires_at, now + timedelta(minutes=30)),
    )


# --- session-boundary tenant binding (unit, fake session) -------------------


class _RecordingSession:
    """Records set_config binds; no row queries reach it in these tests."""

    def __init__(self):
        self.binds = []

    async def execute(self, stmt, params=None):
        self.binds.append((params["tenant_guc"], params["tenant_id"]))
        return object()


async def test_bind_tenant_rebinds_stale_guc_at_store_boundary():
    from app.modules.ai.kernel.db_stores import _bind_tenant

    session = _RecordingSession()
    assert await _bind_tenant(session, uuid.UUID(OTHER), PlanError, write=False)
    # A later operation for another tenant rebinds rather than inheriting
    # the stale GUC (lessons #311/#340; Phase-3 contract tests pin this).
    assert await _bind_tenant(session, uuid.UUID(TENANT), PlanError, write=True)
    assert session.binds == [("app.tenant_id", OTHER), ("app.tenant_id", TENANT)]


# --- in-memory parity: idempotency + UNKNOWN --------------------------------


def test_inmemory_plan_put_full_content_and_live_key():
    store = InMemoryPlanStore()
    plan = make_plan()
    assert store.put(plan) is plan
    assert store.put(plan) is plan  # identical replay
    with pytest.raises(PlanError, match="immutable"):
        store.put(replace(plan, summary="different summary, same hash"))
    # Same intent re-prepared (new id/window) returns the live plan...
    reprepared = make_plan(now=plan.created_at + timedelta(minutes=1))
    assert reprepared.plan_id != plan.plan_id
    assert store.put(reprepared) is plan
    # ...but the same key with different non-hash content conflicts.
    with pytest.raises(PlanError, match="different live plan"):
        store.put(make_plan(summary="other", now=plan.created_at + timedelta(minutes=1)))
    # Terminal plan releases its key.
    store.transition(TENANT, plan.plan_id, PlanStatus.EXPIRED)
    fresh = make_plan(now=plan.created_at + timedelta(minutes=2))
    assert store.put(fresh) is fresh


def test_inmemory_approval_put_immutable_and_revoke_replay():
    store = InMemoryApprovalStore()
    approval = make_approval(make_plan())
    assert store.put(approval) is approval
    assert store.put(approval) is approval
    with pytest.raises(ApprovalError, match="immutable"):
        store.put(replace(approval, channel="voice"))
    revoked = store.revoke(TENANT, approval.approval_id)
    # Replaying the original decision returns the revoked row, never
    # resurrects it.
    assert store.put(approval) is revoked
    assert store.get(TENANT, approval.approval_id).status is ApprovalStatus.REVOKED


def _unknown_record(store, plan):
    record = store.create(plan)
    store.mark_approved(TENANT, record.record_id, str(uuid.uuid4()))
    store.mark_submitted(TENANT, record.record_id)
    return store.mark_timeout_unknown(TENANT, record.record_id)


def test_unknown_resolves_only_via_probe_inmemory():
    store = InMemoryExecutionStore()
    record = _unknown_record(store, make_plan())
    assert record.status is ExecutionStatus.UNKNOWN
    assert record.retry_allowed is False
    with pytest.raises(ExecutionError, match="only via a conclusive probe"):
        store.mark_confirmed(TENANT, record.record_id)
    with pytest.raises(ExecutionError, match="without a probe"):
        store.mark_failed_before_submit(TENANT, record.record_id, "gave up")
    with pytest.raises(ExecutionError, match="negative"):
        store.apply_probe(
            TENANT, record.record_id, ProbeSpec(), ProbeOutcome.FOUND, elapsed_seconds=-1
        )
    probe = ProbeSpec(conclusive_not_found=True)
    still = store.apply_probe(
        TENANT, record.record_id, probe, ProbeOutcome.INCONCLUSIVE, elapsed_seconds=5
    )
    assert still.status is ExecutionStatus.UNKNOWN and still.probe_attempts == 1
    assert [r.record_id for r in store.list_unknown(TENANT)] == [record.record_id]
    assert store.list_unknown(OTHER) == ()
    done = store.apply_probe(
        TENANT, record.record_id, probe, ProbeOutcome.FOUND, elapsed_seconds=10
    )
    assert done.status is ExecutionStatus.CONFIRMED
    assert store.list_unknown(TENANT) == ()


def test_execution_create_shadow_and_content_conflicts_inmemory():
    store = InMemoryExecutionStore()
    plan = make_plan()
    shadow = store.create(plan, shadow=True)
    assert store.create(plan, shadow=True) is shadow
    with pytest.raises(ExecutionError, match="shadow"):
        store.create(plan, shadow=False)
    with pytest.raises(ExecutionError, match="different plan content"):
        store.create(replace(plan, task_id="task-2"), shadow=True)


# --- real DB (RLS GUC + rows); skips visibly without a database -------------


def _db_plan(ctx, **kw):
    kw.setdefault("now", datetime.now(UTC))
    return make_plan(
        tenant=str(ctx.tenant.id),
        workspace_id=str(ctx.tenant.workspace_id),
        **kw,
    )


async def test_db_plan_idempotency_and_cross_tenant(tenant_ctx):
    db = tenant_ctx.session
    plans = DbPlanStore(db)
    plan = _db_plan(tenant_ctx)
    stored = await plans.put(plan)
    assert stored.plan_id == plan.plan_id
    assert (await plans.put(plan)).plan_id == plan.plan_id  # identical replay
    with pytest.raises(PlanError, match="immutable"):
        await plans.put(replace(plan, summary="tampered summary"))
    # Live-key re-prepare of the same intent returns the stored plan;
    # different non-hash content under the key conflicts.
    reprepared = _db_plan(tenant_ctx, now=datetime.now(UTC) + timedelta(minutes=1))
    assert (await plans.put(reprepared)).plan_id == plan.plan_id
    with pytest.raises(PlanError, match="different live plan"):
        await plans.put(
            _db_plan(
                tenant_ctx,
                summary="other",
                now=datetime.now(UTC) + timedelta(minutes=1),
            )
        )
    # Cross-tenant read while bound to this tenant: not found, GUC intact.
    assert await plans.get(OTHER, plan.plan_id) is None
    assert (await plans.get(str(tenant_ctx.tenant.id), plan.plan_id)).plan_id == plan.plan_id
    # Write for a nonexistent foreign tenant/workspace fails closed
    # (FK + RLS): no row lands, and this tenant's plan is untouched.
    # The store deliberately rebinds the GUC to the plan's
    # server-injected tenant (see _bind_tenant), so the refusal is the
    # insert conflict, not a tenant-mismatch error.
    foreign = make_plan(tenant=OTHER)
    with pytest.raises(PlanError, match="plan insert conflicted"):
        await plans.put(foreign)
    assert await plans.get(OTHER, foreign.plan_id) is None
    assert (await plans.get(str(tenant_ctx.tenant.id), plan.plan_id)) is not None


async def test_db_approval_kind_by_risk_and_lifecycle(tenant_ctx):
    db = tenant_ctx.session
    plans, approvals = DbPlanStore(db), DbApprovalStore(db)
    tenant = str(tenant_ctx.tenant.id)

    l4 = _db_plan(tenant_ctx, risk=RiskLevel.L4_EXTERNAL_OR_MONEY, step_id="step-l4")
    await plans.put(l4)
    grouped = replace(
        make_approval(l4, kind=ApprovalKind.GROUPED, screen=True),
        approver_user_id=str(tenant_ctx.user.id),
    )
    with pytest.raises(ApprovalError, match="l4_requires_explicit_approval"):
        await approvals.put(grouped)
    explicit = replace(
        make_approval(l4, kind=ApprovalKind.EXPLICIT, screen=True),
        approver_user_id=str(tenant_ctx.user.id),
    )
    await approvals.put(explicit)
    assert (await approvals.put(explicit)).approval_id == explicit.approval_id
    revoked = await approvals.revoke(tenant, explicit.approval_id)
    assert revoked.status is ApprovalStatus.REVOKED
    # Replay after revoke returns the revoked row, never resurrects.
    assert (await approvals.put(explicit)).status is ApprovalStatus.REVOKED


async def test_db_execution_unknown_probe_lifecycle(tenant_ctx):
    db = tenant_ctx.session
    plans = DbPlanStore(db)
    approvals = DbApprovalStore(db)
    executions = DbExecutionStore(db)
    tenant = str(tenant_ctx.tenant.id)

    plan = _db_plan(tenant_ctx, step_id="step-exec")
    await plans.put(plan)
    approval = replace(make_approval(plan), approver_user_id=str(tenant_ctx.user.id))
    await approvals.put(approval)
    await plans.transition(tenant, plan.plan_id, PlanStatus.APPROVED)

    record = await executions.create(plan)
    assert (await executions.create(plan)).record_id == record.record_id
    with pytest.raises(ExecutionError, match="shadow"):
        await executions.create(plan, shadow=True)
    await executions.mark_approved(tenant, record.record_id, approval.approval_id)
    await executions.mark_submitted(tenant, record.record_id)
    unknown = await executions.mark_timeout_unknown(tenant, record.record_id)
    assert unknown.status is ExecutionStatus.UNKNOWN and unknown.retry_allowed is False

    with pytest.raises(ExecutionError, match="only via a conclusive probe"):
        await executions.mark_confirmed(tenant, record.record_id)
    with pytest.raises(ExecutionError, match="without a probe"):
        await executions.mark_failed_before_submit(tenant, record.record_id, "gave up")

    assert [r.record_id for r in await executions.list_unknown(tenant)] == [record.record_id]
    assert await executions.list_unknown(OTHER) == ()
    by_key = await executions.get_by_idempotency_key(tenant, plan.idempotency_key)
    assert by_key.record_id == record.record_id

    probe = ProbeSpec(conclusive_not_found=True)
    still = await executions.apply_probe(
        tenant, record.record_id, probe, ProbeOutcome.INCONCLUSIVE, elapsed_seconds=5
    )
    assert still.status is ExecutionStatus.UNKNOWN and still.probe_attempts == 1
    done = await executions.apply_probe(
        tenant, record.record_id, probe, ProbeOutcome.FOUND, elapsed_seconds=10
    )
    assert done.status is ExecutionStatus.CONFIRMED
    assert await executions.list_unknown(tenant) == ()
