"""Assistant task checkpoint service (FIHRIST v2 Phase 2, Team C).

Thin layer over the existing Postgres JobRunner — no parallel executor:

- A task is the durable merchant-facing record; a ``jobs`` row is only the
  vehicle. One JobRunner claim advances **one step** (``advance_task``) and
  the checkpoint commits with that job's transaction. This matters because
  the runner executes handlers inside one transaction/savepoint: a handler
  that ran many steps would lose every checkpoint on crash. One step per
  claim means a crash loses at most the in-flight, unconfirmed step, which
  resume re-runs under its stable idempotency key.
- Waiting for approval/input completes the current job; resuming enqueues a
  fresh job. Nothing polls or sleeps holding a worker.
- Interactive and bulk tasks enqueue under different job kinds
  (``assistant.task.interactive`` / ``assistant.task.bulk``) so worker
  pools can isolate them; today one pool claims both.

Ownership boundary: this module owns task/step/event persistence, the
state machine, checkpoint/resume and progress events. It does NOT decide
what a step does — the caller injects a step executor (Plan/Approval is
Team B, the read path is Team A). ``plan_id`` linkage is exposed, not
interpreted.

Services never commit: the caller owns the transaction (repo convention).
Every query is tenant-filtered in the service AND protected by FORCE RLS;
a cross-tenant id reads as "not found", never as a leak or a distinct
error the caller could probe with.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.tasks.models import AssistantTask, AssistantTaskEvent, AssistantTaskStep
from app.modules.ai.tasks.states import (
    TERMINAL_TASK_STATUSES,
    StepStatus,
    TaskLane,
    TaskStatus,
    assert_step_transition,
    assert_task_transition,
    progress_percent,
    resume_index,
)

JOB_KIND_BY_LANE: dict[TaskLane, str] = {
    TaskLane.INTERACTIVE: "assistant.task.interactive",
    TaskLane.BULK: "assistant.task.bulk",
}


class TaskNotFoundError(LookupError):
    """No such task for this tenant (cross-tenant ids land here too)."""


class IdempotencyConflictError(ValueError):
    """Same idempotency key, different request — refuse, never guess."""


class StepWaitingApproval(Exception):
    """Executor signal: this step needs merchant approval before its effect."""

    def __init__(self, waiting: dict[str, Any]) -> None:
        super().__init__("waiting_approval")
        self.waiting = waiting


class StepWaitingInput(Exception):
    """Executor signal: this step needs merchant input before it can run."""

    def __init__(self, waiting: dict[str, Any]) -> None:
        super().__init__("waiting_input")
        self.waiting = waiting


class StepOutcomeUnknown(Exception):
    """Executor signal: the effect was submitted, outcome unproven.

    The task moves EXECUTING -> VERIFYING with the step left
    unconfirmed (never FAILED, never COMPLETED); the next claim
    re-runs the step executor, which must probe/verify before any
    retry of the effect. ``retry_probe=False`` (probe budget
    exhausted/escalated) parks the task in VERIFYING without another
    job -- ops/the merchant decide, the model never guesses.
    """

    def __init__(self, *, record_id: str | None = None, retry_probe: bool = True) -> None:
        super().__init__("outcome_unknown")
        self.record_id = record_id
        self.retry_probe = retry_probe


class StepOutcomeDeferred(Exception):
    """Executor signal: not now, and provably no effect was submitted.

    A flag flip / kill switch / unregistered executor after enqueue
    parks the task back in QUEUED with the step reset to PENDING --
    never FAILED (that would be a false failure), never COMPLETED.
    No follow-up job is queued by this claim; re-enabling the gate
    plus the approval-TTL sweep bound the parked task. If the
    execution record had already reached SUBMITTED, the next claim's
    executor must probe it before any retry (verify-before-retry);
    ``retry_failed`` never re-runs a SUBMITTED/UNKNOWN effect because
    the executor checks the record status before submitting.
    """

    def __init__(self, reason: str = "deferred") -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class StepSpec:
    step_key: str
    capability: str | None = None
    input: dict[str, Any] | None = None


@dataclass(frozen=True)
class AdvanceOutcome:
    task_status: TaskStatus
    step_key: str | None  # step that ran, if any
    # True when the caller should enqueue another job to keep advancing.
    needs_next_job: bool


# (session, task, step) -> verified output dict. Raising StepWaitingApproval
# / StepWaitingInput parks the task; any other exception fails the step.
# Returning means the effect is CONFIRMED — the executor must have verified
# it against the system of record before returning (kernel rule: success is
# never declared from model words). The step's idempotency_key is on the row.
StepExecutor = Callable[
    [AsyncSession, AssistantTask, AssistantTaskStep], Awaitable[dict[str, Any] | None]
]
# (session, task, steps) -> result dict; raise to fail verification.
TaskVerifier = Callable[
    [AsyncSession, AssistantTask, list[AssistantTaskStep]], Awaitable[dict[str, Any] | None]
]


def request_fingerprint(kind: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"kind": kind, "input": payload}, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def step_idempotency_key(task_id: uuid.UUID, step_key: str) -> str:
    return f"assistant-task:{task_id}:{step_key}"


class AssistantTaskService:
    # ------------------------------------------------------------ create --
    @staticmethod
    async def create_task(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        kind: str,
        title: str,
        idempotency_key: str,
        actor_user_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        plan_id: uuid.UUID | None = None,
        lane: TaskLane = TaskLane.INTERACTIVE,
        input: dict[str, Any] | None = None,
        steps: list[StepSpec] | None = None,
        expires_at: datetime | None = None,
        task_id: uuid.UUID | None = None,
    ) -> tuple[AssistantTask, bool]:
        """Create a task (+steps) or return the existing one for a duplicate
        submit. Returns ``(task, created)``. Same key + same request is a
        no-op returning the original; same key + different request raises
        :class:`IdempotencyConflictError`.

        ``task_id`` (Phase 11) lets a caller that already stamped the id
        into another durable record (a Plan's ``task_id``) materialize
        exactly that row: create-or-get by id AND idempotency key, so a
        deduped plan reuses its one task and a mismatched pair (same id,
        different tenant/key/request) refuses with the same generic
        conflict -- never a second row, never an oracle."""
        if not kind or not title or not idempotency_key:
            raise ValueError("kind, title and idempotency_key are required")
        payload = input or {}
        fingerprint = request_fingerprint(kind, payload)

        existing = await AssistantTaskService._by_idempotency_key(
            session, tenant_id, idempotency_key
        )
        if existing is not None:
            if task_id is not None and existing.id != task_id:
                raise IdempotencyConflictError(
                    "idempotency_key already used for a different request"
                )
            return AssistantTaskService._dedupe(existing, fingerprint), False
        if task_id is not None:
            # The id is already stamped elsewhere (Plan.task_id); if a row
            # with that id exists under any other binding, refuse generic.
            # (Under FORCE RLS a foreign row may be invisible here; the PK
            # conflict at flush then refuses instead -- same outcome.)
            by_id = (
                await session.execute(select(AssistantTask).where(AssistantTask.id == task_id))
            ).scalar_one_or_none()
            if by_id is not None:
                raise IdempotencyConflictError(
                    "idempotency_key already used for a different request"
                )

        task = AssistantTask(
            id=task_id or uuid.uuid4(),
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            conversation_id=conversation_id,
            plan_id=plan_id,
            kind=kind,
            title=title,
            status=TaskStatus.CREATED.value,
            lane=lane.value,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            input=payload,
            progress=0,
            version=1,
            expires_at=expires_at,
        )
        try:
            async with session.begin_nested():
                session.add(task)
                await session.flush()
                for seq, spec in enumerate(steps or []):
                    session.add(
                        AssistantTaskStep(
                            tenant_id=tenant_id,
                            task_id=task.id,
                            seq=seq,
                            step_key=spec.step_key,
                            capability=spec.capability,
                            status=StepStatus.PENDING.value,
                            idempotency_key=step_idempotency_key(task.id, spec.step_key),
                            input=spec.input or {},
                            attempts=0,
                        )
                    )
                await session.flush()
        except IntegrityError:
            # Concurrent duplicate submit won the race; the unique constraint
            # is the arbiter, not the pre-check above.
            existing = await AssistantTaskService._by_idempotency_key(
                session, tenant_id, idempotency_key
            )
            if existing is None:
                raise
            return AssistantTaskService._dedupe(existing, fingerprint), False

        await AssistantTaskService._emit(
            session, task, "task.created", to_status=TaskStatus.CREATED
        )
        await session.flush()
        return task, True

    @staticmethod
    def _dedupe(task: AssistantTask, fingerprint: str) -> AssistantTask:
        if task.request_fingerprint != fingerprint:
            raise IdempotencyConflictError("idempotency_key already used for a different request")
        return task

    @staticmethod
    async def _by_idempotency_key(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str
    ) -> AssistantTask | None:
        return (
            await session.execute(
                select(AssistantTask).where(
                    AssistantTask.tenant_id == tenant_id,
                    AssistantTask.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()

    # -------------------------------------------------------------- read --
    @staticmethod
    async def get_task(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> AssistantTask:
        task = (
            await session.execute(
                select(AssistantTask).where(
                    AssistantTask.tenant_id == tenant_id, AssistantTask.id == task_id
                )
            )
        ).scalar_one_or_none()
        if task is None:
            raise TaskNotFoundError(f"assistant task {task_id} not found")
        return task

    @staticmethod
    async def list_steps(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> list[AssistantTaskStep]:
        return list(
            (
                await session.execute(
                    select(AssistantTaskStep)
                    .where(
                        AssistantTaskStep.tenant_id == tenant_id,
                        AssistantTaskStep.task_id == task_id,
                    )
                    .order_by(AssistantTaskStep.seq)
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def list_events(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        *,
        after_seq: int = 0,
        limit: int = 200,
    ) -> list[AssistantTaskEvent]:
        """Progress events after ``after_seq`` — the replay/poll interface
        for chat, voice and any future progress UI."""
        return list(
            (
                await session.execute(
                    select(AssistantTaskEvent)
                    .where(
                        AssistantTaskEvent.tenant_id == tenant_id,
                        AssistantTaskEvent.task_id == task_id,
                        AssistantTaskEvent.seq > after_seq,
                    )
                    .order_by(AssistantTaskEvent.seq)
                    .limit(max(1, min(limit, 500)))
                )
            )
            .scalars()
            .all()
        )

    @staticmethod
    async def progress_snapshot(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> dict[str, Any]:
        """Merchant-facing progress shape; no internal columns leak."""
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
        return {
            "task_id": str(task.id),
            "kind": task.kind,
            "title": task.title,
            "status": task.status,
            "lane": task.lane,
            "plan_id": str(task.plan_id) if task.plan_id else None,
            "progress": task.progress,
            "waiting": task.waiting,
            "result": task.result,
            "last_error": task.last_error,
            "steps": [
                {
                    "seq": step.seq,
                    "step_key": step.step_key,
                    "status": step.status,
                    "attempts": step.attempts,
                }
                for step in steps
            ],
            "version": task.version,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        }

    # -------------------------------------------------------- transitions --
    @staticmethod
    async def transition(
        session: AsyncSession,
        task: AssistantTask,
        target: TaskStatus,
        *,
        waiting: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> AssistantTask:
        """Move the task, emitting a progress event. Illegal moves raise."""
        current = TaskStatus(task.status)
        assert_task_transition(current, target)
        task.status = target.value
        if waiting is not None:
            task.waiting = waiting
        elif target not in (TaskStatus.WAITING_INPUT, TaskStatus.WAITING_APPROVAL):
            task.waiting = None
        if result is not None:
            task.result = result
        if error is not None:
            task.last_error = error[:2000]
        now = datetime.now(UTC)
        if target in (TaskStatus.RUNNING, TaskStatus.EXECUTING) and task.started_at is None:
            task.started_at = now
        if target in TERMINAL_TASK_STATUSES:
            task.finished_at = now
        task.version += 1
        await AssistantTaskService._emit(
            session,
            task,
            f"task.{target.value}",
            from_status=current,
            to_status=target,
            payload={"waiting": task.waiting} if task.waiting else {},
        )
        await session.flush()
        return task

    @staticmethod
    async def link_plan(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID, plan_id: uuid.UUID
    ) -> AssistantTask:
        """Team B interface: attach the plan that this task executes."""
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        if TaskStatus(task.status) in TERMINAL_TASK_STATUSES:
            raise ValueError("cannot link a plan to a terminal task")
        task.plan_id = plan_id
        task.version += 1
        await AssistantTaskService._emit(
            session, task, "task.plan_linked", payload={"plan_id": str(plan_id)}
        )
        await session.flush()
        return task

    @staticmethod
    async def update_waiting(
        session: AsyncSession, task: AssistantTask, waiting: dict[str, Any]
    ) -> AssistantTask:
        """Move the waiting target (superseded plan) without leaving the
        waiting state; emits one event, replay-safe by caller check."""
        status = TaskStatus(task.status)
        task.waiting = dict(waiting)
        task.version += 1
        await AssistantTaskService._emit(
            session,
            task,
            f"task.{status.value}",
            from_status=status,
            to_status=status,
            payload={"waiting": task.waiting},
        )
        await session.flush()
        return task

    @staticmethod
    async def transition_step(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        step_key: str,
        target: StepStatus,
        *,
        input: dict[str, Any] | None = None,
    ) -> AssistantTaskStep:
        """Move one step along the step state machine, emitting an event.

        Phase 11 plan tasks: the single plan step goes PENDING -> RUNNING
        -> WAITING_APPROVAL (L3 park) or WAITING_INPUT (L2 review) before
        any executor claim; ``input`` rebinds the step to the live
        (superseding) plan. Illegal moves raise; nothing is queued here.
        """
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
        step = next((row for row in steps if row.step_key == step_key), None)
        if step is None:
            raise TaskNotFoundError(f"assistant task step {step_key} not found")
        if StepStatus(step.status) is not target:
            AssistantTaskService._set_step(step, target)
            task.version += 1
            await AssistantTaskService._emit(
                session,
                task,
                f"task.step_{target.value}",
                step_key=step_key,
            )
        if input is not None:
            step.input = dict(input)
        await session.flush()
        return step

    @staticmethod
    async def enqueue(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> AssistantTask:
        """Queue the task on JobRunner (lane selects the job kind).

        Duplicate enqueue of an already-queued/running task is a no-op
        returning the task, so a retried submit cannot double-run steps —
        and even if two jobs existed, ``advance_task`` re-checks status and
        confirmed steps are never re-executed.
        """
        from app.modules.platform.services.jobs import JobService

        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        status = TaskStatus(task.status)
        if status in (TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.EXECUTING):
            return task
        await AssistantTaskService.transition(session, task, TaskStatus.QUEUED)
        job = await JobService.create(
            session,
            tenant_id,
            kind=JOB_KIND_BY_LANE[TaskLane(task.lane)],
            actor_user_id=task.actor_user_id,
            correlation_id=str(task.id),
        )
        task.job_id = job.id
        await session.flush()
        return task

    @staticmethod
    async def resume_from_waiting(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        *,
        decision: dict[str, Any] | None = None,
    ) -> AssistantTask:
        """Approval/input arrived: un-park the waiting step and re-queue.

        The decision payload is recorded on the event (audit), not
        interpreted here — what approval means is Team B's contract.
        """
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        status = TaskStatus(task.status)
        if status not in (TaskStatus.WAITING_INPUT, TaskStatus.WAITING_APPROVAL):
            raise ValueError(f"task is {status.value}, not waiting")
        steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
        for step in steps:
            if StepStatus(step.status) in (
                StepStatus.WAITING_INPUT,
                StepStatus.WAITING_APPROVAL,
            ):
                AssistantTaskService._set_step(step, StepStatus.PENDING)
        task.waiting = None
        await AssistantTaskService.transition(session, task, TaskStatus.QUEUED)
        task.version += 1
        await AssistantTaskService._emit(
            session, task, "task.resumed", payload={"decision": decision or {}}
        )
        await session.flush()
        # Enqueue a fresh job for the resumed work (transition already done,
        # so go through the job creation half of enqueue()).
        from app.modules.platform.services.jobs import JobService

        job = await JobService.create(
            session,
            tenant_id,
            kind=JOB_KIND_BY_LANE[TaskLane(task.lane)],
            actor_user_id=task.actor_user_id,
            correlation_id=str(task.id),
        )
        task.job_id = job.id
        await session.flush()
        return task

    # ------------------------------------------------- approval waiting --
    @staticmethod
    async def park_waiting_approval(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        *,
        waiting: dict[str, Any],
    ) -> AssistantTask:
        """Enter WAITING_APPROVAL for one parked plan-approval request.

        ``waiting`` must carry ``request_id`` (the approval request the
        task is parked on); it is stored verbatim for the UI and is the
        identity every exit checks, so a decision for a different
        request can never release this task. Idempotent for the same
        request (re-parking returns the task unchanged); a different
        request while already waiting is a conflict, never a swap.
        Legal entry states are the state machine's: PLANNING / RUNNING /
        EXECUTING. A QUEUED/CREATED task has not reached its approval
        step yet and a terminal task never parks -- both raise, and the
        caller's transaction (which also parked the request) rolls back.
        """
        request_id = waiting.get("request_id")
        if not request_id:
            raise ValueError("waiting payload must carry request_id")
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        status = TaskStatus(task.status)
        if status is TaskStatus.WAITING_APPROVAL:
            current = task.waiting or {}
            if current.get("request_id") == request_id:
                return task  # same request: already parked, no duplicate event
            # Supersede (Phase 11): re-preparing the same intent slot
            # superseded the parked plan; the task never left
            # WAITING_APPROVAL, only the decision target moves to the
            # live successor. The superseded request can no longer be
            # decided (its plan is SUPERSEDED), so no approval can land
            # on stale operands through the old card.
            if waiting.get("supersedes_plan_id") and waiting.get(
                "supersedes_plan_id"
            ) == current.get("plan_id"):
                task.waiting = dict(waiting)
                task.version += 1
                await AssistantTaskService._emit(
                    session,
                    task,
                    "task.waiting_approval",
                    from_status=status,
                    to_status=status,
                    payload={"waiting": task.waiting},
                )
                await session.flush()
                return task
            raise ValueError("task is already waiting on a different approval request")
        if status not in (TaskStatus.PLANNING, TaskStatus.RUNNING, TaskStatus.EXECUTING):
            raise ValueError(f"task is {status.value}, cannot wait for approval")
        step_key = waiting.get("step_key")
        if step_key:
            steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
            for step in steps:
                if step.step_key == step_key and StepStatus(step.status) is StepStatus.RUNNING:
                    AssistantTaskService._set_step(step, StepStatus.WAITING_APPROVAL)
        await AssistantTaskService.transition(
            session, task, TaskStatus.WAITING_APPROVAL, waiting=dict(waiting)
        )
        return task

    @staticmethod
    async def exit_waiting_approval(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        *,
        outcome: str,
        decision: dict[str, Any],
    ) -> AssistantTask:
        """Leave WAITING_APPROVAL on a recorded decision (Phase 7A).

        ``outcome`` is ``approved`` | ``rejected`` | ``expired`` and
        ``decision`` must carry the ``request_id`` it decides; it is
        stored on ``result.approval_decision`` as the audit record and
        the idempotency key: replaying the same outcome for the same
        request returns the task unchanged (a decide replay must not
        transition or enqueue twice), a different outcome/request
        raises.

        - approved -> QUEUED, waiting step back to PENDING. No job is
          enqueued: no assistant-task executor handler is registered
          yet, and enqueueing would only manufacture a failing job.
          The executor phase registers the handler and sweeps QUEUED
          tasks carrying an approved decision.
        - rejected -> CANCELLING -> CANCELLED, open steps cancelled.
          The rejected plan never executes and the task does not
          resume; a new attempt is a new task/plan.
        - expired -> EXPIRED (from WAITING_APPROVAL, or from QUEUED
          when an approved-but-unused approval lapses), open steps
          cancelled. Re-prepare is a fresh plan, never an extension.
        """
        if outcome not in ("approved", "rejected", "expired"):
            raise ValueError(f"unknown approval outcome {outcome!r}")
        request_id = decision.get("request_id")
        if not request_id:
            raise ValueError("decision payload must carry request_id")
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        recorded = (task.result or {}).get("approval_decision") or {}
        if recorded.get("request_id") == request_id and recorded.get("outcome") == outcome:
            return task  # idempotent replay: already exited on this decision
        status = TaskStatus(task.status)
        waiting_request = (task.waiting or {}).get("request_id")
        if status is TaskStatus.WAITING_APPROVAL:
            if waiting_request != request_id:
                raise ValueError("task is waiting on a different approval request")
        elif not (
            outcome == "expired"
            and status is TaskStatus.QUEUED
            and recorded.get("request_id") == request_id
            and recorded.get("outcome") == "approved"
        ):
            raise ValueError(f"task is {status.value}, not waiting on this approval")
        task.result = {**(task.result or {}), "approval_decision": dict(decision)}
        if outcome == "approved":
            steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
            for step in steps:
                if StepStatus(step.status) is StepStatus.WAITING_APPROVAL:
                    AssistantTaskService._set_step(step, StepStatus.PENDING)
            task.waiting = None
            await AssistantTaskService.transition(session, task, TaskStatus.QUEUED)
        elif outcome == "rejected":
            await AssistantTaskService.transition(
                session, task, TaskStatus.CANCELLING, error="plan approval rejected"
            )
            await AssistantTaskService._cancel_open_steps(session, task)
            await AssistantTaskService.transition(session, task, TaskStatus.CANCELLED)
        else:  # expired
            await AssistantTaskService._cancel_open_steps(session, task)
            await AssistantTaskService.transition(
                session, task, TaskStatus.EXPIRED, error="plan approval expired"
            )
        task.version += 1
        await AssistantTaskService._emit(
            session, task, "task.approval_decided", payload={"decision": dict(decision)}
        )
        await session.flush()
        return task

    @staticmethod
    async def request_cancel(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> AssistantTask:
        """Cancel: queued/waiting/paused tasks cancel immediately; a running
        task moves to ``cancelling`` and the next advance finalises it
        without running another step. Confirmed steps stay confirmed —
        compensation, if any, is the caller's explicit plan, never implicit."""
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        status = TaskStatus(task.status)
        if status in TERMINAL_TASK_STATUSES:
            return task
        await AssistantTaskService.transition(session, task, TaskStatus.CANCELLING)
        if status not in (TaskStatus.RUNNING, TaskStatus.EXECUTING, TaskStatus.VERIFYING):
            await AssistantTaskService._cancel_open_steps(session, task)
            await AssistantTaskService.transition(session, task, TaskStatus.CANCELLED)
        return task

    @staticmethod
    async def expire_if_due(
        session: AsyncSession, task: AssistantTask, *, now: datetime | None = None
    ) -> bool:
        if task.expires_at is None or TaskStatus(task.status) in TERMINAL_TASK_STATUSES:
            return False
        if TaskStatus(task.status) in (TaskStatus.VERIFYING, TaskStatus.CANCELLING):
            # An unproven (UNKNOWN) effect is never expired away: the
            # probe/escalation path owns it, whatever the clock says.
            return False
        if (now or datetime.now(UTC)) < task.expires_at:
            return False
        await AssistantTaskService._cancel_open_steps(session, task)
        await AssistantTaskService.transition(
            session, task, TaskStatus.EXPIRED, error="task expired"
        )
        return True

    # ------------------------------------------------------------ advance --
    @staticmethod
    async def advance_task(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID,
        executor: StepExecutor,
        *,
        verifier: TaskVerifier | None = None,
        retry_failed: bool = False,
    ) -> AdvanceOutcome:
        """Advance exactly one step (or the verify phase). See module docs.

        Resume semantics: confirmed/skipped prefix is skipped, an
        unconfirmed ``running`` step is reset and re-run under the same
        idempotency key, a ``failed`` step blocks resume unless
        ``retry_failed`` is explicit, and a checkpoint gap raises.
        """
        task = await AssistantTaskService.get_task(session, tenant_id, task_id)
        status = TaskStatus(task.status)
        if status in TERMINAL_TASK_STATUSES:
            return AdvanceOutcome(status, None, needs_next_job=False)
        if await AssistantTaskService.expire_if_due(session, task):
            return AdvanceOutcome(TaskStatus.EXPIRED, None, needs_next_job=False)
        if status == TaskStatus.CANCELLING:
            await AssistantTaskService._cancel_open_steps(session, task)
            await AssistantTaskService.transition(session, task, TaskStatus.CANCELLED)
            return AdvanceOutcome(TaskStatus.CANCELLED, None, needs_next_job=False)
        if status in (TaskStatus.WAITING_INPUT, TaskStatus.WAITING_APPROVAL, TaskStatus.PAUSED):
            return AdvanceOutcome(status, None, needs_next_job=False)
        if status == TaskStatus.QUEUED:
            await AssistantTaskService.transition(session, task, TaskStatus.RUNNING)
        elif status == TaskStatus.VERIFYING:
            pass  # crashed mid-verify; _verify below re-runs verification only
        elif status in (TaskStatus.CREATED, TaskStatus.PLANNING):
            raise ValueError(f"task is {status.value}; enqueue it before advancing")

        steps = await AssistantTaskService.list_steps(session, tenant_id, task_id)
        index = resume_index([StepStatus(step.status) for step in steps])

        if index is None:
            return await AssistantTaskService._verify(session, task, steps, verifier)

        step = steps[index]
        step_status = StepStatus(step.status)
        if step_status == StepStatus.FAILED and not retry_failed:
            # Preserve confirmed work; never silently re-run a failed effect.
            target = (
                TaskStatus.PARTIALLY_COMPLETED
                if any(StepStatus(s.status) == StepStatus.CONFIRMED for s in steps)
                else TaskStatus.FAILED
            )
            await AssistantTaskService.transition(
                session, task, target, error=step.last_error or "step failed"
            )
            return AdvanceOutcome(target, step.step_key, needs_next_job=False)
        if step_status in (StepStatus.RUNNING, StepStatus.FAILED):
            # Unconfirmed crash remnant (or explicit retry): reset, same key.
            AssistantTaskService._set_step(step, StepStatus.PENDING)
        elif step_status in (StepStatus.WAITING_INPUT, StepStatus.WAITING_APPROVAL):
            AssistantTaskService._set_step(step, StepStatus.PENDING)

        if TaskStatus(task.status) == TaskStatus.RUNNING:
            await AssistantTaskService.transition(session, task, TaskStatus.EXECUTING)
        AssistantTaskService._set_step(step, StepStatus.RUNNING)
        step.attempts += 1
        step.started_at = datetime.now(UTC)
        await session.flush()

        try:
            output = await executor(session, task, step)
        except StepWaitingApproval as exc:
            AssistantTaskService._set_step(step, StepStatus.WAITING_APPROVAL)
            await AssistantTaskService.transition(
                session, task, TaskStatus.WAITING_APPROVAL, waiting=exc.waiting
            )
            return AdvanceOutcome(TaskStatus.WAITING_APPROVAL, step.step_key, needs_next_job=False)
        except StepWaitingInput as exc:
            AssistantTaskService._set_step(step, StepStatus.WAITING_INPUT)
            await AssistantTaskService.transition(
                session, task, TaskStatus.WAITING_INPUT, waiting=exc.waiting
            )
            return AdvanceOutcome(TaskStatus.WAITING_INPUT, step.step_key, needs_next_job=False)
        except StepOutcomeDeferred as exc:
            # Gate closed after enqueue: park honestly, do not fail.
            AssistantTaskService._set_step(step, StepStatus.PENDING)
            # VERIFYING (an UNKNOWN probe claim) has no QUEUED edge and
            # must stay VERIFYING; EXECUTING/RUNNING park in QUEUED.
            if TaskStatus(task.status) not in (TaskStatus.QUEUED, TaskStatus.VERIFYING):
                await AssistantTaskService.transition(session, task, TaskStatus.QUEUED)
            task.version += 1
            await AssistantTaskService._emit(
                session,
                task,
                "task.execution_deferred",
                step_key=step.step_key,
                payload={"reason": exc.reason},
            )
            await session.flush()
            return AdvanceOutcome(TaskStatus(task.status), step.step_key, needs_next_job=False)
        except StepOutcomeUnknown as exc:
            # Unproven effect: step stays RUNNING/unconfirmed, task
            # verifies. A probe job re-claims and the executor probes
            # before any retry; escalated UNKNOWN queues nothing.
            if TaskStatus(task.status) is not TaskStatus.VERIFYING:
                await AssistantTaskService.transition(session, task, TaskStatus.VERIFYING)
            task.version += 1
            await AssistantTaskService._emit(
                session,
                task,
                "task.outcome_unknown",
                step_key=step.step_key,
                payload={
                    "execution_record_id": exc.record_id,
                    "retry_probe": exc.retry_probe,
                },
            )
            await session.flush()
            return AdvanceOutcome(
                TaskStatus.VERIFYING, step.step_key, needs_next_job=exc.retry_probe
            )
        except Exception as exc:  # noqa: BLE001 — recorded on step+task, then parked
            AssistantTaskService._set_step(step, StepStatus.FAILED)
            step.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            await AssistantTaskService._refresh_progress(session, task)
            target = (
                TaskStatus.PARTIALLY_COMPLETED
                if any(StepStatus(s.status) == StepStatus.CONFIRMED for s in steps)
                else TaskStatus.FAILED
            )
            await AssistantTaskService.transition(session, task, target, error=step.last_error)
            return AdvanceOutcome(target, step.step_key, needs_next_job=False)

        # Checkpoint: the executor returned a verified effect. Confirming is
        # the point of no re-run for this step.
        AssistantTaskService._set_step(step, StepStatus.CONFIRMED)
        step.output = output or {}
        step.confirmed_at = datetime.now(UTC)
        step.last_error = None
        await AssistantTaskService._refresh_progress(session, task)
        task.version += 1
        await AssistantTaskService._emit(
            session,
            task,
            "task.step_confirmed",
            step_key=step.step_key,
            payload={"progress": task.progress},
        )
        await session.flush()

        remaining = resume_index([StepStatus(s.status) for s in steps])
        if remaining is None:
            return await AssistantTaskService._verify(session, task, steps, verifier)
        # Yield: back to queued so the next claim (possibly another worker,
        # possibly after a crash) resumes from this checkpoint.
        await AssistantTaskService.transition(session, task, TaskStatus.QUEUED)
        return AdvanceOutcome(TaskStatus.QUEUED, step.step_key, needs_next_job=True)

    @staticmethod
    async def _verify(
        session: AsyncSession,
        task: AssistantTask,
        steps: list[AssistantTaskStep],
        verifier: TaskVerifier | None,
    ) -> AdvanceOutcome:
        if TaskStatus(task.status) != TaskStatus.VERIFYING:
            await AssistantTaskService.transition(session, task, TaskStatus.VERIFYING)
        try:
            result = await verifier(session, task, steps) if verifier else None
        except StepOutcomeUnknown:
            # Unproven outcome: stay VERIFYING and probe on the next
            # claim -- never a false FAILED/PARTIALLY_COMPLETED.
            return AdvanceOutcome(TaskStatus.VERIFYING, None, needs_next_job=True)
        except StepOutcomeDeferred:
            return AdvanceOutcome(TaskStatus.VERIFYING, None, needs_next_job=False)
        except Exception as exc:  # noqa: BLE001 — verification failure is a task outcome
            error = f"{type(exc).__name__}: {exc}"[:2000]
            target = (
                TaskStatus.PARTIALLY_COMPLETED
                if any(StepStatus(s.status) == StepStatus.CONFIRMED for s in steps)
                else TaskStatus.FAILED
            )
            await AssistantTaskService.transition(session, task, target, error=error)
            return AdvanceOutcome(target, None, needs_next_job=False)
        task.progress = 100
        await AssistantTaskService.transition(
            session, task, TaskStatus.COMPLETED, result=result or {}
        )
        return AdvanceOutcome(TaskStatus.COMPLETED, None, needs_next_job=False)

    # ------------------------------------------------------------ helpers --
    @staticmethod
    def _set_step(step: AssistantTaskStep, target: StepStatus) -> None:
        assert_step_transition(StepStatus(step.status), target)
        step.status = target.value

    @staticmethod
    async def _cancel_open_steps(session: AsyncSession, task: AssistantTask) -> None:
        steps = await AssistantTaskService.list_steps(session, task.tenant_id, task.id)
        for step in steps:
            if StepStatus(step.status) in (
                StepStatus.PENDING,
                StepStatus.RUNNING,
                StepStatus.WAITING_INPUT,
                StepStatus.WAITING_APPROVAL,
                StepStatus.FAILED,
            ):
                AssistantTaskService._set_step(step, StepStatus.CANCELLED)
        await AssistantTaskService._refresh_progress(session, task)

    @staticmethod
    async def _refresh_progress(session: AsyncSession, task: AssistantTask) -> None:
        steps = await AssistantTaskService.list_steps(session, task.tenant_id, task.id)
        task.progress = progress_percent([StepStatus(s.status) for s in steps])
        await session.flush()

    @staticmethod
    async def _emit(
        session: AsyncSession,
        task: AssistantTask,
        event_type: str,
        *,
        from_status: TaskStatus | None = None,
        to_status: TaskStatus | None = None,
        step_key: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            AssistantTaskEvent(
                tenant_id=task.tenant_id,
                task_id=task.id,
                seq=task.version,
                event_type=event_type,
                from_status=from_status.value if from_status else None,
                to_status=to_status.value if to_status else None,
                step_key=step_key,
                payload=payload or {},
            )
        )
