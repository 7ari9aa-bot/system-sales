"""Plan-approval decide routes (FIHRIST v2 Phase 7, Team A).

The screen surface for pending kernel plan approvals -- distinct from
the legacy ``/ai/approvals`` queue (HIGH-risk tool calls), which keeps
its own contract. These routes render the immutable plan's real
operands and record a hash-bound approve/reject; nothing executes.

Mounted always, live only behind BOTH ``AI_V2_DECIDE_SURFACE=shadow``
and ``AI_V2_APPROVAL_RUNTIME=shadow`` (default off): off answers 404
exactly like an unknown path, before any store is touched. Deciding
(and reading the cards, which carry operands) needs ``ai:approve``
plus the capability's own permission, enforced in the service layer;
cross-tenant / wrong-workspace / no-permission reads as not-found.

Contract (frontend team):
- ``GET /api/v1/ai/v2/plan-approvals?limit=50`` ->
  ``{items: [card], truncated: bool, executed: false}``
- ``GET /api/v1/ai/v2/plan-approvals/{request_id}`` -> card
- ``POST /api/v1/ai/v2/plan-approvals/{request_id}/decide``
  body ``{decision: "approve"|"reject", expected_changes_hash,
  screen_confirmed}`` -> card + ``{decision, approval, task_status,
  idempotent_replay, executed: false}``. Echo the card's
  ``changes_hash`` verbatim; L4 approve requires
  ``screen_confirmed: true`` (the confirm tap on screen, never
  voice-only). Replaying the same decision returns the same approval
  with ``idempotent_replay: true``.
Errors use the unified envelope; codes: ``not_found`` 404 (also when
the surface is off), ``permission_denied`` 403 (missing capability
permission / L4 without screen confirm), ``approval_hash_mismatch``
409, ``approval_conflict`` 409 (already decided differently / plan no
longer awaiting), ``approval_expired`` 410, ``validation_error`` 400.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import (
    ConflictError,
    DomainError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.modules.ai.kernel import decide_surface
from app.modules.ai.kernel.approval import ApprovalError
from app.modules.ai.kernel.decide_surface import Decider, DecideSurfaceError
from app.modules.ai.routers._deps import ApproveCtx

router = APIRouter(prefix="/ai", tags=["ai"])


class _HashMismatchError(ConflictError):
    code = "approval_hash_mismatch"


class _ApprovalConflictError(ConflictError):
    code = "approval_conflict"


class _ApprovalExpiredError(DomainError):
    code = "approval_expired"
    http_status = 410
    default_message = "Approval expired; re-prepare the plan"


class PlanApprovalDecideRequest(BaseModel):
    # Closed schema (Phase 7 C): identity/channel/now/bulk_escalated
    # are server-derived; a client sending them is refused (422),
    # never silently honoured.
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(description="approve | reject")
    expected_changes_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="changes_hash exactly as rendered on the card",
    )
    screen_confirmed: bool = Field(
        default=False,
        description="true only when the confirm tap happened on screen (required for L4)",
    )


class PlanChangeOut(BaseModel):
    entity: str
    entity_id: str
    field: str
    before: Any = None
    after: Any = None
    amount_minor: int | None = None
    quantity: int | None = None


class PlanOut(BaseModel):
    plan_id: str
    status: str
    summary: str
    changes: list[PlanChangeOut]
    changes_hash: str
    snapshot_hash: str
    data_version: str
    scope: dict[str, Any]
    exceptions: list[str]
    risk: str
    reversibility: str
    capability: str
    capability_version: str
    workflow: str
    workflow_version: str
    step_id: str
    created_at: str
    expires_at: str
    supersedes_plan_id: str | None = None


class PlanApprovalCardOut(BaseModel):
    request_id: str
    status: str
    tenant_id: str
    workspace_id: str
    task_id: str
    plan_id: str
    changes_hash: str
    capability: str
    risk: str
    approval_kind: str
    requested_by_user_id: str
    channel: str
    created_at: str
    expires_at: str
    is_expired: bool
    decidable: bool
    approval_id: str | None = None
    decided_by_user_id: str | None = None
    decided_at: str | None = None
    currency: str | None = None
    executed: bool
    plan: PlanOut | None = None


class PlanApprovalListOut(BaseModel):
    items: list[PlanApprovalCardOut]
    truncated: bool
    executed: bool


class PlanApprovalRecordOut(BaseModel):
    approval_id: str
    status: str
    changes_hash: str
    kind: str
    approver_user_id: str
    channel: str
    screen_confirmed: bool
    decided_at: str
    expires_at: str


class PlanApprovalDecideOut(PlanApprovalCardOut):
    decision: str
    approval: PlanApprovalRecordOut
    task_status: str | None = None
    idempotent_replay: bool
    # Phase 8 executor gate: queuing is not executing (executed stays
    # False here); execution_queued is true only when the settings
    # executor gate passed and one task job was enqueued.
    execution_queued: bool = False
    execution_reason: str = "executor_off"
    execution_record_id: str | None = None
    job_id: str | None = None


def _decider(ctx: Any) -> Decider:
    return Decider(
        tenant_id=str(ctx.tenant_id),
        user_id=str(ctx.user.id),
        permissions=frozenset(ctx.permission_codes),
        role_code=ctx.role_code,
        workspace_id=str(ctx.workspace_id) if ctx.workspace_id else None,
        branch_id=str(ctx.location_id) if getattr(ctx, "location_id", None) else None,
        currency=getattr(ctx, "currency", None),
    )


def _runtime_or_404(ctx: Any) -> Any:
    """Both flags shadow or the surface does not exist (404)."""
    try:
        return decide_surface.build_runtime(ctx.session)
    except DecideSurfaceError:
        raise NotFoundError("plan approval not found") from None


def _map_error(exc: Exception) -> DomainError:
    message = str(exc)
    if isinstance(exc, DecideSurfaceError):
        if exc.code == "not_found":
            return NotFoundError("plan approval not found")
        if exc.code == "decide_surface_off":
            return NotFoundError("plan approval not found")
        return ValidationError(message)
    if "not found for tenant" in message:
        return NotFoundError("plan approval not found")
    if "hash_mismatch" in message:
        return _HashMismatchError(
            "the plan changed since the card was shown; re-open the card and re-approve"
        )
    if "expired" in message:
        return _ApprovalExpiredError()
    if "l4_requires_screen_confirm" in message:
        return PermissionDeniedError(
            "this approval must be confirmed on screen, never by voice alone"
        )
    if "permission_required" in message or "not_wired" in message:
        return PermissionDeniedError("missing permission to decide this plan")
    if "already" in message or "not awaiting approval" in message:
        return _ApprovalConflictError(message)
    return _ApprovalConflictError(message)


@router.get("/v2/plan-approvals", response_model=PlanApprovalListOut)
async def list_plan_approvals(
    ctx: ApproveCtx,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    runtime = _runtime_or_404(ctx)
    return await decide_surface.list_pending(runtime, _decider(ctx), limit=limit)


@router.get("/v2/plan-approvals/{request_id}", response_model=PlanApprovalCardOut)
async def get_plan_approval(request_id: uuid.UUID, ctx: ApproveCtx) -> dict[str, Any]:
    runtime = _runtime_or_404(ctx)
    card = await decide_surface.get_pending(runtime, _decider(ctx), str(request_id))
    if card is None:
        raise NotFoundError("plan approval not found")
    return card


@router.post("/v2/plan-approvals/{request_id}/decide", response_model=PlanApprovalDecideOut)
async def decide_plan_approval(
    request_id: uuid.UUID,
    body: PlanApprovalDecideRequest,
    ctx: ApproveCtx,
) -> dict[str, Any]:
    runtime = _runtime_or_404(ctx)
    # Composition root: the enqueue gate must see the same registered
    # settings executor as the worker. Registration alone enables
    # nothing -- execution still requires BOTH settings flags on.
    from app.workers.settings_executor import ensure_settings_executor_registered

    try:
        return await decide_surface.decide(
            ctx.session,
            runtime,
            _decider(ctx),
            str(request_id),
            decision=body.decision,
            expected_changes_hash=body.expected_changes_hash,
            screen_confirmed=body.screen_confirmed,
            executor_registry=ensure_settings_executor_registered(),
        )
    except (DecideSurfaceError, ApprovalError) as exc:
        raise _map_error(exc) from None
