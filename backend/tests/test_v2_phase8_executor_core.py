"""FIHRIST v2 Phase 8 (Team A): L3 settings executor core.

Flag OFF by default. Approve queues a task job ONLY when the executor
flag is explicitly ``on`` AND the full designed gate passes (L3
``settings.set_single``, live hash-bound approval, registered
executor); shadow audits would-execute and queues nothing; ``on``
with no registered executor queues nothing. The worker re-checks the
gate before submit, drives PREPARED -> APPROVED -> SUBMITTED ->
CONFIRMED | FAILED | UNKNOWN, probes UNKNOWN before any retry, and
replays idempotently. Non-settings / L4 / L5 refuse structurally.

Deterministic, no DB: in-memory kernel stores (same semantics as the
DB stores) + a fake Team B executor. DB paths (DbExecutionStore live
key, audit CHECK migration) are NOT proven here; CI/DB verdict owed.
"""

from __future__ import annotations

import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.v2_flags import flag_for
from app.modules.ai.kernel import decide_surface, executor_core
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.contract import Reversibility, RiskLevel
from app.modules.ai.kernel.decide_surface import Decider
from app.modules.ai.kernel.execution import ExecutionStatus
from app.modules.ai.kernel.executor_core import (
    CapabilityExecutionResult,
    CapabilityExecutorNotApplied,
    CapabilityExecutorRegistry,
    CapabilityExecutorTimeout,
    ConcurrencyCheck,
    ExecutorMode,
    ExecutorRefused,
    execute_approved_plan,
    executor_mode,
    live_idempotency_key,
    make_step_executor,
    make_task_verifier,
    maybe_enqueue_execution,
)
from app.modules.ai.kernel.plan import Change, build_plan
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.unknown import ProbeOutcome
from app.modules.ai.tasks.service import AssistantTaskService, StepOutcomeUnknown

# advance_task checks approval expiry against the real clock, so the
# fixture clock must be real too (a fixed date rots into 'expired').
NOW = datetime.now(UTC)
TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
TASK = str(uuid.uuid4())
USER = str(uuid.uuid4())
BACKEND = pathlib.Path(__file__).resolve().parent.parent


def make_plan(*, risk=RiskLevel.L3_INTERNAL_WRITE, capability="settings.set_single", now=NOW):
    return build_plan(
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        task_id=TASK,
        step_id="step-1",
        capability=capability,
        capability_version="1",
        workflow="assistant_write",
        workflow_version="1",
        scope={"setting_key": "receipt_footer"},
        changes=(
            Change(
                entity="workspace_setting",
                entity_id="receipt_footer",
                field="value",
                before="old",
                after="new",
            ),
        ),
        summary="set receipt_footer",
        read_set={"key": "receipt_footer", "value": "old", "history_id": "hist-1"},
        risk=risk,
        reversibility=Reversibility.REVERSIBLE,
        now=now,
    )


class FakeSettingsExecutor:
    """Team B plug double: records calls, applies to a dict."""

    capability = "settings.set_single"

    def __init__(self, **behaviour):
        self.behaviour = behaviour
        self.calls = []
        self.applied = False
        self.current_version = None  # None = report expected (no drift)

    async def check_concurrency(self, ctx):
        self.calls.append("check_concurrency")
        if self.behaviour.get("concurrency_ok") is False:
            return ConcurrencyCheck(ok=False, reason="data_version_mismatch")
        current = self.current_version or ctx.expected_data_version
        return ConcurrencyCheck(ok=True, current_data_version=current)

    async def execute(self, ctx):
        self.calls.append("execute")
        assert ctx.idempotency_key.endswith(":exec")
        assert ctx.plan.capability == "settings.set_single"
        if self.behaviour.get("timeout"):
            self.applied = True  # landed, but the caller cannot know
            raise CapabilityExecutorTimeout()
        if self.behaviour.get("not_applied"):
            raise CapabilityExecutorNotApplied("occ_history_mismatch")
        if self.behaviour.get("boom"):
            raise RuntimeError("ambiguous failure")
        self.applied = True
        return CapabilityExecutionResult(output={"history_id": "hist-2"})

    async def verify(self, ctx):
        self.calls.append("verify")
        if self.behaviour.get("verify_inconclusive") and not self.behaviour.get("_verified_once"):
            self.behaviour["_verified_once"] = True
            return ProbeOutcome.INCONCLUSIVE
        return ProbeOutcome.FOUND if self.applied else ProbeOutcome.NOT_FOUND

    async def probe(self, ctx):
        self.calls.append("probe")
        outcome = self.behaviour.get("probe_outcome")
        if outcome is not None:
            return outcome
        return ProbeOutcome.FOUND if self.applied else ProbeOutcome.NOT_FOUND


def registry_with(executor=None):
    registry = CapabilityExecutorRegistry()
    if executor is not None:
        registry.register(executor)
    return registry


class Recorder:
    def __init__(self):
        self.jobs = []
        self.audit = []

    async def job_creator(self, session, tenant_id, task_id):
        self.jobs.append((tenant_id, task_id))
        return f"job-{len(self.jobs)}"

    async def audit_hook(self, record):
        self.audit.append(record)


async def approved_runtime(*, risk=RiskLevel.L3_INTERNAL_WRITE, capability="settings.set_single"):
    """Park + approve through the real runtime (shadow record created)."""
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    plan = make_plan(risk=risk, capability=capability)
    await runtime.plans.put(plan)
    ctx = CallerContext(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"settings:write"}),
        channel="chat",
    )
    request = await runtime.request_approval(ctx, plan, now=NOW)
    approval = await runtime.decide(
        ctx,
        request.request_id,
        approve=True,
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
    )
    decided = await runtime.requests.get(TENANT, request.request_id)
    fresh_plan = await runtime.plans.get(TENANT, plan.plan_id)
    return runtime, fresh_plan, decided, approval


async def enqueue(runtime, plan, request, *, mode, registry, recorder):
    return await maybe_enqueue_execution(
        object(),
        runtime,
        request=request,
        plan=plan,
        registry=registry,
        mode=mode,
        execute_mode="on",
        job_creator=recorder.job_creator,
        audit_hook=recorder.audit_hook,
        now=NOW,
    )


async def execute(runtime, plan, *, registry, recorder, mode=ExecutorMode.ON, now=None):
    return await execute_approved_plan(
        object(),
        runtime,
        tenant_id=TENANT,
        plan_id=plan.plan_id,
        registry=registry,
        mode=mode,
        execute_mode="on",
        audit_hook=recorder.audit_hook,
        now=now or NOW + timedelta(minutes=1),
    )


# --- flag: default OFF, shadow/on semantics fail-closed ---------------------


def test_executor_flag_defaults_off_and_modes_resolve():
    flag = flag_for("ai_v2_settings_executor")
    assert flag.env_name == "AI_V2_SETTINGS_EXECUTOR"
    assert flag.default == "off"
    assert Settings.model_fields["ai_v2_settings_executor"].default == "off"
    assert executor_mode("off", kill_switch=False) is ExecutorMode.OFF
    assert executor_mode("shadow", kill_switch=False) is ExecutorMode.SHADOW
    assert executor_mode("on", kill_switch=False) is ExecutorMode.ON
    assert executor_mode("on", kill_switch=True) is ExecutorMode.OFF
    assert executor_mode("shadow", kill_switch=True) is ExecutorMode.OFF
    with pytest.raises(ValueError):
        executor_mode("onn", kill_switch=False)


async def test_flag_off_approve_queues_nothing_and_audits_nothing():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    outcome = await enqueue(
        runtime,
        plan,
        request,
        mode=ExecutorMode.OFF,
        registry=registry_with(FakeSettingsExecutor()),
        recorder=recorder,
    )
    assert outcome.queued is False and outcome.reason == "executor_off"
    assert recorder.jobs == [] and recorder.audit == []
    live = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert live is None  # no live record; only the shadow record exists
    shadow = await runtime.executions.get_by_idempotency_key(TENANT, plan.idempotency_key)
    assert shadow is not None and shadow.shadow is True


async def test_shadow_audits_would_execute_and_queues_nothing():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    outcome = await enqueue(
        runtime,
        plan,
        request,
        mode=ExecutorMode.SHADOW,
        registry=registry_with(FakeSettingsExecutor()),
        recorder=recorder,
    )
    assert outcome.queued is False and outcome.reason == "executor_shadow"
    assert recorder.jobs == []
    assert [(r.event, r.reasons, r.executed) for r in recorder.audit] == [
        ("execution_refused", ("executor_shadow",), False)
    ]
    with pytest.raises(ExecutorRefused) as exc:
        await execute(
            runtime,
            plan,
            registry=registry_with(FakeSettingsExecutor()),
            recorder=recorder,
            mode=ExecutorMode.SHADOW,
        )
    assert exc.value.code == "executor_shadow"


async def test_on_without_registered_executor_queues_nothing():
    """The designed gate: `on` alone must not silently execute/queue."""
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    outcome = await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry_with(), recorder=recorder
    )
    assert outcome.queued is False and outcome.reason == "executor_not_registered"
    assert recorder.jobs == []


async def test_kill_switch_stops_enqueue_and_execute(monkeypatch):
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    registry = registry_with(FakeSettingsExecutor())
    monkeypatch.setattr(executor_core, "kill_switch_engaged", lambda: True)
    outcome = await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    assert outcome.queued is False and outcome.reason == "executor_off"
    assert recorder.jobs == []
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry=registry, recorder=recorder)
    assert exc.value.code == "executor_off"


# --- refuse non-settings / L4 / L5 -------------------------------------------


def test_registry_refuses_non_settings_and_duplicates():
    registry = CapabilityExecutorRegistry()
    for capability in ("products.update_price", "tenant.delete", "import.session.start"):
        fake = FakeSettingsExecutor()
        fake.capability = capability
        with pytest.raises(ExecutorRefused) as exc:
            registry.register(fake)
        assert exc.value.code == "capability_not_settings"
    registry.register(FakeSettingsExecutor())
    with pytest.raises(ExecutorRefused) as exc:
        registry.register(FakeSettingsExecutor())
    assert exc.value.code == "executor_duplicate"
    assert registry.get("tenant.delete") is None


async def test_enqueue_and_execute_refuse_non_settings_and_l4():
    registry = registry_with(FakeSettingsExecutor())
    for capability, risk, code in (
        ("products.update_price", RiskLevel.L3_INTERNAL_WRITE, "capability_not_settings"),
        ("settings.set_single", RiskLevel.L4_EXTERNAL_OR_MONEY, "risk_not_l3"),
    ):
        runtime, plan, request, _approval = await approved_runtime(capability=capability, risk=risk)
        recorder = Recorder()
        outcome = await enqueue(
            runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
        )
        assert outcome.queued is False and outcome.reason == code
        assert recorder.jobs == []
        with pytest.raises(ExecutorRefused) as exc:
            await execute(runtime, plan, registry=registry, recorder=recorder)
        assert exc.value.code == code


# --- happy path: queue -> execute -> verify -> confirm, idempotent ----------


async def test_on_gate_queues_once_and_executes_verified():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor()
    registry = registry_with(fake)

    outcome = await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    assert outcome.queued is True and outcome.job_id == "job-1"
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.APPROVED and record.shadow is False
    assert record.approval_id == request.approval_id

    # Idempotent enqueue replay: no second job.
    again = await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    assert again.queued is False and again.reason == "already_queued"
    assert len(recorder.jobs) == 1

    output = await execute(runtime, plan, registry=registry, recorder=recorder)
    assert output["verified"] is True and output["history_id"] == "hist-2"
    assert output["idempotent_replay"] is False
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.CONFIRMED
    # Shadow record untouched, never submitted.
    shadow = await runtime.executions.get_by_idempotency_key(TENANT, plan.idempotency_key)
    assert shadow.status is ExecutionStatus.APPROVED and shadow.shadow is True
    assert [r.event for r in recorder.audit] == [
        "execution_queued",
        "execution_submitted",
        "execution_confirmed",
    ]
    assert recorder.audit[-1].executed is True

    # Idempotent execute replay: domain executor not called again.
    replay = await execute(runtime, plan, registry=registry, recorder=recorder)
    assert replay["idempotent_replay"] is True and replay["verified"] is True
    assert fake.calls.count("execute") == 1


async def test_decide_approve_queues_only_through_gate():
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    plan = make_plan()
    await runtime.plans.put(plan)
    exits = []

    async def task_park(session, tenant_id, task_id, waiting):
        return SimpleNamespace(status="waiting_approval")

    async def task_exit(session, tenant_id, task_id, outcome, decision):
        exits.append(outcome)
        return SimpleNamespace(status="queued")

    ctx = CallerContext(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"settings:write"}),
        channel="chat",
    )
    request = await decide_surface.park_plan_for_approval(
        object(), runtime, ctx, plan, now=NOW, task_park=task_park
    )
    decider = Decider(
        tenant_id=TENANT,
        user_id=USER,
        permissions=frozenset({"ai:approve", "settings:write"}),
        role_code="admin",
    )
    recorder = Recorder()
    out = await decide_surface.decide(
        object(),
        runtime,
        decider,
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=task_exit,
        executor_registry=registry_with(FakeSettingsExecutor()),
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=recorder.job_creator,
    )
    assert out["executed"] is False  # queuing is not executing
    assert out["execution_queued"] is True and out["job_id"] == "job-1"
    assert out["task_status"] == "queued"

    # Replay queues no second job.
    replay = await decide_surface.decide(
        object(),
        runtime,
        decider,
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=task_exit,
        executor_registry=registry_with(FakeSettingsExecutor()),
        executor_mode=ExecutorMode.ON,
        execute_mode="on",
        job_creator=recorder.job_creator,
    )
    assert replay["idempotent_replay"] is True
    assert replay["execution_queued"] is False
    assert len(recorder.jobs) == 1


async def test_decide_approve_flag_off_queues_nothing():
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    plan = make_plan()
    await runtime.plans.put(plan)

    async def task_park(session, tenant_id, task_id, waiting):
        return SimpleNamespace(status="waiting_approval")

    async def task_exit(session, tenant_id, task_id, outcome, decision):
        return SimpleNamespace(status="queued")

    ctx = CallerContext(
        user_id=USER,
        tenant_id=TENANT,
        workspace_id=WORKSPACE,
        skill="orchestrator",
        permissions=frozenset({"settings:write"}),
        channel="chat",
    )
    request = await decide_surface.park_plan_for_approval(
        object(), runtime, ctx, plan, now=NOW, task_park=task_park
    )
    recorder = Recorder()
    out = await decide_surface.decide(
        object(),
        runtime,
        Decider(
            tenant_id=TENANT,
            user_id=USER,
            permissions=frozenset({"ai:approve", "settings:write"}),
            role_code="admin",
        ),
        request.request_id,
        decision="approve",
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
        task_exit=task_exit,
        executor_registry=registry_with(FakeSettingsExecutor()),
        executor_mode=ExecutorMode.OFF,
        job_creator=recorder.job_creator,
    )
    assert out["execution_queued"] is False
    assert out["execution_reason"] == "executor_off"
    assert recorder.jobs == []


# --- concurrency / approval liveness / proven-not-applied --------------------


async def test_data_version_drift_refuses_before_submit():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor()
    fake.current_version = "hist-999"  # drifted since prepare, executor says ok
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry=registry, recorder=recorder)
    assert exc.value.code == "data_version_mismatch"
    assert "execute" not in fake.calls
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.FAILED and record.verified_not_applied is True


async def test_expired_approval_refuses_in_worker():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor()
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(ExecutorRefused) as exc:
        await execute(
            runtime, plan, registry=registry, recorder=recorder, now=NOW + timedelta(hours=2)
        )
    assert exc.value.code == "approval_expired"
    assert fake.calls == []


async def test_proven_not_applied_fails_record_without_unknown():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(not_applied=True)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry=registry, recorder=recorder)
    assert exc.value.code == "occ_history_mismatch"
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.FAILED and record.verified_not_applied is True
    assert record.retry_allowed is True  # fresh plan/approval may re-prepare


# --- UNKNOWN: verify-before-retry, never re-execute ---------------------------


async def test_timeout_unknown_then_probe_found_confirms_without_retry():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(timeout=True)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(StepOutcomeUnknown) as exc:
        await execute(runtime, plan, registry=registry, recorder=recorder)
    assert exc.value.retry_probe is True
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.UNKNOWN and record.retry_allowed is False

    output = await execute(runtime, plan, registry=registry, recorder=recorder)
    assert output["verified"] is True and output["probe_resolved"] is True
    assert fake.calls.count("execute") == 1  # probed, never re-executed
    assert fake.calls.count("probe") == 1
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.CONFIRMED
    assert [r.event for r in recorder.audit][-3:] == [
        "execution_unknown",
        "execution_probe",
    ] or "execution_unknown" in [r.event for r in recorder.audit]


async def test_unknown_probe_not_found_fails_verified_not_applied():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(boom=True, probe_outcome=ProbeOutcome.NOT_FOUND)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry=registry, recorder=recorder)
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry=registry, recorder=recorder)
    assert exc.value.code == "probe_not_applied"
    assert fake.calls.count("execute") == 1
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.FAILED and record.verified_not_applied is True


async def test_unknown_inconclusive_probes_bounded_then_escalates():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(boom=True, probe_outcome=ProbeOutcome.INCONCLUSIVE)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry=registry, recorder=recorder)
    last = None
    for _ in range(8):
        with pytest.raises(StepOutcomeUnknown) as exc:
            await execute(runtime, plan, registry=registry, recorder=recorder)
        last = exc.value
    assert last.retry_probe is False  # probe budget exhausted: park, escalate
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.UNKNOWN and record.escalated is True
    assert fake.calls.count("execute") == 1


async def test_verify_inconclusive_goes_unknown_not_success():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(verify_inconclusive=True)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry=registry, recorder=recorder)
    record = await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))
    assert record.status is ExecutionStatus.UNKNOWN
    output = await execute(runtime, plan, registry=registry, recorder=recorder)
    assert output["verified"] is True and fake.calls.count("execute") == 1


# --- worker registration / handler no-op -------------------------------------


async def test_worker_registers_only_behind_full_gate_and_handler_noops_off():
    from app.workers import job_runner
    from app.workers.settings_executor import (
        handle_assistant_task_execution,
        register_settings_executor_worker,
    )

    saved = dict(job_runner._JOB_HANDLERS)
    try:
        assert register_settings_executor_worker(executor_raw="off") is False
        assert register_settings_executor_worker(executor_raw="shadow") is False
        assert (
            register_settings_executor_worker(
                executor_raw="on", decide_raw="off", runtime_raw="shadow"
            )
            is False
        )
        assert (
            register_settings_executor_worker(
                executor_raw="on",
                execute_raw="on",
                decide_raw="shadow",
                runtime_raw="shadow",
            )
            is True
        )
        assert "assistant.task.interactive" in job_runner.registered_job_kinds()
        assert "assistant.task.bulk" in job_runner.registered_job_kinds()
    finally:
        job_runner._JOB_HANDLERS.clear()
        job_runner._JOB_HANDLERS.update(saved)
    # Handler no-op flag-off (settings default): touches nothing.
    out = await handle_assistant_task_execution(object(), SimpleNamespace(id="job-x"))
    assert out == {"executed": False, "reason": "executor_off"}


# --- task transitions EXECUTING -> VERIFYING -> terminal ----------------------


class FakeSession:
    def __init__(self):
        self.added = []

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        return None


def _task_and_step(plan, *, status="queued", step_status="pending", seq=0):
    from app.modules.ai.tasks.models import AssistantTask, AssistantTaskStep

    task = AssistantTask(
        id=uuid.UUID(TASK),
        tenant_id=uuid.UUID(TENANT),
        kind="assistant_write",
        title="t",
        status=status,
        lane="interactive",
        idempotency_key="k",
        request_fingerprint="f" * 64,
        input={},
        result=None,
        waiting=None,
        progress=0,
        version=1,
        plan_id=uuid.UUID(plan.plan_id),
    )
    step = AssistantTaskStep(
        id=uuid.uuid4(),
        tenant_id=uuid.UUID(TENANT),
        task_id=task.id,
        seq=seq,
        step_key="step-1",
        capability="settings.set_single",
        status=step_status,
        idempotency_key="s",
        input={},
        attempts=0,
    )
    return task, step


def _patch_task(monkeypatch, task, steps):
    async def get_task(session, tenant_id, task_id):
        return task

    async def list_steps(session, tenant_id, task_id):
        return list(steps)

    monkeypatch.setattr(AssistantTaskService, "get_task", staticmethod(get_task))
    monkeypatch.setattr(AssistantTaskService, "list_steps", staticmethod(list_steps))


async def test_task_executing_verifying_completed(monkeypatch):
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    registry = registry_with(FakeSettingsExecutor())
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    outcome = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(runtime, registry=registry, mode=ExecutorMode.ON, execute_mode="on"),
        verifier=make_task_verifier(runtime, registry=registry),
    )
    assert outcome.task_status.value == "completed"
    assert task.status == "completed" and step.status == "confirmed"
    assert task.progress == 100


async def test_task_unknown_parks_verifying_then_probe_completes(monkeypatch):
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(timeout=True)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    session = FakeSession()
    first = await AssistantTaskService.advance_task(
        session,
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(runtime, registry=registry, mode=ExecutorMode.ON, execute_mode="on"),
        verifier=make_task_verifier(runtime, registry=registry),
    )
    assert first.task_status.value == "verifying" and first.needs_next_job is True
    assert task.status == "verifying" and step.status == "running"  # unconfirmed
    second = await AssistantTaskService.advance_task(
        session,
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(runtime, registry=registry, mode=ExecutorMode.ON, execute_mode="on"),
        verifier=make_task_verifier(runtime, registry=registry),
    )
    assert second.task_status.value == "completed"
    assert fake.calls.count("execute") == 1 and fake.calls.count("probe") == 1


async def test_task_failed_and_partially_completed(monkeypatch):
    # Single step, concurrency drift -> FAILED.
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    fake = FakeSettingsExecutor(concurrency_ok=False)
    registry = registry_with(fake)
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    outcome = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(runtime, registry=registry, mode=ExecutorMode.ON, execute_mode="on"),
        verifier=make_task_verifier(runtime, registry=registry),
    )
    assert outcome.task_status.value == "failed" and step.status == "failed"

    # Prior confirmed step + failing settings step -> PARTIALLY_COMPLETED.
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    registry = registry_with(FakeSettingsExecutor(concurrency_ok=False))
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    task, step = _task_and_step(plan, seq=1)
    _done_task, done_step = _task_and_step(plan, seq=0)
    done_step.step_key = "step-0"
    done_step.status = "confirmed"
    _patch_task(monkeypatch, task, [done_step, step])
    outcome = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(runtime, registry=registry, mode=ExecutorMode.ON, execute_mode="on"),
        verifier=make_task_verifier(runtime, registry=registry),
    )
    assert outcome.task_status.value == "partially_completed"
    assert done_step.status == "confirmed"  # confirmed work preserved


# --- audit vocabulary / migration (static; DB verdict owed to CI) -------------


def test_audit_execution_vocabulary_everywhere():
    events = (
        "execution_queued",
        "execution_refused",
        "execution_submitted",
        "execution_confirmed",
        "execution_failed",
        "execution_unknown",
        "execution_probe",
    )
    for rel in (
        "app/modules/ai/kernel/models.py",
        "app/modules/ai/kernel/db_request_stores.py",
        "migrations/versions/fe2026121201_ai_kernel_audit_execution_events.py",
    ):
        text = (BACKEND / rel).read_text(encoding="utf-8")
        for event in events:
            assert event in text, (rel, event)
    migration = (
        BACKEND / "migrations/versions/fe2026121201_ai_kernel_audit_execution_events.py"
    ).read_text(encoding="utf-8")
    assert 'down_revision: str | None = "fe2026121105"' in migration


async def test_expiry_sweep_spares_submitted_or_confirmed_execution():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    registry = registry_with(FakeSettingsExecutor())
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    await execute(runtime, plan, registry=registry, recorder=recorder)
    expired = await runtime.expire_due(TENANT, now=NOW + timedelta(hours=2))
    assert expired == ()
    current = await runtime.requests.get(TENANT, request.request_id)
    assert current.status.value == "approved"


async def test_expiry_sweep_still_expires_queued_unsubmitted():
    runtime, plan, request, _approval = await approved_runtime()
    recorder = Recorder()
    registry = registry_with(FakeSettingsExecutor())
    await enqueue(
        runtime, plan, request, mode=ExecutorMode.ON, registry=registry, recorder=recorder
    )
    expired = await runtime.expire_due(TENANT, now=NOW + timedelta(hours=2))
    assert [r.request_id for r in expired] == [request.request_id]
