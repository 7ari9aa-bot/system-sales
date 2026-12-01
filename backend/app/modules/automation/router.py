"""AUTOMATION routes — versioned internal workflows + executions.

A workflow's definition is versioned (immutable snapshots) and each execution
pins the version it ran. Writes require ``settings:write`` (automation is
tenant configuration — no new permission codes are invented); reads use plain
``TenantCtxDep``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import write_audit_row  # §66
from app.core.idempotency import IfMatch, apply_etag  # §17
from app.modules.automation.models import (
    Workflow,
    WorkflowApproval,
    WorkflowExecution,
    WorkflowVersion,
)
from app.modules.automation.service import WorkflowService
from app.modules.identity.deps import TenantContext, TenantCtxDep, require_permission

router = APIRouter(prefix="/workflows", tags=["automation"])

WriteCtx = Annotated[TenantContext, Depends(require_permission("settings:write"))]

# §66: every mutation on this surface is a governance event, not a routine
# insert. Activating a workflow grants it the right to act on tenant data by
# itself (``execute_for_event`` fires on business events), and publishing a
# version decides what every future execution will run — so each of the four
# writes below leaves a row naming who did it, to what, from what to what.
# ``app.core.audit`` is a core capability, so this costs no cross-module edge.
AUDIT_CREATE = "workflow.created"
AUDIT_STATUS = "workflow.status_changed"
AUDIT_PUBLISH = "workflow.version_published"
AUDIT_RUN = "workflow.execution_run"
AUDIT_SCHEDULE = "workflow.schedule_changed"
AUDIT_RESOURCE_WORKFLOW = "workflow"
AUDIT_RESOURCE_EXECUTION = "workflow_execution"

# Query params are declared `Annotated[type, Query(...)] = <value>`, never
# `name: type = Query(...)` — see the parameter-declaration rule in
# app/modules/analytics/router.py and the full-app gate in
# tests/test_route_parameter_declarations.py.


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    trigger_event: str = Field(min_length=1, max_length=127)
    definition: dict
    description: str | None = None


class WorkflowStatusUpdate(BaseModel):
    status: str = Field(pattern="^(draft|active|paused|archived)$")


class WorkflowVersionCreate(BaseModel):
    definition: dict


class WorkflowScheduleUpdate(BaseModel):
    """The time trigger of one workflow.

    ``cron=None`` (or a blank string) clears the schedule and returns the
    workflow to event-driven only — the column is nullable precisely so "not
    scheduled" is a state, not an empty string nobody can tell from a typo.
    """

    cron: str | None = Field(default=None, max_length=64)
    enabled: bool = True


def _schedule_dict(workflow: Workflow) -> dict:
    """What the Schedules page shows: the expression, whether it fires, and the
    stored next/last run. The timezone is stated rather than implied because a
    cron expression has no timezone of its own."""
    return {
        "cron": workflow.schedule_cron,
        "enabled": workflow.schedule_enabled,
        "timezone": "UTC",
        "next_run_at": (
            workflow.schedule_next_run_at.isoformat() if workflow.schedule_next_run_at else None
        ),
        "last_run_at": (
            workflow.schedule_last_run_at.isoformat() if workflow.schedule_last_run_at else None
        ),
    }


def _workflow_dict(workflow: Workflow) -> dict:
    return {
        "id": str(workflow.id),
        "name": workflow.name,
        "description": workflow.description,
        "trigger_event": workflow.trigger_event,
        "status": workflow.status,
        "current_version": workflow.current_version,
        "version": workflow.version,  # §17 CAS token (mirrors the ETag)
        # Carried on the row so the Schedules page lists every schedule in one
        # read instead of a request per workflow.
        "schedule": _schedule_dict(workflow),
        "created_at": workflow.created_at.isoformat(),
        "updated_at": workflow.updated_at.isoformat(),
    }


def _execution_dict(execution: WorkflowExecution) -> dict:
    return {
        "id": str(execution.id),
        "workflow_id": str(execution.workflow_id),
        "workflow_version": execution.workflow_version,
        "status": execution.status,
        "trigger_event_type": execution.trigger_event_type,
        "trigger_event_id": (
            str(execution.trigger_event_id) if execution.trigger_event_id else None
        ),
        "correlation_id": execution.correlation_id,
        "result": execution.result,
        "error": execution.error,
        "started_at": execution.started_at.isoformat(),
        "finished_at": (execution.finished_at.isoformat() if execution.finished_at else None),
    }


@router.get("")
async def list_workflows(
    ctx: TenantCtxDep,
    status: Annotated[str | None, Query(pattern="^(draft|active|paused|archived)$")] = None,
):
    """List this tenant's workflows (optionally filtered by status)."""
    stmt = select(Workflow).where(Workflow.tenant_id == ctx.tenant_id)
    if status is not None:
        stmt = stmt.where(Workflow.status == status)
    rows = (
        (await ctx.session.execute(stmt.order_by(Workflow.created_at.desc()).limit(200)))
        .scalars()
        .all()
    )
    return [_workflow_dict(workflow) for workflow in rows]


@router.post("", status_code=201)
async def create_workflow(ctx: WriteCtx, body: WorkflowCreate):
    """Create a workflow (draft, version 1) with its first definition snapshot."""
    workflow = await WorkflowService.create(
        ctx.session,
        ctx.tenant_id,
        name=body.name,
        trigger_event=body.trigger_event,
        definition=body.definition,
    )
    if body.description is not None:
        workflow.description = body.description
        await ctx.session.flush()
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_CREATE,
        AUDIT_RESOURCE_WORKFLOW,
        str(workflow.id),
        after={
            "name": workflow.name,
            "trigger_event": workflow.trigger_event,
            "status": workflow.status,
            "current_version": workflow.current_version,
        },
    )
    return _workflow_dict(workflow)


@router.post("/executions/{execution_id}/run")
async def run_workflow_execution(ctx: WriteCtx, execution_id: uuid.UUID):
    """Run one existing execution against its pinned workflow version.

    Execution runs through the internal engine. Failures are recorded on the
    execution row and in ``workflow_failures`` — they are not surfaced as a 5xx.
    """
    execution = await WorkflowService.run_execution(ctx.session, ctx.tenant_id, execution_id)
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_RUN,
        AUDIT_RESOURCE_EXECUTION,
        str(execution.id),
        after={
            "workflow_id": str(execution.workflow_id),
            "workflow_version": execution.workflow_version,
            "status": execution.status,
            "error": execution.error,
        },
    )
    return _execution_dict(execution)


@router.get("/{workflow_id}")
async def get_workflow(ctx: TenantCtxDep, workflow_id: uuid.UUID, response: Response):
    """Fetch one workflow by id (§17: version in the body + strong ETag)."""
    workflow = await WorkflowService.get(ctx.session, ctx.tenant_id, workflow_id)
    apply_etag(response, workflow.version)
    return _workflow_dict(workflow)


@router.patch("/{workflow_id}/status")
async def update_workflow_status(
    ctx: WriteCtx,
    workflow_id: uuid.UUID,
    body: WorkflowStatusUpdate,
    response: Response,
    if_match: IfMatch = None,  # §17 optimistic concurrency; absent = unconditional
):
    """Change a workflow's lifecycle status (draft | active | paused | archived)."""
    # Read the current rung FIRST: §66 wants the transition, not just the
    # destination, and ``set_status`` overwrites the attribute in place. The
    # CAS inside set_status is what makes the read safe — a racing writer
    # loses on ``WHERE version``, it does not slip past this lookup.
    previous = await WorkflowService.get(ctx.session, ctx.tenant_id, workflow_id)
    before_status = previous.status
    workflow = await WorkflowService.set_status(
        ctx.session,
        ctx.tenant_id,
        workflow_id,
        body.status,
        expected_version=if_match,
    )
    await ctx.session.flush()
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_STATUS,
        AUDIT_RESOURCE_WORKFLOW,
        str(workflow.id),
        before={"status": before_status},
        after={
            "status": workflow.status,
            "current_version": workflow.current_version,
            "version": workflow.version,
        },
    )
    apply_etag(response, workflow.version)
    return _workflow_dict(workflow)


@router.post("/{workflow_id}/versions", status_code=201)
async def publish_workflow_version(
    ctx: WriteCtx,
    workflow_id: uuid.UUID,
    body: WorkflowVersionCreate,
    response: Response,
    if_match: IfMatch = None,  # §17: two publishers of one version cannot both win
):
    """Publish a new immutable definition snapshot (bumps current_version)."""
    version = await WorkflowService.publish_new_version(
        ctx.session,
        ctx.tenant_id,
        workflow_id,
        definition=body.definition,
        expected_version=if_match,
    )
    workflow = await WorkflowService.get(ctx.session, ctx.tenant_id, workflow_id)
    apply_etag(response, workflow.version)
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_PUBLISH,
        AUDIT_RESOURCE_WORKFLOW,
        str(workflow_id),
        after={
            "version": version.version,
            "current_version": workflow.current_version,
            "step_count": len(version.definition.get("steps", [])),
        },
    )
    return {"workflow_id": str(workflow_id), "version": version.version}


@router.get("/{workflow_id}/versions")
async def list_workflow_versions(ctx: TenantCtxDep, workflow_id: uuid.UUID):
    """List the definition snapshots of one workflow (newest first)."""
    await WorkflowService.get(ctx.session, ctx.tenant_id, workflow_id)
    rows = (
        (
            await ctx.session.execute(
                select(WorkflowVersion)
                .where(
                    WorkflowVersion.tenant_id == ctx.tenant_id,
                    WorkflowVersion.workflow_id == workflow_id,
                )
                .order_by(WorkflowVersion.version.desc())
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "version": version.version,
            "definition": version.definition,
            "created_at": version.created_at.isoformat(),
        }
        for version in rows
    ]


@router.get("/{workflow_id}/executions")
async def list_workflow_executions(
    ctx: TenantCtxDep,
    workflow_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """List executions of one workflow (newest first)."""
    await WorkflowService.get(ctx.session, ctx.tenant_id, workflow_id)
    rows = (
        (
            await ctx.session.execute(
                select(WorkflowExecution)
                .where(
                    WorkflowExecution.tenant_id == ctx.tenant_id,
                    WorkflowExecution.workflow_id == workflow_id,
                )
                .order_by(WorkflowExecution.started_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [_execution_dict(execution) for execution in rows]


@router.put("/{workflow_id}/schedule")
async def update_workflow_schedule(
    ctx: WriteCtx, workflow_id: uuid.UUID, body: WorkflowScheduleUpdate
):
    """Set or clear one workflow's time trigger.

    The expression is validated in the service (a cron the engine cannot
    compute is refused here, never stored and skipped later) and the next run
    is computed from it, so the page shows the moment the workflow will really
    fire. Audit row included: a schedule decides when the shop acts without a
    person present.
    """
    workflow = await WorkflowService.set_schedule(
        ctx.session,
        ctx.tenant_id,
        workflow_id,
        cron=body.cron,
        enabled=body.enabled,
    )
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_SCHEDULE,
        AUDIT_RESOURCE_WORKFLOW,
        str(workflow.id),
        after=_schedule_dict(workflow),
    )
    return _schedule_dict(workflow)


# --- approvals (settings center section 15) --------------------------------
#
# A second router rather than more paths on ``/workflows``: ``/{workflow_id}``
# is a parameter route on that prefix, and it would swallow ``/workflows/approvals``
# and answer "workflow not found" with a 404 that looks like a real one. The
# approvals live at their own prefix so the two shapes cannot collide.

approvals_router = APIRouter(prefix="/workflow-approvals", tags=["automation"])

AUDIT_APPROVAL = "workflow.approval_decided"
AUDIT_RESOURCE_APPROVAL = "workflow_approval"


class ApprovalDecision(BaseModel):
    """``decision`` is a word, not a boolean: a form field that says which way
    is a message a person can read back, and it cannot be flipped by a checkbox
    default."""

    decision: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=2000)


def _approval_dict(approval: WorkflowApproval) -> dict:
    return {
        "id": str(approval.id),
        "execution_id": str(approval.execution_id),
        "workflow_id": str(approval.workflow_id),
        "step_index": approval.step_index,
        "step_name": approval.step_name,
        "status": approval.status,
        "note": approval.note,
        "requested_at": approval.created_at.isoformat() if approval.created_at else None,
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
        "decided_by_user_id": (
            str(approval.decided_by_user_id) if approval.decided_by_user_id else None
        ),
    }


@approvals_router.get("")
async def list_approvals(
    ctx: TenantCtxDep,
    status: Annotated[str | None, Query(pattern="^(pending|approved|rejected|cancelled)$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """What is waiting, newest first.

    ``pending`` is the default the page asks for, but the decided rows are
    reachable because "who approved this" is the question that follows every
    approval, and a list that forgets its own decisions is not a record.
    """
    query = select(WorkflowApproval).where(WorkflowApproval.tenant_id == ctx.tenant_id)
    query = query.where(WorkflowApproval.status == (status or "pending"))
    rows = (
        (await ctx.session.execute(query.order_by(WorkflowApproval.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    return [_approval_dict(approval) for approval in rows]


@approvals_router.post("/{approval_id}/decide")
async def decide_approval(ctx: WriteCtx, approval_id: uuid.UUID, body: ApprovalDecision):
    """Answer one gate.

    Approving resumes the execution from the step after the gate on the version
    the execution pinned; rejecting cancels it with the reason attached. The
    service refuses a second answer, a gate on an execution that is not waiting,
    and an approval of a workflow that is no longer active.
    """
    approval = await WorkflowService.decide(
        ctx.session,
        ctx.tenant_id,
        approval_id,
        approve=body.decision == "approve",
        user_id=ctx.user.id,
        note=body.note,
    )
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_APPROVAL,
        AUDIT_RESOURCE_APPROVAL,
        str(approval.id),
        after={
            "decision": approval.status,
            "execution_id": str(approval.execution_id),
            "step_name": approval.step_name,
            "note": approval.note,
        },
    )
    return _approval_dict(approval)
