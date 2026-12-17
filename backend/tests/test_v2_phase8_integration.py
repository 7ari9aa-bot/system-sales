"""FIHRIST v2 Phase 8 INTEGRATION: executor core (A) + settings handler (B).

End-to-end over in-memory kernel stores + a fake settings domain:
approve -> queue -> execute -> verify, behind BOTH flags
(``AI_V2_SETTINGS_EXECUTOR`` + ``AI_V2_SETTINGS_EXECUTE``, default
off). Either flag off/shadow = no queue and no domain write. Team C
must-fixes pinned here: shadow approvals never execute retroactively,
probe honesty (no fabricated history_id, inconclusive stays UNKNOWN),
permissions re-resolved and never None/bypass, UNKNOWN never
false-FAILED and never re-executed, kill switch re-checked at claim
and pre-submit, approve->enqueue idempotent replay, dangerous
allowlist keys refused at execute, hash binding, tenant/workspace/
branch isolation.

Deterministic, no DB, no LLM. DB/RLS/concurrent-claim proof is CI
(REQUIRE_DB=1), not claimed here; skipped != green.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import ConflictError
from app.modules.ai.kernel import executor_core
from app.modules.ai.kernel.approval_runtime import (
    ApprovalRuntimeMode,
    ApprovalShadowRuntime,
)
from app.modules.ai.kernel.execution import ExecutionStatus
from app.modules.ai.kernel.executor_core import (
    CapabilityExecutorRegistry,
    ExecutorMode,
    ExecutorRefused,
    execute_approved_plan,
    live_idempotency_key,
    make_step_executor,
    make_task_verifier,
    maybe_enqueue_execution,
)
from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.settings_capability import (
    EXECUTABLE_SETTING_KEYS,
    SAFE_SETTING_KEYS,
    SettingsExecuteMode,
    SettingSnapshot,
    SettingsSetSingleCapability,
)
from app.modules.ai.kernel.settings_executor_adapter import (
    SettingsCapabilityExecutorAdapter,
)
from app.modules.ai.tasks.service import AssistantTaskService, StepOutcomeUnknown

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
TENANT = str(uuid.uuid4())
WORKSPACE = str(uuid.uuid4())
TASK = str(uuid.uuid4())
USER = str(uuid.uuid4())
KEY = "print.copies"


class FakeDomain:
    """Settings domain double honouring OCC like SettingsService.set."""

    def __init__(self, value=1, history_id="h1"):
        self.value = value
        self.history_id = history_id
        self.writes: list[dict] = []
        self.fail_mode: str | None = None  # applied_then_raise|raise_third
        self.read_failures = 0  # probe reads that fail before succeeding

    async def read(self, ctx, key):
        if self.read_failures:
            self.read_failures -= 1
            raise RuntimeError("read unavailable")
        return SettingSnapshot(current_value=self.value, history_id=self.history_id)

    async def set_single(self, ctx, key, value, *, expected_history_id, expect_no_history, reason):
        self.writes.append(
            {"key": key, "value": value, "permissions": ctx.permissions, "tenant": ctx.tenant_id}
        )
        if expect_no_history and self.history_id is not None:
            raise ConflictError("history exists")
        if expected_history_id is not None and expected_history_id != self.history_id:
            raise ConflictError("history moved")
        if self.fail_mode == "raise_third":
            self.value = 5  # a third party value; outcome unproven
            self.history_id = "hX"
            raise RuntimeError("connection dropped")
        self.value = value
        self.history_id = "h2" if self.history_id != "h2" else "h3"
        if self.fail_mode == "applied_then_raise":
            self.read_failures = 1  # handler's probe read also fails
            raise RuntimeError("connection dropped after write")
        return SettingSnapshot(current_value=self.value, history_id=self.history_id)


class Recorder:
    def __init__(self):
        self.jobs: list = []
        self.audit: list = []

    async def job_creator(self, session, tenant_id, task_id):
        self.jobs.append((tenant_id, task_id))
        return f"job-{len(self.jobs)}"

    async def audit_hook(self, record):
        self.audit.append(record)


def caller(**overrides) -> CallerContext:
    base = {
        "user_id": USER,
        "tenant_id": TENANT,
        "workspace_id": WORKSPACE,
        "skill": "orchestrator",
        "permissions": frozenset({"settings:write"}),
        "branch_id": None,
        "channel": "screen",
    }
    base.update(overrides)
    return CallerContext(**base)


def make_adapter(domain, *, permissions=frozenset({"settings:write"}), mode=SettingsExecuteMode.ON):
    from app.modules.settings.registry import REGISTRY

    async def resolver(session, tenant_id, user_id):
        return permissions

    return SettingsCapabilityExecutorAdapter(
        domain_factory=lambda session, tenant_id: domain,
        permission_resolver=resolver,
        definition_lookup=REGISTRY.get,
        mode_provider=lambda: mode,
    )


def registry_with(adapter):
    registry = CapabilityExecutorRegistry()
    registry.register(adapter)
    return registry


async def approved(domain=None, *, key=KEY, value=2):
    """Prepare via Team B handler, park + approve via the real runtime."""
    from app.modules.settings.registry import REGISTRY

    domain = domain or FakeDomain()
    handler = SettingsSetSingleCapability(
        domain=domain, definition_lookup=REGISTRY.get, mode=SettingsExecuteMode.ON
    )
    plan = await handler.prepare(
        caller(), key=key, value=value, task_id=TASK, step_id="step-1", now=NOW
    )
    runtime = ApprovalShadowRuntime(
        mode=ApprovalRuntimeMode.SHADOW,
        permission_lookup=lambda cap: "settings:write",
    )
    await runtime.plans.put(plan)
    request = await runtime.request_approval(caller(), plan, now=NOW)
    await runtime.decide(
        caller(),
        request.request_id,
        approve=True,
        expected_changes_hash=plan.changes_hash,
        screen_confirmed=True,
        now=NOW,
    )
    decided = await runtime.requests.get(TENANT, request.request_id)
    fresh = await runtime.plans.get(TENANT, plan.plan_id)
    return runtime, fresh, decided, domain


async def enqueue(runtime, plan, request, registry, recorder, *, mode, execute_mode):
    return await maybe_enqueue_execution(
        object(),
        runtime,
        request=request,
        plan=plan,
        registry=registry,
        mode=mode,
        execute_mode=execute_mode,
        job_creator=recorder.job_creator,
        audit_hook=recorder.audit_hook,
        now=NOW,
    )


async def execute(runtime, plan, registry, recorder, *, mode=ExecutorMode.ON, execute_mode="on"):
    return await execute_approved_plan(
        object(),
        runtime,
        tenant_id=TENANT,
        plan_id=plan.plan_id,
        registry=registry,
        mode=mode,
        execute_mode=execute_mode,
        audit_hook=recorder.audit_hook,
        now=NOW + timedelta(minutes=1),
    )


async def live_record(runtime, plan):
    return await runtime.executions.get_by_idempotency_key(TENANT, live_idempotency_key(plan))


# --- dual-flag matrix: only on+on queues/writes ------------------------------


@pytest.mark.parametrize("executor", [ExecutorMode.OFF, ExecutorMode.SHADOW, ExecutorMode.ON])
@pytest.mark.parametrize("handler", ["off", "shadow", "on"])
async def test_flag_matrix_only_on_on_queues(executor, handler):
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    outcome = await enqueue(
        runtime, plan, request, registry, recorder, mode=executor, execute_mode=handler
    )
    both_on = executor is ExecutorMode.ON and handler == "on"
    assert outcome.queued is both_on
    assert len(recorder.jobs) == (1 if both_on else 0)
    assert domain.writes == []  # enqueue never writes the domain
    if executor is ExecutorMode.OFF:
        assert recorder.audit == []  # zero behaviour change
    if not both_on and executor is not ExecutorMode.OFF:
        assert outcome.reason in (
            "executor_shadow",
            "settings_execute_off",
            "settings_execute_shadow",
        )


async def test_execute_flag_off_or_shadow_at_claim_defers_no_write():
    for handler in ("off", "shadow"):
        runtime, plan, request, domain = await approved()
        recorder = Recorder()
        registry = registry_with(make_adapter(domain))
        await enqueue(
            runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
        )
        with pytest.raises(ExecutorRefused) as exc:
            await execute(runtime, plan, registry, recorder, execute_mode=handler)
        assert exc.value.code == f"settings_execute_{handler}"
        assert domain.writes == []
        record = await live_record(runtime, plan)
        assert record.status is ExecutionStatus.APPROVED  # parked, not false-FAILED


# --- happy path + replay ------------------------------------------------------


async def test_approve_queue_execute_verify_confirmed_write_count_one():
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    queued = await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    assert queued.queued and len(recorder.jobs) == 1
    # Enqueue replay: no second job, no second record.
    replay = await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    assert replay.queued is False and replay.reason == "already_queued"
    assert len(recorder.jobs) == 1

    output = await execute(runtime, plan, registry, recorder)
    assert output["verified"] is True and output["history_id"] == "h2"
    assert output["setting_key"] == KEY
    assert len(domain.writes) == 1 and domain.value == 2
    # Permissions reached the domain as the approver's real grants.
    assert domain.writes[0]["permissions"] == frozenset({"settings:write"})
    record = await live_record(runtime, plan)
    assert record.status is ExecutionStatus.CONFIRMED and record.shadow is False
    assert [r.event for r in recorder.audit] == [
        "execution_queued",
        "execution_submitted",
        "execution_confirmed",
    ]
    # Execute replay: verified from the record, domain untouched.
    again = await execute(runtime, plan, registry, recorder)
    assert again["idempotent_replay"] is True and len(domain.writes) == 1


async def test_shadow_approval_never_executes_retroactively():
    # Approved while flags off: no live record was queued. Flipping
    # both flags on and claiming must refuse, never create-and-execute.
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry, recorder)
    assert exc.value.code == "execution_not_queued"
    assert domain.writes == []
    assert await live_record(runtime, plan) is None


# --- OCC drift / already-applied honesty -------------------------------------


async def test_occ_drift_no_write_requires_reapproval():
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    domain.value, domain.history_id = 3, "h-manual"  # manual edit after approve
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry, recorder)
    assert exc.value.code == "data_version_mismatch"
    assert domain.writes == [] and domain.value == 3  # manual value survives
    record = await live_record(runtime, plan)
    assert record.status is ExecutionStatus.FAILED


async def test_manual_same_value_is_not_claimed_as_assistant_confirmed():
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    domain.value, domain.history_id = 2, "h-manual"  # manual write to intended
    with pytest.raises(ExecutorRefused):
        await execute(runtime, plan, registry, recorder)
    assert domain.writes == []
    record = await live_record(runtime, plan)
    assert record.status is not ExecutionStatus.CONFIRMED


# --- UNKNOWN: probe, never re-execute, inconclusive stays UNKNOWN ------------


async def test_unknown_probe_confirms_without_reexecuting():
    domain = FakeDomain()
    domain.fail_mode = "applied_then_raise"
    runtime, plan, request, domain = await approved(domain)
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry, recorder)
    record = await live_record(runtime, plan)
    assert record.status is ExecutionStatus.UNKNOWN
    output = await execute(runtime, plan, registry, recorder)  # probe claim
    assert output["verified"] is True and output["probe_resolved"] is True
    assert len(domain.writes) == 1  # exactly one domain write attempt


async def test_unknown_inconclusive_stays_unknown_no_reexecute():
    domain = FakeDomain()
    domain.fail_mode = "raise_third"
    runtime, plan, request, domain = await approved(domain)
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry, recorder)
    with pytest.raises(StepOutcomeUnknown):
        await execute(runtime, plan, registry, recorder)  # probe: third value
    record = await live_record(runtime, plan)
    assert record.status is ExecutionStatus.UNKNOWN  # never false-FAILED
    assert len(domain.writes) == 1


# --- denied / dangerous keys ---------------------------------------------------


def test_executable_allowlist_is_the_safe_subset():
    assert EXECUTABLE_SETTING_KEYS < SAFE_SETTING_KEYS
    assert EXECUTABLE_SETTING_KEYS == {
        "inventory.dead_stock_days",
        "inventory.expiry_alert_days",
        "print.copies",
        "print.paper_width",
    }
    for dangerous in (
        "print.header_text",
        "print.footer_text",
        "customer_agent.formality",
        "customer_agent.response_language",
        "notifications.low_stock_alert",
        "analytics_agent.default_period",
    ):
        assert dangerous in SAFE_SETTING_KEYS  # shadow-preparable
        assert dangerous not in EXECUTABLE_SETTING_KEYS  # never L3-executable


async def test_denied_key_plan_refused_at_execute_no_write():
    domain = FakeDomain(value="old footer")
    runtime, plan, request, domain = await approved(
        domain, key="print.footer_text", value="شكرا لزيارتكم"
    )
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry, recorder)
    assert exc.value.code == "setting_not_executable_l3"
    assert domain.writes == []


# --- permissions / isolation / hash / kill switch ------------------------------


async def test_permission_revoked_at_execute_refuses_no_write():
    for permissions in (None, frozenset(), frozenset({"orders:read"})):
        runtime, plan, request, domain = await approved()
        recorder = Recorder()
        registry = registry_with(make_adapter(domain, permissions=permissions))
        await enqueue(
            runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
        )
        with pytest.raises(ExecutorRefused) as exc:
            await execute(runtime, plan, registry, recorder)
        assert exc.value.code == "permission_not_held"
        assert domain.writes == []


async def test_tenant_isolation_and_hash_binding():
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    with pytest.raises(ExecutorRefused) as exc:
        await execute_approved_plan(
            object(),
            runtime,
            tenant_id=str(uuid.uuid4()),
            plan_id=plan.plan_id,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="on",
            now=NOW + timedelta(minutes=1),
        )
    assert exc.value.code == "plan_not_found"  # no cross-tenant oracle
    assert domain.writes == []
    # Tampered request hash: approval no longer binds this plan.
    tampered = dataclasses.replace(request, changes_hash="0" * 64)
    await runtime.requests.put(tampered)
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry, recorder)
    assert exc.value.code == "approval_hash_mismatch"
    assert domain.writes == []


async def test_kill_switch_rechecked_at_claim_and_pre_submit(monkeypatch):
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    monkeypatch.setattr(executor_core, "kill_switch_engaged", lambda: True)
    with pytest.raises(ExecutorRefused) as exc:
        await execute(runtime, plan, registry, recorder)
    assert exc.value.code == "executor_off"
    assert domain.writes == []
    record = await live_record(runtime, plan)
    assert record.status is ExecutionStatus.APPROVED  # deferred, not failed


# --- task level: UNKNOWN parks VERIFYING, deferred parks QUEUED ---------------


class FakeSession:
    def __init__(self):
        self.added = []

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        return None


def _task_and_step(plan):
    from app.modules.ai.tasks.models import AssistantTask, AssistantTaskStep

    task = AssistantTask(
        id=uuid.UUID(TASK),
        tenant_id=uuid.UUID(TENANT),
        kind="assistant_write",
        title="t",
        status="queued",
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
        seq=0,
        step_key="step-1",
        capability="settings.set_single",
        status="pending",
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


async def test_task_end_to_end_completed_and_unknown_not_failed(monkeypatch):
    # Happy: QUEUED -> EXECUTING -> VERIFYING -> COMPLETED, one write.
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    outcome = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(
            runtime,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="on",
            now=NOW + timedelta(minutes=1),
        ),
        verifier=make_task_verifier(runtime, registry=registry, now=NOW + timedelta(minutes=1)),
    )
    assert outcome.task_status.value == "completed" and len(domain.writes) == 1

    # UNKNOWN: parks VERIFYING (never FAILED); retry_failed claim probes
    # only -- the domain write is never re-run.
    domain = FakeDomain()
    domain.fail_mode = "applied_then_raise"
    runtime, plan, request, domain = await approved(domain)
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    first = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(
            runtime,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="on",
            now=NOW + timedelta(minutes=1),
        ),
        verifier=make_task_verifier(runtime, registry=registry, now=NOW + timedelta(minutes=1)),
        retry_failed=True,
    )
    assert first.task_status.value == "verifying" and step.status == "running"
    second = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(
            runtime,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="on",
            now=NOW + timedelta(minutes=1),
        ),
        verifier=make_task_verifier(runtime, registry=registry, now=NOW + timedelta(minutes=1)),
        retry_failed=True,
    )
    assert second.task_status.value == "completed"
    assert len(domain.writes) == 1


async def test_task_deferred_when_handler_flag_off_parks_queued(monkeypatch):
    runtime, plan, request, domain = await approved()
    recorder = Recorder()
    registry = registry_with(make_adapter(domain))
    await enqueue(
        runtime, plan, request, registry, recorder, mode=ExecutorMode.ON, execute_mode="on"
    )
    task, step = _task_and_step(plan)
    _patch_task(monkeypatch, task, [step])
    outcome = await AssistantTaskService.advance_task(
        FakeSession(),
        uuid.UUID(TENANT),
        task.id,
        make_step_executor(
            runtime,
            registry=registry,
            mode=ExecutorMode.ON,
            execute_mode="off",
            now=NOW + timedelta(minutes=1),
        ),
        verifier=make_task_verifier(runtime, registry=registry, now=NOW + timedelta(minutes=1)),
    )
    assert outcome.task_status.value == "queued"  # not false-FAILED
    assert step.status == "pending" and domain.writes == []
