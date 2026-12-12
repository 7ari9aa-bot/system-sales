"""FIHRIST v2 Phase 2 (Team B): Plan store + approval + execution/UNKNOWN +
shadow prepare. Deterministic domain tests, no DB, no LLM.

DB-backed RLS/offboarding coverage for ai_plans/ai_plan_approvals/
ai_execution_records runs in CI against real Postgres (test_offboarding_
manifest census); it is NOT executed here and is not claimed as passing.
The static migration test below only proves the migration file carries RLS +
manifest names, everywhere, without a database.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.modules.ai.kernel.approval import ApprovalError, ApprovalManager, InMemoryApprovalStore
from app.modules.ai.kernel.contract import ProbeKind, ProbeSpec, Reversibility, RiskLevel
from app.modules.ai.kernel.execution import (
    ExecutionError,
    ExecutionStatus,
    InMemoryExecutionStore,
)
from app.modules.ai.kernel.plan import (
    Change,
    InMemoryPlanStore,
    PlanError,
    PlanStatus,
    build_plan,
    snapshot_hash,
)
from app.modules.ai.kernel.policy import CallerContext, Outcome
from app.modules.ai.kernel.seed import build_default_registry
from app.modules.ai.kernel.shadow import ShadowConfig, ShadowDisabled, ShadowPreparer
from app.modules.ai.kernel.unknown import ProbeOutcome

NOW = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)
TENANT = "tenant-a"
OTHER_TENANT = "tenant-b"


def make_plan(risk=RiskLevel.L3_INTERNAL_WRITE, tenant=TENANT, amount=1000, now=NOW):
    return build_plan(
        tenant_id=tenant,
        workspace_id="ws-1",
        task_id="task-1",
        step_id="step-1",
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
    )


def ctx(tenant=TENANT, channel="chat", permissions=frozenset({"settings:write"})):
    return CallerContext(
        user_id="user-1",
        tenant_id=tenant,
        workspace_id="ws-1",
        skill="system_admin",
        permissions=permissions,
        channel=channel,
    )


# --- Plan immutability / hash -------------------------------------------------


def test_plan_hash_binds_exact_operands():
    plan = make_plan()
    assert make_plan().changes_hash == plan.changes_hash  # deterministic
    assert make_plan(amount=1001).changes_hash != plan.changes_hash  # money change
    assert make_plan(tenant=OTHER_TENANT).changes_hash != plan.changes_hash


def test_plan_content_is_frozen_and_tamper_evident():
    plan = make_plan()
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.summary = "edited"  # type: ignore[misc]
    with pytest.raises(PlanError, match="changes_hash"):
        dataclasses.replace(plan, summary="x", changes_hash="0" * 64)


def test_plan_store_immutable_and_tenant_isolated():
    store = InMemoryPlanStore()
    plan = store.put(make_plan())
    assert store.put(plan) is plan  # idempotent re-put of same content
    tampered = dataclasses.replace(make_plan(amount=5), plan_id=plan.plan_id)
    with pytest.raises(PlanError, match="immutable"):
        store.put(tampered)
    assert store.get(OTHER_TENANT, plan.plan_id) is None
    assert store.list_for_task(OTHER_TENANT, "task-1") == ()
    with pytest.raises(PlanError):
        store.transition(OTHER_TENANT, plan.plan_id, PlanStatus.APPROVED)


def test_plan_status_edges_and_ttl_by_risk():
    store = InMemoryPlanStore()
    l3 = store.put(make_plan())
    assert l3.expires_at - l3.created_at == timedelta(minutes=60)
    l4 = make_plan(risk=RiskLevel.L4_EXTERNAL_OR_MONEY)
    assert l4.expires_at - l4.created_at == timedelta(minutes=15)
    store.transition(TENANT, l3.plan_id, PlanStatus.APPROVED)
    with pytest.raises(PlanError):
        store.transition(TENANT, l3.plan_id, PlanStatus.REJECTED)
    with pytest.raises(PlanError):
        make_plan(risk=RiskLevel.L5_FORBIDDEN)
    with pytest.raises(PlanError):
        make_plan(risk=RiskLevel.L1_READ)


# --- Approval binding / expiry / re-approval ----------------------------------


def approved_setup(risk=RiskLevel.L3_INTERNAL_WRITE, **approve_kwargs):
    plans = InMemoryPlanStore()
    plan = plans.put(make_plan(risk=risk))
    manager = ApprovalManager(plans, InMemoryApprovalStore())
    kwargs = dict(
        tenant_id=TENANT,
        plan_id=plan.plan_id,
        approver_user_id="user-1",
        channel="chat",
        screen_confirmed=True,
        now=NOW,
    )
    kwargs.update(approve_kwargs)
    approval = manager.approve(**kwargs)
    return plans, manager, plans.get(TENANT, plan.plan_id), approval


def test_approval_bound_to_user_task_plan_hash():
    _, manager, plan, approval = approved_setup()
    base = dict(
        tenant_id=TENANT,
        approval_id=approval.approval_id,
        plan=plan,
        user_id="user-1",
        task_id="task-1",
        now=NOW,
    )
    assert manager.validate(**base) == ()
    assert "approval_user_mismatch" in manager.validate(**{**base, "user_id": "user-2"})
    assert "approval_task_mismatch" in manager.validate(**{**base, "task_id": "task-2"})
    assert manager.validate(**{**base, "tenant_id": OTHER_TENANT}) != ()
    other_plan = make_plan(amount=7)
    reasons = manager.validate(**{**base, "plan": other_plan})
    assert any("reapproval" in r for r in reasons)


def test_approval_expiry_and_plan_expiry():
    _, manager, plan, approval = approved_setup()
    later = NOW + timedelta(minutes=61)
    reasons = manager.validate(
        tenant_id=TENANT,
        approval_id=approval.approval_id,
        plan=plan,
        user_id="user-1",
        task_id="task-1",
        now=later,
    )
    assert "approval_expired" in reasons
    plans = InMemoryPlanStore()
    stale = plans.put(make_plan())
    manager2 = ApprovalManager(plans, InMemoryApprovalStore())
    with pytest.raises(ApprovalError, match="expired"):
        manager2.approve(
            tenant_id=TENANT,
            plan_id=stale.plan_id,
            approver_user_id="user-1",
            channel="chat",
            screen_confirmed=True,
            now=later,
        )
    assert plans.get(TENANT, stale.plan_id).status is PlanStatus.EXPIRED


def test_l4_never_voice_only_screen_confirm_required():
    plans = InMemoryPlanStore()
    plan = plans.put(make_plan(risk=RiskLevel.L4_EXTERNAL_OR_MONEY))
    manager = ApprovalManager(plans, InMemoryApprovalStore())
    with pytest.raises(ApprovalError, match="screen"):
        manager.approve(
            tenant_id=TENANT,
            plan_id=plan.plan_id,
            approver_user_id="user-1",
            channel="voice",
            screen_confirmed=False,
            now=NOW,
        )
    approval = manager.approve(
        tenant_id=TENANT,
        plan_id=plan.plan_id,
        approver_user_id="user-1",
        channel="voice",
        screen_confirmed=True,
        now=NOW,
    )
    assert approval.expires_at - NOW <= timedelta(minutes=15)


def test_strict_reapproval_on_money_stock_recordset_snapshot_drift():
    _, manager, plan, approval = approved_setup()
    base = dict(
        tenant_id=TENANT,
        approval_id=approval.approval_id,
        plan=plan,
        user_id="user-1",
        task_id="task-1",
        now=NOW,
    )
    money = (dataclasses.replace(plan.changes[0], amount_minor=1001),)
    assert any("money" in r for r in manager.validate(**base, current_changes=money))
    record_set = plan.changes + (Change(entity="workspace_setting", entity_id="x", field="value"),)
    assert any("record_set" in r for r in manager.validate(**base, current_changes=record_set))
    drifted = snapshot_hash({"key": "receipt_footer", "value": "changed", "history_id": "h2"})
    assert any("snapshot" in r for r in manager.validate(**base, current_snapshot_hash=drifted))
    assert manager.validate(**base, current_changes=plan.changes) == ()


def test_reject_is_terminal():
    plans = InMemoryPlanStore()
    plan = plans.put(make_plan())
    manager = ApprovalManager(plans, InMemoryApprovalStore())
    manager.reject(
        tenant_id=TENANT,
        plan_id=plan.plan_id,
        approver_user_id="user-1",
        channel="chat",
        now=NOW,
    )
    with pytest.raises(ApprovalError):
        manager.approve(
            tenant_id=TENANT,
            plan_id=plan.plan_id,
            approver_user_id="user-1",
            channel="chat",
            screen_confirmed=True,
            now=NOW,
        )


# --- Execution record / UNKNOWN ------------------------------------------------

PROBE = ProbeSpec(
    kind=ProbeKind.BY_IDEMPOTENCY_KEY,
    description="look up by kernel idempotency key",
    conclusive_not_found=True,
)


def submitted_record():
    store = InMemoryExecutionStore()
    plan = make_plan()
    record = store.create(plan)
    store.mark_approved(TENANT, record.record_id, "approval-1", now=NOW)
    return store, store.mark_submitted(TENANT, record.record_id, now=NOW)


def test_execution_happy_path_and_idempotent_create():
    store = InMemoryExecutionStore()
    plan = make_plan()
    record = store.create(plan)
    assert store.create(plan).record_id == record.record_id  # no duplicate effect
    assert record.status is ExecutionStatus.PREPARED
    store.mark_approved(TENANT, record.record_id, "approval-1", now=NOW)
    store.mark_submitted(TENANT, record.record_id, now=NOW)
    confirmed = store.mark_confirmed(TENANT, record.record_id, now=NOW)
    assert confirmed.status is ExecutionStatus.CONFIRMED
    assert not confirmed.retry_allowed
    with pytest.raises(ExecutionError):
        store.mark_submitted(TENANT, record.record_id, now=NOW)


def test_unknown_timeout_no_retry_before_verify():
    store, record = submitted_record()
    with pytest.raises(ExecutionError, match="probe"):
        store.mark_failed_before_submit(TENANT, record.record_id, "timeout", now=NOW)
    unknown = store.mark_timeout_unknown(TENANT, record.record_id, now=NOW)
    assert unknown.status is ExecutionStatus.UNKNOWN
    assert not unknown.retry_allowed
    # Inconclusive probe: stays UNKNOWN, retry still forbidden.
    still = store.apply_probe(
        TENANT,
        record.record_id,
        PROBE,
        ProbeOutcome.INCONCLUSIVE,
        elapsed_seconds=10,
        now=NOW,
    )
    assert still.status is ExecutionStatus.UNKNOWN and not still.retry_allowed
    # Conclusive not-found: proven not applied, fresh attempt allowed.
    failed = store.apply_probe(
        TENANT,
        record.record_id,
        PROBE,
        ProbeOutcome.NOT_FOUND,
        elapsed_seconds=20,
        now=NOW,
    )
    assert failed.status is ExecutionStatus.FAILED
    assert failed.verified_not_applied and failed.retry_allowed


def test_unknown_probe_found_confirms_and_inconclusive_notfound_never_fails():
    store, record = submitted_record()
    store.mark_timeout_unknown(TENANT, record.record_id, now=NOW)
    weak_probe = dataclasses.replace(PROBE, conclusive_not_found=False)
    still = store.apply_probe(
        TENANT,
        record.record_id,
        weak_probe,
        ProbeOutcome.NOT_FOUND,
        elapsed_seconds=10,
        now=NOW,
    )
    assert still.status is ExecutionStatus.UNKNOWN  # never manufacture failure
    confirmed = store.apply_probe(
        TENANT, record.record_id, PROBE, ProbeOutcome.FOUND, elapsed_seconds=20, now=NOW
    )
    assert confirmed.status is ExecutionStatus.CONFIRMED


def test_execution_tenant_isolation():
    store, record = submitted_record()
    assert store.get(OTHER_TENANT, record.record_id) is None
    with pytest.raises(ExecutionError):
        store.mark_confirmed(OTHER_TENANT, record.record_id, now=NOW)


# --- Shadow prepare: real plan, executes nothing -------------------------------


def test_shadow_prepares_real_plan_and_executes_nothing():
    preparer = ShadowPreparer(
        registry=build_default_registry(),
        config=ShadowConfig(shadow_capabilities=frozenset({"settings.set_single"})),
    )
    result = preparer.prepare_settings_set_single(
        ctx(),
        key="receipt_footer",
        value={"text": "شكرا"},
        expected_history_id="h1",
        current_value={"text": "old"},
        task_id="task-1",
        step_id="step-1",
        now=NOW,
    )
    assert result.executed is False
    assert result.decision.outcome is Outcome.PREPARE_ONLY
    assert result.plan.status is PlanStatus.PREPARED
    assert result.record.shadow and result.record.status is ExecutionStatus.PREPARED
    assert preparer.plans.get(TENANT, result.plan.plan_id) is not None
    assert preparer.plans.get(OTHER_TENANT, result.plan.plan_id) is None
    with pytest.raises(Exception, match="shadow"):
        preparer.executions.mark_submitted(TENANT, result.record.record_id, now=NOW)
    with pytest.raises(ShadowDisabled):
        preparer.execute(result.plan)


def test_shadow_flags_per_capability_tenant_and_kill_switch():
    registry = build_default_registry()
    killed = ShadowPreparer(registry=registry, config=ShadowConfig(kill_switch=True))
    with pytest.raises(ShadowDisabled):
        killed.prepare_settings_set_single(
            ctx(),
            key="k",
            value={},
            expected_history_id="h",
            current_value=None,
            task_id="t",
            step_id="s",
            now=NOW,
        )
    tenant_scoped = ShadowPreparer(
        registry=registry,
        config=ShadowConfig(
            shadow_capabilities=frozenset({"settings.set_single"}),
            tenant_allowlist=frozenset({OTHER_TENANT}),
        ),
    )
    with pytest.raises(ShadowDisabled):
        tenant_scoped.prepare_settings_set_single(
            ctx(),
            key="k",
            value={},
            expected_history_id="h",
            current_value=None,
            task_id="t",
            step_id="s",
            now=NOW,
        )
    # Permission still enforced in shadow: prepare is not a bypass.
    preparer = ShadowPreparer(
        registry=registry,
        config=ShadowConfig(shadow_capabilities=frozenset({"settings.set_single"})),
    )
    with pytest.raises(ShadowDisabled):
        preparer.prepare_settings_set_single(
            ctx(permissions=frozenset()),
            key="k",
            value={},
            expected_history_id="h",
            current_value=None,
            task_id="t",
            step_id="s",
            now=NOW,
        )


# --- Migration carries RLS + manifest (static, no DB) ---------------------------


def test_migration_rls_and_offboarding_manifest_entries():
    backend = Path(__file__).resolve().parents[1]
    migration = (
        backend / "migrations/versions/fe2026121102_ai_plans_approvals_execution_records.py"
    ).read_text()
    assert 'down_revision: str | None = "fe2026121101"' in migration
    for table in ("ai_plans", "ai_plan_approvals", "ai_execution_records"):
        assert f'"{table}"' in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "tenant_isolation" in migration
    manifest = (backend / "app/modules/identity/services/offboarding.py").read_text()
    for table in ("ai_plans", "ai_plan_approvals", "ai_execution_records"):
        assert f'("public.{table}", "delete")' in manifest
