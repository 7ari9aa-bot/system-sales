"""Assistant task / step state machines — pure, dependency-free, fail-closed.

FIHRIST v2 Phase 2 (Team C): the thin task checkpoint layer. This module is
the single source of truth for which transitions are legal; the service
layer refuses anything not listed here, and the database CHECK constraints
in the migration mirror these vocabularies so a stray writer cannot invent
a status either.

Resume rule (the checkpoint invariant): steps confirm strictly in ``seq``
order. A confirmed step is terminal and is NEVER re-executed. Resume starts
at the first step that is not confirmed/skipped; a step found ``running``
but unconfirmed after a crash is reset to ``pending`` and re-run with the
SAME idempotency key, so its effect cannot duplicate. A confirmed step
found after an unconfirmed one is an invariant violation (checkpoint gap)
and resume refuses rather than guessing.
"""

from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    CREATED = "created"
    PLANNING = "planning"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_INPUT = "waiting_input"
    WAITING_APPROVAL = "waiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_INPUT = "waiting_input"
    WAITING_APPROVAL = "waiting_approval"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class TaskLane(StrEnum):
    """Resource isolation: interactive work never queues behind bulk work.

    The lane is stamped on the task and selects the JobRunner kind, so the
    worker pools can be split per lane without a schema change.
    """

    INTERACTIVE = "interactive"
    BULK = "bulk"


TERMINAL_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {
        TaskStatus.COMPLETED,
        TaskStatus.PARTIALLY_COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
        TaskStatus.EXPIRED,
    }
)

WAITING_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.WAITING_INPUT, TaskStatus.WAITING_APPROVAL}
)

# Legal task transitions. Anything absent is rejected — including every
# transition out of a terminal state (a completed task cannot "resume";
# a new task is created instead, which keeps the audit trail honest).
TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.CREATED: frozenset(
        {TaskStatus.PLANNING, TaskStatus.QUEUED, TaskStatus.CANCELLING, TaskStatus.EXPIRED}
    ),
    TaskStatus.PLANNING: frozenset(
        {
            TaskStatus.QUEUED,
            TaskStatus.WAITING_INPUT,
            TaskStatus.WAITING_APPROVAL,
            TaskStatus.FAILED,
            TaskStatus.PAUSED,
            TaskStatus.CANCELLING,
            TaskStatus.EXPIRED,
        }
    ),
    TaskStatus.QUEUED: frozenset(
        {TaskStatus.RUNNING, TaskStatus.PAUSED, TaskStatus.CANCELLING, TaskStatus.EXPIRED}
    ),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.EXECUTING,
            TaskStatus.VERIFYING,
            TaskStatus.WAITING_INPUT,
            TaskStatus.WAITING_APPROVAL,
            TaskStatus.QUEUED,  # yielded between steps / re-queued for next claim
            TaskStatus.PAUSED,
            TaskStatus.CANCELLING,
            TaskStatus.FAILED,
            TaskStatus.PARTIALLY_COMPLETED,
            TaskStatus.EXPIRED,
        }
    ),
    TaskStatus.EXECUTING: frozenset(
        {
            TaskStatus.RUNNING,
            TaskStatus.VERIFYING,
            TaskStatus.WAITING_INPUT,
            TaskStatus.WAITING_APPROVAL,
            TaskStatus.QUEUED,
            TaskStatus.PAUSED,
            TaskStatus.CANCELLING,
            TaskStatus.FAILED,
            TaskStatus.PARTIALLY_COMPLETED,
            TaskStatus.EXPIRED,
        }
    ),
    TaskStatus.WAITING_INPUT: frozenset(
        {TaskStatus.QUEUED, TaskStatus.PAUSED, TaskStatus.CANCELLING, TaskStatus.EXPIRED}
    ),
    TaskStatus.WAITING_APPROVAL: frozenset(
        {TaskStatus.QUEUED, TaskStatus.PAUSED, TaskStatus.CANCELLING, TaskStatus.EXPIRED}
    ),
    TaskStatus.VERIFYING: frozenset(
        {
            TaskStatus.COMPLETED,
            TaskStatus.PARTIALLY_COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.WAITING_INPUT,
            TaskStatus.CANCELLING,
            TaskStatus.EXPIRED,
        }
    ),
    TaskStatus.PAUSED: frozenset({TaskStatus.QUEUED, TaskStatus.CANCELLING, TaskStatus.EXPIRED}),
    TaskStatus.CANCELLING: frozenset({TaskStatus.CANCELLED, TaskStatus.FAILED}),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.PARTIALLY_COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
    TaskStatus.EXPIRED: frozenset(),
}

STEP_TRANSITIONS: dict[StepStatus, frozenset[StepStatus]] = {
    StepStatus.PENDING: frozenset({StepStatus.RUNNING, StepStatus.SKIPPED, StepStatus.CANCELLED}),
    StepStatus.RUNNING: frozenset(
        {
            StepStatus.CONFIRMED,
            StepStatus.FAILED,
            StepStatus.WAITING_INPUT,
            StepStatus.WAITING_APPROVAL,
            # Crash before confirm: the effect is unproven, so the step is
            # reset and re-run under its stable idempotency key.
            StepStatus.PENDING,
            StepStatus.CANCELLED,
        }
    ),
    StepStatus.WAITING_INPUT: frozenset(
        {StepStatus.PENDING, StepStatus.CANCELLED, StepStatus.FAILED}
    ),
    StepStatus.WAITING_APPROVAL: frozenset(
        {StepStatus.PENDING, StepStatus.CANCELLED, StepStatus.FAILED}
    ),
    # Explicit retry only; a failed step never silently re-runs on resume.
    StepStatus.FAILED: frozenset({StepStatus.PENDING, StepStatus.CANCELLED}),
    StepStatus.CONFIRMED: frozenset(),
    StepStatus.SKIPPED: frozenset(),
    StepStatus.CANCELLED: frozenset(),
}

# Steps that count as "done" for the contiguous checkpoint prefix.
_DONE_STEP_STATUSES: frozenset[StepStatus] = frozenset({StepStatus.CONFIRMED, StepStatus.SKIPPED})


class IllegalTransitionError(ValueError):
    """A state transition the machine does not allow. Always a bug or abuse."""


class CheckpointGapError(ValueError):
    """A confirmed step exists after an unconfirmed one — refuse to resume."""


def assert_task_transition(current: TaskStatus, target: TaskStatus) -> None:
    if target not in TASK_TRANSITIONS[current]:
        raise IllegalTransitionError(f"illegal task transition {current.value} -> {target.value}")


def assert_step_transition(current: StepStatus, target: StepStatus) -> None:
    if target not in STEP_TRANSITIONS[current]:
        raise IllegalTransitionError(f"illegal step transition {current.value} -> {target.value}")


def resume_index(statuses: list[StepStatus]) -> int | None:
    """Index of the first step to (re)run, or None when every step is done.

    ``statuses`` must be in ``seq`` order. Only the contiguous
    confirmed/skipped prefix is skipped — resume never jumps over an
    unconfirmed step, and a done step after an undone one raises
    :class:`CheckpointGapError` instead of being silently trusted.
    """
    index: int | None = None
    for position, status in enumerate(statuses):
        if status in _DONE_STEP_STATUSES:
            if index is not None:
                raise CheckpointGapError(
                    f"step at position {position} is {status.value} but an "
                    f"earlier step at position {index} is unconfirmed"
                )
            continue
        if index is None:
            index = position
    return index


def progress_percent(statuses: list[StepStatus]) -> int:
    """Confirmed/skipped share of all steps, 0-100. No steps = 0, not 100:
    an empty task has not done anything yet."""
    if not statuses:
        return 0
    done = sum(1 for status in statuses if status in _DONE_STEP_STATUSES)
    return done * 100 // len(statuses)
