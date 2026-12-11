"""Assistant task checkpoint tests (FIHRIST v2 Phase 2, Team C).

Pure tests pin the state machine and resume rule without a database.
DB tests (``tenant_ctx`` fixture; skipped only when no test DB is
configured, which REQUIRE_DB=1 turns into a failure in CI) prove
idempotent submission, checkpoint resume, waiting approval/input and
tenant isolation against the real schema + RLS.
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.ai.tasks.service import (
    AssistantTaskService,
    IdempotencyConflictError,
    StepSpec,
    StepWaitingApproval,
    TaskNotFoundError,
)
from app.modules.ai.tasks.states import (
    CheckpointGapError,
    IllegalTransitionError,
    StepStatus,
    TaskLane,
    TaskStatus,
    assert_step_transition,
    assert_task_transition,
    progress_percent,
    resume_index,
)

# ------------------------------------------------------------- pure rules --


def test_illegal_task_transitions_are_rejected() -> None:
    for current, target in [
        (TaskStatus.CREATED, TaskStatus.COMPLETED),
        (TaskStatus.CREATED, TaskStatus.RUNNING),
        (TaskStatus.QUEUED, TaskStatus.COMPLETED),
        (TaskStatus.WAITING_APPROVAL, TaskStatus.EXECUTING),
        (TaskStatus.COMPLETED, TaskStatus.QUEUED),
        (TaskStatus.FAILED, TaskStatus.RUNNING),
        (TaskStatus.CANCELLED, TaskStatus.QUEUED),
        (TaskStatus.EXPIRED, TaskStatus.QUEUED),
    ]:
        with pytest.raises(IllegalTransitionError):
            assert_task_transition(current, target)


def test_legal_task_lifecycle_is_accepted() -> None:
    path = [
        TaskStatus.CREATED,
        TaskStatus.PLANNING,
        TaskStatus.WAITING_APPROVAL,
        TaskStatus.QUEUED,
        TaskStatus.RUNNING,
        TaskStatus.EXECUTING,
        TaskStatus.QUEUED,
        TaskStatus.RUNNING,
        TaskStatus.VERIFYING,
        TaskStatus.COMPLETED,
    ]
    for current, target in zip(path, path[1:], strict=False):
        assert_task_transition(current, target)


def test_confirmed_step_is_terminal() -> None:
    for target in StepStatus:
        with pytest.raises(IllegalTransitionError):
            assert_step_transition(StepStatus.CONFIRMED, target)


def test_resume_only_from_last_confirmed_step() -> None:
    assert resume_index([]) is None
    assert resume_index([StepStatus.PENDING]) == 0
    assert resume_index([StepStatus.CONFIRMED, StepStatus.CONFIRMED, StepStatus.PENDING]) == 2
    # Crashed mid-step: unconfirmed running step is the resume point.
    assert resume_index([StepStatus.CONFIRMED, StepStatus.RUNNING, StepStatus.PENDING]) == 1
    assert resume_index([StepStatus.CONFIRMED, StepStatus.SKIPPED]) is None


def test_resume_refuses_checkpoint_gap() -> None:
    with pytest.raises(CheckpointGapError):
        resume_index([StepStatus.PENDING, StepStatus.CONFIRMED])


def test_progress_counts_only_done_steps() -> None:
    assert progress_percent([]) == 0
    assert progress_percent([StepStatus.CONFIRMED, StepStatus.PENDING]) == 50
    assert progress_percent([StepStatus.CONFIRMED, StepStatus.SKIPPED]) == 100


# ------------------------------------------------------------ DB-backed --


async def _make_task(ctx, *, key: str = "submit-1", steps: int = 3):
    task, created = await AssistantTaskService.create_task(
        ctx.session,
        ctx.tenant_id,
        kind="import.apply",
        title="Apply import",
        idempotency_key=key,
        actor_user_id=ctx.user.id,
        lane=TaskLane.BULK,
        input={"batch": 7},
        steps=[StepSpec(step_key=f"step_{i}") for i in range(steps)],
    )
    assert created
    return task


async def test_duplicate_submit_is_idempotent(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx)
    again, created = await AssistantTaskService.create_task(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        kind="import.apply",
        title="Apply import",
        idempotency_key="submit-1",
        input={"batch": 7},
        steps=[StepSpec(step_key="step_0")],
    )
    assert not created
    assert again.id == task.id
    steps = await AssistantTaskService.list_steps(tenant_ctx.session, tenant_ctx.tenant_id, task.id)
    assert len(steps) == 3  # duplicate submit added nothing


async def test_same_key_different_request_conflicts(tenant_ctx) -> None:
    await _make_task(tenant_ctx)
    with pytest.raises(IdempotencyConflictError):
        await AssistantTaskService.create_task(
            tenant_ctx.session,
            tenant_ctx.tenant_id,
            kind="import.apply",
            title="Apply import",
            idempotency_key="submit-1",
            input={"batch": 8},
        )


async def test_advance_checkpoints_and_resume_skips_confirmed(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx)
    await AssistantTaskService.enqueue(tenant_ctx.session, tenant_ctx.tenant_id, task.id)
    ran: list[str] = []

    async def executor(session, task_row, step):
        ran.append(step.step_key)
        return {"done": step.step_key}

    outcome = await AssistantTaskService.advance_task(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
    )
    assert outcome.needs_next_job and outcome.step_key == "step_0"
    # Simulate crash + resume: step_0 is confirmed and must never re-run.
    for _ in range(3):
        outcome = await AssistantTaskService.advance_task(
            tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
        )
    assert ran == ["step_0", "step_1", "step_2"]
    snapshot = await AssistantTaskService.progress_snapshot(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id
    )
    assert snapshot["status"] == TaskStatus.COMPLETED.value
    assert snapshot["progress"] == 100
    events = await AssistantTaskService.list_events(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id
    )
    assert [event.seq for event in events] == sorted(event.seq for event in events)
    assert any(event.event_type == "task.step_confirmed" for event in events)


async def test_waiting_approval_parks_then_resumes(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx, steps=1)
    await AssistantTaskService.enqueue(tenant_ctx.session, tenant_ctx.tenant_id, task.id)
    calls = 0

    async def executor(session, task_row, step):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise StepWaitingApproval({"prompt": "approve price change?"})
        return {"ok": True}

    outcome = await AssistantTaskService.advance_task(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
    )
    assert outcome.task_status == TaskStatus.WAITING_APPROVAL
    assert not outcome.needs_next_job
    await AssistantTaskService.resume_from_waiting(
        tenant_ctx.session,
        tenant_ctx.tenant_id,
        task.id,
        decision={"approved": True},
    )
    outcome = await AssistantTaskService.advance_task(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
    )
    assert outcome.task_status == TaskStatus.COMPLETED


async def test_failed_step_preserves_confirmed_work(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx, steps=2)
    await AssistantTaskService.enqueue(tenant_ctx.session, tenant_ctx.tenant_id, task.id)

    async def executor(session, task_row, step):
        if step.step_key == "step_1":
            raise RuntimeError("provider down")
        return {"ok": True}

    await AssistantTaskService.advance_task(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
    )
    outcome = await AssistantTaskService.advance_task(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, executor
    )
    assert outcome.task_status == TaskStatus.PARTIALLY_COMPLETED
    steps = await AssistantTaskService.list_steps(tenant_ctx.session, tenant_ctx.tenant_id, task.id)
    assert steps[0].status == StepStatus.CONFIRMED.value
    assert steps[1].status == StepStatus.FAILED.value


async def test_tenant_isolation(tenant_ctx, make_tenant) -> None:
    from app.core.db import bind_tenant

    task = await _make_task(tenant_ctx)
    other = await make_tenant()
    # Bind the OTHER tenant's GUC: RLS itself must hide the first task,
    # not just the service filter.
    await bind_tenant(tenant_ctx.session, other.id)
    with pytest.raises(TaskNotFoundError):
        await AssistantTaskService.get_task(tenant_ctx.session, other.id, task.id)
    # Same idempotency key under another tenant is a different task.
    other_task, created = await AssistantTaskService.create_task(
        tenant_ctx.session,
        other.id,
        kind="import.apply",
        title="Apply import",
        idempotency_key="submit-1",
        input={"batch": 7},
    )
    assert created and other_task.id != task.id


async def test_illegal_transition_via_service_is_rejected(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx, steps=0)
    with pytest.raises(IllegalTransitionError):
        await AssistantTaskService.transition(tenant_ctx.session, task, TaskStatus.COMPLETED)


async def test_plan_linkage_interface(tenant_ctx) -> None:
    task = await _make_task(tenant_ctx, steps=0)
    plan_id = uuid.uuid4()
    linked = await AssistantTaskService.link_plan(
        tenant_ctx.session, tenant_ctx.tenant_id, task.id, plan_id
    )
    assert linked.plan_id == plan_id
