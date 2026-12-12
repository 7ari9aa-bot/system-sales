"""JobRunner adapter for assistant tasks (FIHRIST v2 Phase 2, Team C).

Interface, not wiring: the worker entrypoint imports
``register_assistant_task_handlers`` once an executor exists (Team B's
plan executor). Until then no handler is registered and an
``assistant.task.*`` job fails loudly in the runner instead of sitting
queued — the same contract as every other job kind.

One claim advances one step. When the outcome needs another job, the
handler enqueues it (same lane kind) before returning, so the checkpoint
and the next job commit in the same transaction: a crash cannot strand a
queued task with no job, and cannot run a confirmed step twice.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.tasks.service import (
    JOB_KIND_BY_LANE,
    AssistantTaskService,
    StepExecutor,
    TaskVerifier,
)
from app.modules.ai.tasks.states import TaskLane


def register_assistant_task_handlers(
    executor: StepExecutor, *, verifier: TaskVerifier | None = None
) -> None:
    """Register both lane kinds with the existing JobRunner registry."""
    from app.workers.job_runner import register_job_handler

    async def _advance(session: AsyncSession, job: Any) -> dict[str, Any]:
        task_id = uuid.UUID(job.correlation_id)
        outcome = await AssistantTaskService.advance_task(
            session, job.tenant_id, task_id, executor, verifier=verifier
        )
        job.progress = (
            await AssistantTaskService.get_task(session, job.tenant_id, task_id)
        ).progress
        if outcome.needs_next_job:
            # Task is back to QUEUED; enqueue() would no-op on a queued
            # task, so create the follow-up job directly and link it.
            from app.modules.platform.services.jobs import JobService

            task = await AssistantTaskService.get_task(session, job.tenant_id, task_id)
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
        }

    for kind in JOB_KIND_BY_LANE.values():
        register_job_handler(kind)(_advance)
