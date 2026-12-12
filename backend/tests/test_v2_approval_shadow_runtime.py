"""FIHRIST v2 Phase 4 (Team A): async approval/shadow runtime.

Deterministic domain tests, no DB, no LLM. Flag default OFF = zero
behaviour change; shadow runs the lifecycle and executes nothing.
DB-backed request/comparison stores are an integration hook, not claimed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.ai.kernel.approval import ApprovalStatus
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRequestStatus,
    ApprovalRuntimeError,
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
    approval_runtime_mode,
)
from app.modules.ai.kernel.contract import ProbeKind, ProbeSpec, Reversibility, RiskLevel
from app.modules.ai.kernel.execution import ExecutionError, ExecutionStatus
from app.modules.ai.kernel.plan import Change, PlanStatus, build_plan
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.unknown import ProbeOutcome, ResolutionState

NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
TENANT = "tenant-a"
OTHER = "tenant-b"


def make_plan(risk=RiskLevel.L3_INTERNAL_WRITE, tenant=TENANT, amount=1000, now=NOW, **kw):
    return build_plan(
        tenant_id=tenant,
        workspace_id="ws-1",
        task_id="task-1",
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
                amount_minor=amount,
            ),
        ),
        summary="set receipt_footer",
        read_set={"key": "receipt_footer", "value": "old", "history_id": "h1"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
        **kw,
    )


def ctx(tenant=TENANT, channel="chat", permissions=frozenset({"settings:write"}), **kw):
    return CallerContext(
        user_id=kw.pop("user_id", "user-1"),
        tenant_id=tenant,
        workspace_id=kw.pop("workspace_id", "ws-1"),
        skill="system_admin",
        permissions=permissions,
        channel=channel,
    )


def runtime(mode=ApprovalRuntimeMode.SHADOW, **kw):
    kw.setdefault("permission_lookup", lambda cap: "settings:write")
    return ApprovalShadowRuntime(mode=mode, **kw)


async def parked(rt, plan=None, context=None, now=NOW):
    plan = plan or make_plan(now=now)
    await rt.plans.put(plan)
    request = await rt.request_approval(context or ctx(), plan, now=now)
    assert request is not None
    return plan, request


# --- flag --------------------------------------------------------------------


def test_flag_default_off_and_on_raises():
    assert approval_runtime_mode("off") is ApprovalRuntimeMode.OFF
    assert approval_runtime_mode("shadow") is ApprovalRuntimeMode.SHADOW
    with pytest.raises(ValueError, match="off|shadow"):
        approval_runtime_mode("on")
    from app.core.config import Settings

    assert Settings.model_fields["ai_v2_approval_runtime"].default == "off"


async def test_flag_off_is_zero_behaviour_change():
    audits = []
    rt = runtime(
        mode=ApprovalRuntimeMode.OFF,
        permission_lookup=lambda cap: (_ for _ in ()).throw(AssertionError("touched")),
        audit_hook=audits.append,
    )
    plan = make_plan()
    assert await rt.request_approval(ctx(), plan, now=NOW) is None
    assert await rt.decide(ctx(), "x", approve=True, expected_changes_hash="h") is None
    assert await rt.record_shadow(ctx(), plan) is None
    assert await rt.compare_shadow(ctx(), plan.plan_id, actual_changes=plan.changes) is None
    assert await rt.check_still_approved(ctx(), "x") is None
    assert await rt.expire_due(TENANT, now=NOW) == ()
    assert audits == []
    assert await rt.plans.get(TENANT, plan.plan_id) is None  # stores untouched


async def test_kill_switch_stops_even_shadow():
    rt = runtime(kill_switch=True)
    plan, _ = await parked(runtime())  # plan exists elsewhere; rt must not act
    assert await rt.request_approval(ctx(), plan, now=NOW) is None
    assert await rt.expire_due(TENANT, now=NOW) == ()


# --- lifecycle -----------------------------------------------------------------


async def test_park_decide_approve_bound_to_hash_and_idempotent():
    rt = runtime()
    plan, request = await parked(rt)
    assert request.status is ApprovalRequestStatus.PENDING
    assert request.changes_hash == plan.changes_hash
    assert request.expires_at == plan.expires_at
    # parking again: same request, no duplicate card
    again = await rt.request_approval(ctx(), plan, now=NOW)
    assert again.request_id == request.request_id
    # wrong hash (card shown != stored plan) refuses, changes nothing
    with pytest.raises(ApprovalRuntimeError, match="hash_mismatch"):
        await rt.decide(ctx(), request.request_id, approve=True, expected_changes_hash="0" * 64)
    approval = await rt.decide(
        ctx(channel="voice"),  # L3: voice and chat are the same path
        request.request_id,
        approve=True,
        expected_changes_hash=plan.changes_hash,
        now=NOW,
    )
    assert approval.status is ApprovalStatus.APPROVED
    assert approval.changes_hash == plan.changes_hash
    assert approval.expires_at == NOW + timedelta(minutes=60)
    assert (await rt.plans.get(TENANT, plan.plan_id)).status is PlanStatus.APPROVED
    # replay same decision: same approval, not decided twice
    replay = await rt.decide(
        ctx(), request.request_id, approve=True, expected_changes_hash=plan.changes_hash, now=NOW
    )
    assert replay.approval_id == approval.approval_id
    # conflicting decision after terminal raises
    with pytest.raises(ApprovalRuntimeError, match="conflicting"):
        await rt.decide(
            ctx(), request.request_id, approve=False, expected_changes_hash=plan.changes_hash
        )
    # shadow record approved but can never be submitted: executes nothing
    record = await rt.executions.create(plan, shadow=True)
    assert record.shadow and record.status is ExecutionStatus.APPROVED
    with pytest.raises(ExecutionError, match="shadow"):
        rt.executions.inner.mark_submitted(TENANT, record.record_id)


async def test_reject_is_terminal():
    rt = runtime()
    plan, request = await parked(rt)
    approval = await rt.decide(
        ctx(), request.request_id, approve=False, expected_changes_hash=plan.changes_hash, now=NOW
    )
    assert approval.status is ApprovalStatus.REJECTED
    assert (await rt.plans.get(TENANT, plan.plan_id)).status is PlanStatus.REJECTED
    with pytest.raises(ApprovalRuntimeError, match="conflicting"):
        await rt.decide(
            ctx(), request.request_id, approve=True, expected_changes_hash=plan.changes_hash
        )


async def test_l4_never_voice_only_and_ttl_15m():
    rt = runtime()
    plan, request = await parked(rt, make_plan(risk=RiskLevel.L4_EXTERNAL_OR_MONEY))
    with pytest.raises(ApprovalRuntimeError, match="screen_confirm"):
        await rt.decide(
            ctx(channel="voice"),
            request.request_id,
            approve=True,
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=False,
            now=NOW,
        )
    # Phase 7 C: the bool alone is not enough -- a voice-channel
    # caller asserting screen_confirmed=True still refuses. The
    # decide surface (screen) is the only L4 approve path.
    with pytest.raises(ApprovalRuntimeError, match="screen_confirm"):
        await rt.decide(
            ctx(channel="voice"),
            request.request_id,
            approve=True,
            expected_changes_hash=plan.changes_hash,
            screen_confirmed=True,
            now=NOW,
        )
    approval = await rt.decide(
        ctx(channel="screen"),
        request.request_id,
        approve=True,
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,  # voice prepared, screen confirmed
        now=NOW,
    )
    assert approval.expires_at == NOW + timedelta(minutes=15)


async def test_tenant_permission_workspace_fail_closed():
    rt = runtime()
    plan = make_plan()
    await rt.plans.put(plan)
    with pytest.raises(ApprovalRuntimeError, match="not found for tenant"):
        await rt.request_approval(ctx(tenant=OTHER), plan, now=NOW)
    with pytest.raises(ApprovalRuntimeError, match="permission_required"):
        await rt.request_approval(ctx(permissions=frozenset()), plan, now=NOW)
    with pytest.raises(ApprovalRuntimeError, match="workspace mismatch"):
        await rt.request_approval(ctx(workspace_id="ws-2"), plan, now=NOW)
    with pytest.raises(ApprovalRuntimeError, match="known user"):
        await rt.request_approval(ctx(user_id=None), plan, now=NOW)
    unwired = ApprovalShadowRuntime(mode=ApprovalRuntimeMode.SHADOW)  # no lookup
    await unwired.plans.put(plan)
    with pytest.raises(ApprovalRuntimeError, match="fail closed"):
        await unwired.request_approval(ctx(), plan, now=NOW)
    # cross-tenant decide reads as not-found, never an oracle
    _, request = await parked(rt, plan)
    with pytest.raises(ApprovalRuntimeError, match="not found for tenant"):
        await rt.decide(
            ctx(tenant=OTHER),
            request.request_id,
            approve=True,
            expected_changes_hash=plan.changes_hash,
        )


# --- expiry / re-approval --------------------------------------------------------


async def test_expiry_sweep_pending_and_approved_unused():
    rt = runtime()
    plan, request = await parked(rt)
    later = NOW + timedelta(minutes=61)
    expired = await rt.expire_due(TENANT, now=later)
    assert [r.request_id for r in expired] == [request.request_id]
    assert (await rt.plans.get(TENANT, plan.plan_id)).status is PlanStatus.EXPIRED
    with pytest.raises(ApprovalRuntimeError, match="conflicting|expired"):
        await rt.decide(
            ctx(),
            request.request_id,
            approve=True,
            expected_changes_hash=plan.changes_hash,
            now=later,
        )
    # approved but unused past the approval window also expires
    plan2, request2 = await parked(rt, make_plan(step_id="step-2"))
    await rt.decide(
        ctx(), request2.request_id, approve=True, expected_changes_hash=plan2.changes_hash, now=NOW
    )
    assert await rt.check_still_approved(ctx(), request2.request_id, now=NOW) == ()
    reasons = await rt.check_still_approved(ctx(), request2.request_id, now=later)
    assert reasons == ("approval_expired",)
    assert (await rt.plans.get(TENANT, plan2.plan_id)).status is PlanStatus.EXPIRED


async def test_material_drift_voids_approval_and_supersede_reapproves():
    rt = runtime()
    plan, request = await parked(rt)
    approval = await rt.decide(
        ctx(), request.request_id, approve=True, expected_changes_hash=plan.changes_hash, now=NOW
    )
    drifted = (
        Change(
            entity="workspace_setting",
            entity_id="receipt_footer",
            field="price",
            before="old",
            after="new",
            amount_minor=1001,  # money changed by 1: strict re-approval
        ),
    )
    reasons = await rt.check_still_approved(
        ctx(), request.request_id, current_changes=drifted, now=NOW
    )
    assert reasons == ("money_or_price_changed_reapproval_required",)
    assert (await rt.approvals.get(TENANT, approval.approval_id)).status is ApprovalStatus.REVOKED
    assert (await rt.plans.get(TENANT, plan.plan_id)).status is PlanStatus.SUPERSEDED
    # re-prepare + supersede: new hash, fresh decision required
    new_plan = make_plan(amount=1001, step_id="step-1b", supersedes_plan_id=plan.plan_id)
    await rt.plans.put(new_plan)
    new_request = await rt.supersede_with(ctx(), request.request_id, new_plan, now=NOW)
    assert new_request.status is ApprovalRequestStatus.PENDING
    assert new_request.changes_hash == new_plan.changes_hash != plan.changes_hash
    old = await rt.requests.get(TENANT, request.request_id)
    assert old.status is ApprovalRequestStatus.SUPERSEDED
    assert old.superseded_by_plan_id == new_plan.plan_id


async def test_snapshot_drift_requires_reapproval():
    rt = runtime()
    plan, request = await parked(rt)
    await rt.decide(
        ctx(), request.request_id, approve=True, expected_changes_hash=plan.changes_hash, now=NOW
    )
    reasons = await rt.check_still_approved(
        ctx(), request.request_id, current_snapshot_hash="f" * 64, now=NOW
    )
    assert reasons == ("snapshot_changed_reapproval_required",)


# --- shadow recording / comparison ----------------------------------------------


async def test_shadow_record_and_compare_no_writes():
    rt = runtime()
    plan = make_plan()
    await rt.plans.put(plan)
    record = await rt.record_shadow(ctx(), plan)
    assert record.shadow and record.status is ExecutionStatus.PREPARED
    assert (await rt.record_shadow(ctx(), plan)).record_id == record.record_id  # idempotent
    matched = await rt.compare_shadow(ctx(), plan.plan_id, actual_changes=plan.changes, now=NOW)
    assert matched.matched and matched.reasons == () and matched.executed is False
    assert (
        await rt.compare_shadow(ctx(), plan.plan_id, actual_changes=plan.changes, now=NOW)
    ).comparison_id == matched.comparison_id  # idempotent per actual set
    diverged = await rt.compare_shadow(
        ctx(),
        plan.plan_id,
        actual_changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="price",
                before="old",
                after="other",
                amount_minor=2000,
            ),
        ),
        now=NOW,
    )
    assert not diverged.matched
    assert "money_or_price_changed" in diverged.reasons
    # plan untouched, nothing executed, no approval created by comparison
    assert (await rt.plans.get(TENANT, plan.plan_id)).status is PlanStatus.PREPARED
    assert await rt.approvals.for_plan(TENANT, plan.plan_id) == ()


async def test_audit_failure_fails_closed():
    def boom(record):
        raise RuntimeError("audit down")

    rt = runtime(audit_hook=boom)
    plan = make_plan()
    await rt.plans.put(plan)
    with pytest.raises(RuntimeError, match="audit down"):
        await rt.request_approval(ctx(), plan, now=NOW)


# --- UNKNOWN hooks -----------------------------------------------------------------


async def _submitted_record(rt, plan):
    record = await rt.executions.create(plan, shadow=False)
    rt.executions.inner.mark_approved(TENANT, record.record_id, "approval-1", now=NOW)
    return rt.executions.inner.mark_submitted(TENANT, record.record_id, now=NOW)


async def test_unknown_timeout_probe_and_no_retry_before_verify():
    probe = ProbeSpec(
        kind=ProbeKind.BY_IDEMPOTENCY_KEY,
        conclusive_not_found=True,
        max_attempts=2,
        deadline_seconds=600,
    )
    rt = runtime(probe_lookup=lambda cap: probe)
    plan = make_plan()
    await rt.plans.put(plan)
    record = await _submitted_record(rt, plan)
    unknown = await rt.on_execution_timeout(ctx(), record.record_id, now=NOW)
    assert unknown.status is ExecutionStatus.UNKNOWN and not unknown.retry_allowed
    # inconclusive: stays UNKNOWN, merchant hears only "verifying"
    updated, state, key = await rt.apply_probe_result(
        ctx(), record.record_id, ProbeOutcome.INCONCLUSIVE, elapsed_seconds=10, now=NOW
    )
    assert updated.status is ExecutionStatus.UNKNOWN
    assert state is ResolutionState.UNKNOWN and key == "verifying"
    # conclusive not-found: proven not applied, fresh attempt may prepare
    updated, state, key = await rt.apply_probe_result(
        ctx(), record.record_id, ProbeOutcome.NOT_FOUND, elapsed_seconds=20, now=NOW
    )
    assert updated.status is ExecutionStatus.FAILED and updated.retry_allowed
    assert state is ResolutionState.RESOLVED_NOT_APPLIED


async def test_unknown_without_probe_fails_closed_and_shadow_refused():
    rt = runtime()  # no probe lookup wired
    plan = make_plan()
    await rt.plans.put(plan)
    record = await _submitted_record(rt, plan)
    await rt.on_execution_timeout(ctx(), record.record_id, now=NOW)
    with pytest.raises(ApprovalRuntimeError, match="no_probe_defined"):
        await rt.apply_probe_result(
            ctx(), record.record_id, ProbeOutcome.FOUND, elapsed_seconds=1, now=NOW
        )
    # shadow plan was never stored -> record_shadow refuses (fail closed)
    with pytest.raises(ApprovalRuntimeError, match="not found for tenant"):
        await rt.record_shadow(ctx(), make_plan(step_id="step-9"))


async def test_shadow_record_cannot_enter_unknown():
    rt = runtime(probe_lookup=lambda cap: ProbeSpec(conclusive_not_found=True))
    plan, _ = await parked(rt)
    record = await rt.executions.create(plan, shadow=True)
    with pytest.raises(ApprovalRuntimeError, match="shadow"):
        await rt.on_execution_timeout(ctx(), record.record_id, now=NOW)
