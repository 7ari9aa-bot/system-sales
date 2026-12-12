"""Phase 2 integration seam: Plan (Team B) <-> assistant task (Team C).

One convention, enforced here instead of re-derived at every call site:

* ``Plan.task_id`` (a string, Team B) is ``str(AssistantTask.id)`` (a UUID,
  Team C). ``plan_task_id`` is the only sanctioned conversion, so a plan
  built for a task and the task row that executes it always name each
  other identically -- ``PlanStore.list_for_task`` and
  ``AssistantTask.plan_id`` agree by construction.
* ``link_plan_to_task`` refuses a cross-tenant or mismatched pair before
  touching the task service; the service itself stays tenant-filtered and
  rejects terminal tasks. Caller owns the transaction (repo convention).

Audit seam (Team A): ``ReadGateway(..., audit_hook=...)`` takes any
``Callable[[ReadAuditRecord], None]``; the default is a structured log
line and nothing persists read audits yet. When persistence lands it
plugs in there -- for a read inside a task, the hook is where a
``assistant_task_events`` row would be appended (the record already
carries capability/tenant/user/outcome/reasons/fingerprint/duration and
never argument values). Write-path audit failure must fail closed; the
L1 read hook failure is logged and the read proceeds (Team A contract).

Nothing here runs by default: the read flag defaults off, shadow
prepares and executes nothing, and assistant-task job handlers are not
registered in the worker entrypoint until an executor exists behind a
flag. This module is interface wiring only.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from .plan import Plan, PlanError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.ai.tasks.models import AssistantTask


def plan_task_id(task_id: uuid.UUID) -> str:
    """The ``Plan.task_id`` string for an assistant task id."""
    return str(task_id)


def task_id_from_plan(plan: Plan) -> uuid.UUID:
    """The assistant task a plan belongs to; a non-UUID task id is a bug
    in the caller that built the plan, refused loudly, never guessed."""
    try:
        return uuid.UUID(plan.task_id)
    except (ValueError, AttributeError) as exc:
        raise PlanError(f"plan task_id {plan.task_id!r} is not an assistant task UUID") from exc


def assert_plan_belongs_to_task(plan: Plan, *, tenant_id: uuid.UUID, task_id: uuid.UUID) -> None:
    """Tenant + task binding check before any linkage is persisted."""
    if plan.tenant_id != str(tenant_id):
        raise PlanError("plan belongs to a different tenant than the task")
    if task_id_from_plan(plan) != task_id:
        raise PlanError("plan was built for a different task")


async def link_plan_to_task(
    session: AsyncSession, *, tenant_id: uuid.UUID, task_id: uuid.UUID, plan: Plan
) -> AssistantTask:
    """Attach ``plan`` to its task (``AssistantTask.plan_id`` + event).

    The inverse direction needs no helper: ``create_task(plan_id=...)``
    already accepts the plan up front when the task is created for it.
    """
    assert_plan_belongs_to_task(plan, tenant_id=tenant_id, task_id=task_id)
    from app.modules.ai.tasks.service import AssistantTaskService

    return await AssistantTaskService.link_plan(
        session, tenant_id, task_id, uuid.UUID(plan.plan_id)
    )
