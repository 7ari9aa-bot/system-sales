"""Durable assistant-task row for a prepared plan (FIHRIST v2 Phase 11, Team C).

Phase 10's caller stamped ``plan.task_id`` with the assistant run UUID and
created no task row, so an approved L3 settings plan hit ``task_missing``
in decide and queued no execution. This module is the missing wiring --
and only that wiring:

* One task per plan *intent slot*, not per attempt. The slot id is a
  deterministic UUIDv5 over server-injected identity (tenant, workspace,
  run, tool, entity key) -- exactly the scope the preparers already
  dedupe/supersede within (same task+step). A deduped re-prepare returns
  the same plan and create-or-get returns its one task; a changed
  re-prepare supersedes the prior plan and relinks the same task; a
  different entity/tool/run is a different task. Task creation is keyed
  by tenant + the plan's idempotency key, in the caller's transaction
  (the runner's savepoint), so plan + task + approval park commit or
  roll back together -- no orphan task, no plan without its task.
* L3 (``settings.set_single``): CREATED -> PLANNING with one step; the
  caller then parks the approval request and the task moves to
  WAITING_APPROVAL (step WAITING_APPROVAL) in the same transaction.
  Approve exits to QUEUED and the existing dual-flag executor gate --
  untouched here -- decides whether a job is queued. Shadow prepare
  creates the task and queues nothing; a shadow-era approval never
  becomes executable by flipping flags (no sweep exists here, and the
  worker refuses a plan with no live execution record).
* L2 drafts: a *review* task only -- WAITING_INPUT, step WAITING_INPUT,
  ``review_only`` stamped, no approval request, no job, never QUEUED,
  never claimable. Review/dismiss semantics belong to the draft-review
  surface (Teams A/B); this row only makes the draft durable and
  findable. Dismiss/expiry end it CANCELLED/EXPIRED, never COMPLETED.
* Era is stamped (``era: shadow_prepare``) and never upgraded. Titles
  and events carry capability/ids/hash only, never operands. Task
  expiry equals plan expiry (one clock). Legacy plans with no task row
  still report ``task_missing`` at decide -- nothing here fabricates a
  task at decide time.

Identity is server-injected only (CallerContext + turn binding); the
entity key is read from the already-validated tool arguments by the
caller, never from model-supplied scope fields. Caller owns the
transaction, as everywhere in the kernel.
"""

from __future__ import annotations

import uuid
from typing import Any

from .contract import RiskLevel
from .plan import Plan, PlanError

#: UUIDv5 namespace for plan-intent slot ids (stable forever; changing it
#: would orphan every stamped plan.task_id).
_SLOT_NAMESPACE = uuid.UUID("6f1a2b3c-4d5e-4f60-8a7b-9c0d1e2f3a4b")

ERA_SHADOW_PREPARE = "shadow_prepare"


def plan_slot_task_id(
    *,
    tenant_id: str,
    workspace_id: str | None,
    run_id: str,
    tool_name: str,
    entity_key: str,
) -> str:
    """The durable task id for one prepare intent slot.

    Deterministic per (tenant, workspace, run, tool, entity): retries
    and dedupes of the same intent land on the same task; a different
    entity or tool in the same run gets its own task (one task carries
    one linked plan and one waiting request, by model design).
    """
    raw = "\x00".join((tenant_id, workspace_id or "", run_id, tool_name, entity_key))
    return str(uuid.uuid5(_SLOT_NAMESPACE, raw))


def _title(plan: Plan) -> str:
    # Capability + state only: no operands, no merchant strings (S1-18).
    if plan.risk is RiskLevel.L2_DRAFT:
        return f"{plan.capability} draft review"
    return f"{plan.capability} plan approval"


async def ensure_plan_task(
    session: Any,
    ctx: Any,
    plan: Plan,
    *,
    channel: str,
    run_id: str,
    entity_key: str,
) -> Any:
    """Create-or-get the durable task (+ its one step) for ``plan``.

    Returns the task in PLANNING (L3, ready to park) or WAITING_INPUT
    (L2 review). Idempotent: the same plan again changes nothing and
    emits no duplicate event; a superseding plan relinks the task,
    rebinds the step, and moves expiry to the live plan's clock.
    Refuses (fail-closed, caller's transaction rolls back) on scope
    mismatch, a terminal/queued task (an approved or finished intent
    is never stolen by a re-prepare), or an idempotency conflict.
    """
    from app.modules.ai.tasks.service import AssistantTaskService, StepSpec
    from app.modules.ai.tasks.states import TERMINAL_TASK_STATUSES, StepStatus, TaskStatus

    if plan.tenant_id != ctx.tenant_id:
        raise PlanError("plan belongs to a different tenant than the caller")
    if not ctx.workspace_id or plan.workspace_id != ctx.workspace_id:
        raise PlanError("plan belongs to a different workspace than the caller")
    try:
        task_uuid = uuid.UUID(plan.task_id)
        tenant_uuid = uuid.UUID(plan.tenant_id)
        plan_uuid = uuid.UUID(plan.plan_id)
    except (ValueError, AttributeError) as exc:
        raise PlanError("plan task/tenant/plan id is not a UUID") from exc
    review_only = plan.risk is RiskLevel.L2_DRAFT
    # Stable slot identity: identical across dedupe and supersede, so the
    # create-or-get fingerprint never conflicts on a legitimate retry.
    slot_input = {
        "capability": plan.capability,
        "risk": plan.risk.value,
        "workspace_id": plan.workspace_id,
        "branch_id": ctx.branch_id,
        "channel": channel,
        "run_id": run_id,
        "entity_key": entity_key,
        "era": ERA_SHADOW_PREPARE,
        "review_only": review_only,
        "executed": False,
    }
    task, _created = await AssistantTaskService.create_task(
        session,
        tenant_uuid,
        kind=f"plan.{plan.capability}"[:63],
        title=_title(plan),
        # One task per plan intent: keyed by the plan idempotency key's
        # slot (task id), not by attempt. The plan key itself changes on
        # supersede; the slot does not.
        idempotency_key=f"plan-prepare:{plan.task_id}",
        actor_user_id=uuid.UUID(ctx.user_id) if ctx.user_id else None,
        plan_id=plan_uuid,
        input=slot_input,
        steps=[
            StepSpec(
                step_key=plan.step_id,
                capability=plan.capability,
                input={"plan_id": plan.plan_id, "changes_hash": plan.changes_hash},
            )
        ],
        expires_at=plan.expires_at,
        task_id=task_uuid,
    )
    # Scope re-check on the row we got back (create-or-get): a task whose
    # stamped workspace/capability differs is a conflict, never reused
    # across workspace. Tenant is enforced by the service query + RLS.
    stamped = task.input or {}
    if (
        stamped.get("workspace_id") != plan.workspace_id
        or stamped.get("capability") != plan.capability
    ):
        raise PlanError("existing task belongs to a different workspace/capability")
    status = TaskStatus(task.status)
    if (
        status
        in (
            TaskStatus.QUEUED,
            TaskStatus.RUNNING,
            TaskStatus.EXECUTING,
            TaskStatus.VERIFYING,
            TaskStatus.PAUSED,
            TaskStatus.CANCELLING,
        )
        or status in TERMINAL_TASK_STATUSES
    ):
        if task.plan_id == plan_uuid:
            return task  # replay of the same plan against its settled task
        raise PlanError(f"task is {status.value}; a new intent needs a new task")

    # Relink on supersede (no-op event-free when already linked).
    if task.plan_id != plan_uuid:
        task = await AssistantTaskService.link_plan(session, tenant_uuid, task_uuid, plan_uuid)
    task.title = _title(plan)
    task.expires_at = plan.expires_at
    task.result = {
        **(task.result or {}),
        "prepared_plan": {
            "plan_id": plan.plan_id,
            "changes_hash": plan.changes_hash,
            "capability": plan.capability,
            "risk": plan.risk.value,
            "era": ERA_SHADOW_PREPARE,
            "review_only": review_only,
            "executed": False,
        },
    }
    step_input = {"plan_id": plan.plan_id, "changes_hash": plan.changes_hash}

    if review_only:
        # L2 review task: waiting for the merchant to look, never for an
        # approval that does not exist, and never queued/claimable.
        if status is TaskStatus.CREATED:
            task = await AssistantTaskService.transition(session, task, TaskStatus.PLANNING)
            status = TaskStatus.PLANNING
        if status is TaskStatus.PLANNING:
            await AssistantTaskService.transition_step(
                session, tenant_uuid, task_uuid, plan.step_id, StepStatus.RUNNING
            )
            await AssistantTaskService.transition_step(
                session,
                tenant_uuid,
                task_uuid,
                plan.step_id,
                StepStatus.WAITING_INPUT,
                input=step_input,
            )
            task = await AssistantTaskService.transition(
                session,
                task,
                TaskStatus.WAITING_INPUT,
                waiting={
                    "kind": "plan_review",
                    "plan_id": plan.plan_id,
                    "changes_hash": plan.changes_hash,
                    "capability": plan.capability,
                    "risk": plan.risk.value,
                    "expires_at": plan.expires_at.isoformat(),
                    "review_only": True,
                    "executed": False,
                },
            )
        elif status is TaskStatus.WAITING_INPUT:
            # Dedupe preserves review state; supersede moves the review
            # target to the live head. Either way: same task, no reset
            # to unreviewed, no duplicate card row.
            waiting = dict(task.waiting or {})
            if waiting.get("plan_id") != plan.plan_id:
                task = await AssistantTaskService.update_waiting(
                    session,
                    task,
                    {
                        **waiting,
                        "plan_id": plan.plan_id,
                        "changes_hash": plan.changes_hash,
                        "expires_at": plan.expires_at.isoformat(),
                    },
                )
            await AssistantTaskService.transition_step(
                session,
                tenant_uuid,
                task_uuid,
                plan.step_id,
                StepStatus.WAITING_INPUT,
                input=step_input,
            )
        else:  # WAITING_APPROVAL on an L2 plan: never conflated, refuse.
            raise PlanError(f"task is {status.value}; L2 draft cannot wait for approval")
    else:
        if status is TaskStatus.CREATED:
            task = await AssistantTaskService.transition(session, task, TaskStatus.PLANNING)
            status = TaskStatus.PLANNING
        if status is TaskStatus.PLANNING:
            # Step stays PENDING until the approval park starts it; if
            # the approval surface is off the task honestly sits in
            # PLANNING with no request and no queue.
            await AssistantTaskService.transition_step(
                session,
                tenant_uuid,
                task_uuid,
                plan.step_id,
                StepStatus.PENDING,
                input=step_input,
            )
        elif status is TaskStatus.WAITING_APPROVAL:
            # Supersede/dedupe while parked: the caller re-parks (same
            # request = no-op; superseding request = target swap in
            # park_waiting_approval). Rebind the step to the live plan.
            await AssistantTaskService.transition_step(
                session,
                tenant_uuid,
                task_uuid,
                plan.step_id,
                StepStatus.WAITING_APPROVAL,
                input=step_input,
            )
        else:
            raise PlanError(f"task is {status.value}; cannot prepare a plan on it")
    await session.flush()
    return task


async def end_plan_review_task(
    session: Any,
    plan: Plan,
    *,
    outcome: str,
) -> str | None:
    """End the L2 review task for a dismissed/expired draft (Phase 11
    integration: draft-review surface x task row).

    Dismiss ends the task CANCELLED (nothing was done, nothing went
    wrong -- never COMPLETED/FAILED); expiry ends it EXPIRED. Open steps
    are cancelled, no job is created, and the task never passes through
    QUEUED. Review-mark deliberately does NOT call this: the task stays
    WAITING_INPUT until dismiss/expiry.

    Returns the terminal task status, or None for a legacy plan with no
    task row (prepared before the task wiring / surface-off era): the
    absence is reported, never fabricated away. Idempotent replay of
    the same outcome returns the stored terminal status with no new
    event. A task waiting on a *different* plan (supersede successor),
    a non-review task, or a WAITING_APPROVAL/claimable task refuses --
    dismissing a superseded draft must never end its successor's task,
    and L2 review is never conflated with L3 approval waiting. The
    caller owns the transaction, so a refusal rolls the dismiss back
    with it.
    """
    from app.modules.ai.tasks.service import AssistantTaskService, TaskNotFoundError
    from app.modules.ai.tasks.states import TERMINAL_TASK_STATUSES, StepStatus, TaskStatus

    if outcome not in ("dismissed", "expired"):
        raise PlanError(f"unknown draft-review outcome {outcome!r}")
    if plan.risk is not RiskLevel.L2_DRAFT:
        raise PlanError("only an L2 draft has a review task to end")
    try:
        tenant_uuid = uuid.UUID(plan.tenant_id)
        task_uuid = uuid.UUID(plan.task_id)
        plan_uuid = uuid.UUID(plan.plan_id)
    except (ValueError, AttributeError) as exc:
        raise PlanError("plan task/tenant/plan id is not a UUID") from exc
    try:
        task = await AssistantTaskService.get_task(session, tenant_uuid, task_uuid)
    except TaskNotFoundError:
        return None  # legacy plan: no row, honestly reported as absent
    status = TaskStatus(task.status)
    target = TaskStatus.CANCELLED if outcome == "dismissed" else TaskStatus.EXPIRED
    if status in TERMINAL_TASK_STATUSES:
        if status is target and task.plan_id == plan_uuid:
            return status.value  # idempotent replay, no duplicate event
        raise PlanError(f"task is {status.value}; cannot end it as {outcome}")
    waiting = task.waiting or {}
    stamped = task.input or {}
    if task.plan_id != plan_uuid or waiting.get("plan_id") not in (None, plan.plan_id):
        raise PlanError("task is waiting on a different plan; refusing to end it")
    if waiting.get("kind") not in (None, "plan_review") or stamped.get("review_only") is not True:
        raise PlanError("task is not an L2 review task; refusing to end it")
    if status not in (
        TaskStatus.CREATED,
        TaskStatus.PLANNING,
        TaskStatus.WAITING_INPUT,
        TaskStatus.PAUSED,
    ):
        raise PlanError(f"task is {status.value}; L2 review task cannot end from there")
    result = {
        **(task.result or {}),
        "draft_review": {
            "outcome": outcome,
            "plan_id": plan.plan_id,
            "changes_hash": plan.changes_hash,
            "executed": False,
        },
    }
    steps = await AssistantTaskService.list_steps(session, tenant_uuid, task_uuid)
    for step in steps:
        if StepStatus(step.status) in (
            StepStatus.PENDING,
            StepStatus.RUNNING,
            StepStatus.WAITING_INPUT,
        ):
            await AssistantTaskService.transition_step(
                session, tenant_uuid, task_uuid, step.step_key, StepStatus.CANCELLED
            )
    if outcome == "dismissed":
        task = await AssistantTaskService.transition(
            session, task, TaskStatus.CANCELLING, result=result, error="draft dismissed"
        )
        task = await AssistantTaskService.transition(session, task, TaskStatus.CANCELLED)
    else:
        task = await AssistantTaskService.transition(
            session, task, TaskStatus.EXPIRED, result=result, error="draft expired"
        )
    await session.flush()
    return TaskStatus(task.status).value
