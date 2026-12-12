"""Assistant-task execution worker (FIHRIST v2 Phase 8, Team A).

Registers the ``assistant.task.*`` JobRunner handlers that advance an
approved task through the L3 settings executor core
(``kernel/executor_core.py``): QUEUED -> RUNNING -> EXECUTING ->
VERIFYING -> COMPLETED | PARTIALLY_COMPLETED | FAILED, with UNKNOWN
parking in VERIFYING and re-queueing a probe job (verify-before-retry;
the effect is never re-executed while unproven).

Registered ONLY behind the full gate: ``AI_V2_SETTINGS_EXECUTOR=on``
plus ``AI_V2_DECIDE_SURFACE=shadow`` and ``AI_V2_APPROVAL_RUNTIME=
shadow`` (the approval lifecycle the executor reads). Default off =
nothing registered, zero behaviour change. As a second lock the
handler itself no-ops when the executor flag is off/shadow or the
kill switch is engaged, so a job row that outlives a flag flip
executes nothing and leaves the task QUEUED (re-queue/sweep after
re-enabling is an operator action; the approval TTL still bounds it).

One claim advances one step (``advance_task`` checkpoint contract);
when the outcome needs another job (next step, or an UNKNOWN probe)
the follow-up job is created in the same transaction. The domain
write itself is Team B's registered ``settings.set_single`` executor;
with none registered the executor core refuses before submit.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

logger = logging.getLogger(__name__)


async def handle_assistant_task_execution(session: Any, job: Any) -> dict[str, Any]:
    """JobRunner handler: advance one approved assistant task one step."""
    from app.modules.ai.kernel.executor_core import ExecutorMode, executor_mode

    mode = executor_mode()
    if mode is not ExecutorMode.ON:
        # Flag-off/shadow/kill-switch no-op: touch nothing, execute
        # nothing, leave the task exactly as queued.
        logger.info(
            "workers.settings_executor noop mode=%s job=%s", mode.value, getattr(job, "id", None)
        )
        return {"executed": False, "reason": f"executor_{mode.value}"}

    from app.modules.ai.kernel.approval_runtime import (
        ApprovalRuntimeMode,
        approval_runtime_mode,
    )
    from app.modules.ai.kernel.decide_surface import (
        DecideSurfaceMode,
        capability_permission,
        decide_surface_mode,
    )
    from app.modules.ai.kernel.executor_core import make_step_executor, make_task_verifier
    from app.modules.ai.tasks.service import (
        JOB_KIND_BY_LANE,
        AssistantTaskService,
    )
    from app.modules.ai.tasks.states import TaskLane

    if (
        decide_surface_mode() is not DecideSurfaceMode.SHADOW
        or approval_runtime_mode() is not ApprovalRuntimeMode.SHADOW
    ):
        logger.info("workers.settings_executor noop approval_surface_off job=%s", job.id)
        return {"executed": False, "reason": "approval_surface_off"}

    from app.modules.ai.kernel.approval_runtime import build_db_approval_runtime

    runtime = build_db_approval_runtime(session, capability_permission, lambda _cap: None)
    task_id = uuid.UUID(job.correlation_id)
    outcome = await AssistantTaskService.advance_task(
        session,
        job.tenant_id,
        task_id,
        make_step_executor(runtime, mode=mode),
        verifier=make_task_verifier(runtime),
    )
    task = await AssistantTaskService.get_task(session, job.tenant_id, task_id)
    job.progress = task.progress
    if outcome.needs_next_job:
        from app.modules.platform.services.jobs import JobService

        next_job = await JobService.create(
            session,
            job.tenant_id,
            kind=JOB_KIND_BY_LANE[TaskLane(task.lane)],
            actor_user_id=task.actor_user_id,
            correlation_id=str(task.id),
        )
        task.job_id = next_job.id
        await session.flush()
    return {
        "task_id": str(task_id),
        "task_status": outcome.task_status.value,
        "step_key": outcome.step_key,
        "executed": outcome.task_status.value == "completed",
    }


def register_settings_executor_worker(
    *,
    executor_raw: str | None = None,
    decide_raw: str | None = None,
    runtime_raw: str | None = None,
) -> bool:
    """Register both lane handlers iff the full gate is on.

    ``*_raw`` are for tests; production resolves from settings (kill
    switch included). Returns whether it registered. Idempotent:
    re-registering overwrites the same handlers.
    """
    from app.modules.ai.kernel.approval_runtime import (
        ApprovalRuntimeMode,
        approval_runtime_mode,
    )
    from app.modules.ai.kernel.decide_surface import DecideSurfaceMode, decide_surface_mode
    from app.modules.ai.kernel.executor_core import ExecutorMode, executor_mode

    if executor_mode(executor_raw) is not ExecutorMode.ON:
        return False
    if decide_surface_mode(decide_raw) is not DecideSurfaceMode.SHADOW:
        return False
    if approval_runtime_mode(runtime_raw) is not ApprovalRuntimeMode.SHADOW:
        return False
    from app.modules.ai.tasks.service import JOB_KIND_BY_LANE
    from app.workers.job_runner import register_job_handler

    for kind in JOB_KIND_BY_LANE.values():
        register_job_handler(kind)(handle_assistant_task_execution)
    logger.info("workers.settings_executor registered (settings.set_single L3 only)")
    return True
