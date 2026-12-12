"""Assistant task checkpoint layer (FIHRIST v2 Phase 2, Team C).

Durable tasks over the existing JobRunner: state machine, per-step
checkpoints, resume from the last confirmed step only, idempotent
submission, waiting approval/input, progress events, interactive/bulk
lanes. See ``service.py`` for the contract and ``README.md`` for the
interfaces Teams A/B consume.
"""

from app.modules.ai.tasks.service import (
    JOB_KIND_BY_LANE,
    AdvanceOutcome,
    AssistantTaskService,
    IdempotencyConflictError,
    StepExecutor,
    StepSpec,
    StepWaitingApproval,
    StepWaitingInput,
    TaskNotFoundError,
    TaskVerifier,
)
from app.modules.ai.tasks.states import (
    CheckpointGapError,
    IllegalTransitionError,
    StepStatus,
    TaskLane,
    TaskStatus,
)

__all__ = [
    "JOB_KIND_BY_LANE",
    "AdvanceOutcome",
    "AssistantTaskService",
    "CheckpointGapError",
    "IdempotencyConflictError",
    "IllegalTransitionError",
    "StepExecutor",
    "StepSpec",
    "StepStatus",
    "StepWaitingApproval",
    "StepWaitingInput",
    "TaskLane",
    "TaskNotFoundError",
    "TaskStatus",
    "TaskVerifier",
]
