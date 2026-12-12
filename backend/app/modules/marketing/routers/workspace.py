"""Brand Marketing workspace API: activation, week plan, approval queue,
studio decisions/edits, scheduling, marketing chat, assistant Control API.

Behind MARKETING_BRAND_WORKSPACE (off default -> 404; shadow -> reads and
preparation, no scheduling; on -> merchant-approved scheduling via gate).
Merchant writes need marketing:write. The Control API is the assistant's
surface: see/request/pause/cancel/postpone only — approve/publish/
schedule/upgrade_autonomy are refused in the service and logged.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field

from app.modules.marketing import workspace_service as svc
from app.modules.marketing.studio.spec import from_canonical
from app.modules.marketing.studio.store import StudioStore

from ._deps import TenantCtxDep, WriteCtx, router


def workspace_mode(raw: str | None = None) -> str:
    # One resolver for screen + assistant tools (workspace_service), so
    # the flag and the kill switch mean the same everywhere.
    return svc.control_mode(raw)


def _require_surface(*, write: bool = False) -> str:
    mode = workspace_mode()
    if mode == "off":
        raise HTTPException(status_code=404, detail="Not found")
    return mode


def _err(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


class DecisionIn(BaseModel):
    decision: str
    reason: str | None = None


class ScheduleIn(BaseModel):
    platform: str
    account_id: str
    scheduled_at: datetime


class ControlIn(BaseModel):
    action: str
    target_ref: str | None = None
    detail: dict = Field(default_factory=dict)
    # Assistant Control contract: which interface asked, the retry key,
    # the trace, and the hash-bound confirmation for state changes.
    # ``on_behalf_of`` is never taken from the body — it is the
    # authenticated user, injected server-side below.
    via: str = "chat"
    idempotency_key: str | None = None
    trace_id: str | None = None
    confirmation_hash: str | None = None


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class EditIn(BaseModel):
    spec: dict


def _profile_out(profile) -> dict | None:
    if profile is None:
        return None
    return {
        "status": profile.status,
        "store_name": profile.store_name,
        "profile": profile.profile,
        "autonomy_level": profile.autonomy_level,
        "activated_at": profile.activated_at.isoformat() if profile.activated_at else None,
    }


def _item_out(item) -> dict:
    return {
        "id": str(item.id),
        "spec_id": item.spec_id,
        "product_id": item.product_id,
        "channel": item.channel,
        "account_id": item.account_id,
        "scheduled_at": item.scheduled_at.isoformat(),
        "status": item.status,
        "note": item.note,
    }


def _spec_out(row) -> dict:
    return {
        "spec_id": row.spec_id,
        "status": row.status,
        "revision": row.current_revision,
        "spec_hash": row.spec_hash,
        "compile_hash": row.compile_hash,
        "product_id": row.product_id,
        "valid_until": row.valid_until.isoformat(),
        "spec": row.spec_canonical,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/marketing/workspace")
async def get_workspace(ctx: TenantCtxDep):
    mode = _require_surface()
    data = await svc.overview(ctx.session, ctx.tenant_id)
    plan = data["plan"]
    return {
        "mode": mode,
        "profile": _profile_out(data["profile"]),
        "queue_count": data["queue_count"],
        "week_plan": (
            {
                "id": str(plan.id),
                "week_start": plan.week_start.isoformat(),
                "status": plan.status,
                "items": [_item_out(i) for i in data["items"]],
            }
            if plan
            else None
        ),
    }


@router.post("/marketing/workspace/activate")
async def activate(ctx: WriteCtx):
    _require_surface(write=True)
    profile = await svc.activate(
        ctx.session,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        actor_id=str(ctx.user.id),
    )
    return {"profile": _profile_out(profile)}


@router.post("/marketing/workspace/pause")
async def pause(ctx: WriteCtx):
    _require_surface(write=True)
    try:
        profile = await svc.set_paused(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_kind="merchant",
            actor_id=str(ctx.user.id),
            paused=True,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return {"profile": _profile_out(profile)}


@router.post("/marketing/workspace/resume")
async def resume(ctx: WriteCtx):
    _require_surface(write=True)
    try:
        profile = await svc.set_paused(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_kind="merchant",
            actor_id=str(ctx.user.id),
            paused=False,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return {"profile": _profile_out(profile)}


@router.post("/marketing/workspace/week-plan")
async def build_week_plan(ctx: WriteCtx, channel: str = "facebook"):
    _require_surface(write=True)
    try:
        plan = await svc.build_week_plan(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            actor_id=str(ctx.user.id),
            channel=channel,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    data = await svc.overview(ctx.session, ctx.tenant_id)
    return {
        "week_plan": {
            "id": str(plan.id),
            "week_start": plan.week_start.isoformat(),
            "status": plan.status,
            "items": [_item_out(i) for i in data["items"]],
        }
    }


@router.post("/marketing/workspace/week-plan/{plan_id}/decision")
async def decide_week_plan(ctx: WriteCtx, plan_id: uuid.UUID, body: DecisionIn):
    _require_surface(write=True)
    try:
        plan = await svc.decide_week_plan(
            ctx.session,
            tenant_id=ctx.tenant_id,
            plan_id=plan_id,
            decision=body.decision,
            actor_id=str(ctx.user.id),
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return {"id": str(plan.id), "status": plan.status}


@router.get("/marketing/workspace/queue")
async def approval_queue(
    ctx: TenantCtxDep,
    status: Annotated[str | None, Query()] = "in_review",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    _require_surface()
    rows = await StudioStore(ctx.session).list_specs(
        tenant_id=ctx.tenant_id, status=status, limit=limit
    )
    return {"items": [_spec_out(r) for r in rows]}


@router.post("/marketing/workspace/posts/{spec_id}/decision")
async def decide_post(ctx: WriteCtx, spec_id: str, body: DecisionIn):
    _require_surface(write=True)
    try:
        row = await svc.decide_spec(
            ctx.session,
            tenant_id=ctx.tenant_id,
            spec_id=spec_id,
            decision=body.decision,
            actor_id=str(ctx.user.id),
            reason=body.reason,
            currency=ctx.currency,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return _spec_out(row)


@router.post("/marketing/workspace/posts/{spec_id}/edit")
async def edit_post(ctx: WriteCtx, spec_id: str, body: EditIn):
    _require_surface(write=True)
    try:
        edited = from_canonical(body.spec)
        row = await svc.edit_spec(
            ctx.session,
            tenant_id=ctx.tenant_id,
            spec_id=spec_id,
            edited=edited,
            actor_id=str(ctx.user.id),
        )
    except Exception as exc:  # SpecError + WorkspaceError -> honest 422
        raise _err(exc) from exc
    return _spec_out(row)


@router.post("/marketing/workspace/posts/{spec_id}/schedule")
async def schedule_post(ctx: WriteCtx, spec_id: str, body: ScheduleIn):
    mode = _require_surface(write=True)
    if mode != "on":
        raise HTTPException(
            status_code=409,
            detail="scheduling needs MARKETING_BRAND_WORKSPACE=on (shadow prepares only)",
        )
    try:
        record = await svc.schedule_approved_spec(
            ctx.session,
            tenant_id=ctx.tenant_id,
            spec_id=spec_id,
            platform=body.platform,
            account_id=body.account_id,
            scheduled_at=body.scheduled_at,
            actor_id=str(ctx.user.id),
            approved_by=ctx.user.id,
            currency=ctx.currency,
        )
    except Exception as exc:
        raise _err(exc) from exc
    return {
        "publish_record_id": str(record.id),
        "status": record.status.value,
        "scheduled_at": record.scheduled_at.isoformat(),
    }


@router.post("/marketing/workspace/chat")
async def marketing_chat(ctx: WriteCtx, body: ChatIn):
    _require_surface(write=True)
    from app.modules.marketing.models.transport import build_brain

    reply = await svc.chat(
        ctx.session,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        message=body.message,
        brain=build_brain(),
    )
    return {"role": reply.role, "body": reply.body, "provenance": reply.provenance}


@router.get("/marketing/control/status")
async def control_status(ctx: TenantCtxDep):
    _require_surface()
    data = await svc.overview(ctx.session, ctx.tenant_id)
    profile = data["profile"]
    return {
        "mode": workspace_mode(),
        "status": profile.status if profile else "inactive",
        "queue_count": data["queue_count"],
        "autonomy_level": profile.autonomy_level if profile else 0,
        "assistant_allowed": sorted(svc.ASSISTANT_ALLOWED),
        "assistant_forbidden": sorted(svc.ASSISTANT_FORBIDDEN),
    }


@router.get("/marketing/control/lookup")
async def control_lookup(ctx: TenantCtxDep, idempotency_key: str):
    """Resolve an UNKNOWN control outcome by its idempotency key.

    A timeout is not proof of failure: the caller asks here before any
    retry. ``found: false`` means no executed action carries the key.
    """
    _require_surface()
    result = await svc.control_lookup(
        ctx.session, tenant_id=ctx.tenant_id, idempotency_key=idempotency_key
    )
    return {"found": result is not None, "result": result}


@router.post("/marketing/control/action")
async def control_action(ctx: WriteCtx, body: ControlIn):
    _require_surface(write=True)
    try:
        return await svc.control_action(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            action=body.action,
            target_ref=body.target_ref,
            detail=body.detail,
            via=body.via,
            on_behalf_of=str(ctx.user.id),
            idempotency_key=body.idempotency_key,
            trace_id=body.trace_id,
            confirmation_hash=body.confirmation_hash,
        )
    except svc.WorkspaceError as exc:
        status = {
            "FORBIDDEN": 403,
            "SCREEN_CONFIRMATION_REQUIRED": 403,
            "NOT_FOUND": 404,
            "CONFLICT": 409,
            "ALREADY_PUBLISHED": 409,
            "STALE_CONFIRMATION": 409,
        }.get(exc.code, 422)
        raise HTTPException(
            status_code=status, detail={"code": exc.code, "message": str(exc)}
        ) from exc
