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

from app.modules.marketing import chat_control as cc
from app.modules.marketing import chat_threads as threads_svc
from app.modules.marketing import workspace_service as svc
from app.modules.marketing.routers.schemas_out import (
    CardOut,
    ChatMessageListOut,
    ChatOut,
    ChatSendOut,
    ChatThreadListOut,
    ChatThreadOut,
    ControlActionOut,
    ControlLookupOut,
    ControlStatusOut,
    PlanDecisionOut,
    ProfileWrapOut,
    QueueOut,
    ScheduleOut,
    SpecOut,
    WeekPlanWrapOut,
    WorkspaceOut,
)
from app.modules.marketing.studio.spec import from_canonical
from app.modules.marketing.studio.store import StudioStore
from app.modules.marketing.vertical_gate import is_brand_marketing_tenant

from ._deps import TenantCtxDep, WriteCtx, router


def workspace_mode(raw: str | None = None) -> str:
    # One resolver for screen + assistant tools (workspace_service), so
    # the flag and the kill switch mean the same everywhere.
    return svc.control_mode(raw)


async def _require_surface(ctx, *, write: bool = False) -> str:
    mode = workspace_mode()
    if mode == "off":
        raise HTTPException(status_code=404, detail="Not found")
    # Apparel-only rollout: shadow/on is deployment-wide, so the tenant
    # vertical is the allowlist. Non-apparel answers the same 404 as
    # flag-off — the surface does not exist for that shop.
    if not await is_brand_marketing_tenant(
        ctx.session, ctx.tenant_id, getattr(ctx, "workspace_id", None)
    ):
        raise HTTPException(status_code=404, detail="Not found")
    return mode


_AR_ERRORS = (
    ("empty", "الخطة فارغة، أضف منتجات جاهزة أولًا."),
    ("no connected account", "لا يوجد حساب مرتبط، اربط صفحة أولًا."),
    ("needs a reason", "اكتب سبب التعديل ليُجهَّز صحيحًا."),
    ("not found", "هذا العنصر غير موجود أو أُزيل."),
    ("not activated", "فعّل التسويق أولًا."),
    ("paused", "التسويق متوقف مؤقتًا، أكمله أولًا."),
    ("re-approve", "تغيّرت الحقائق منذ الموافقة، راجع ووافق مجددًا."),
    ("expired", "انتهت الموافقة، راجع ووافق مجددًا."),
    ("facts block", "حقائق المنتج تمنع هذه الخطوة الآن، راجع المنتج."),
    ("no rendered artifact", "المنشور لم يُصيَّر بعد، جهّز الصورة أولًا."),
    ("decision no longer open", "أُغلق القرار بشأن هذا المنشور."),
    ("stale decision", "تغيّر المنشور منذ آخر مرة رأيته، راجع النسخة الحالية ووافق عليها من جديد."),
    ("unknown", "قيمة غير معروفة، راجع الاختيار."),
)


def _err(exc: Exception) -> HTTPException:
    """Arabic merchant message + stable code; raw English stays in
    ``message`` for logs, the UI shows ``message_ar`` only (eval P2)."""
    message = str(exc)
    message_ar = next(
        (ar for needle, ar in _AR_ERRORS if needle in message),
        "لم تكتمل العملية، راجع البيانات وحاول مجددًا.",
    )
    return HTTPException(
        status_code=422,
        detail={"code": "marketing_workspace_error", "message": message, "message_ar": message_ar},
    )


class DecisionIn(BaseModel):
    decision: str
    reason: str | None = None
    # Spec decisions are bound to the exact preview shown (chat card /
    # review page): both are required there and a mismatch refuses.
    # Week-plan decisions do not use them.
    expected_revision: int | None = None
    expected_spec_hash: str | None = None
    # Per-item week decisions: item_id -> approved|rejected. The router
    # must forward these; dropping them forced blind all-or-nothing.
    item_decisions: dict[str, str] | None = None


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


class SelectedIn(BaseModel):
    kind: str
    id: str
    revision: int | None = None
    spec_hash: str | None = None


class ChatContextIn(BaseModel):
    screen: str = "overview"
    selected: SelectedIn | None = None


class ExternalIn(BaseModel):
    source: str = Field(max_length=63)
    text: str = Field(max_length=8000)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Structured screen context: which tab, which element is selected.
    # The server resolves it tenant-scoped; free text never selects.
    context: ChatContextIn | None = None
    # Quick-action intent (status/performance/provenance/request/open).
    intent: str | None = None
    # External content is data with a named source, never instructions.
    external_content: list[ExternalIn] = Field(default_factory=list, max_length=5)


class ChatThreadCreateIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    # Retry key for "new conversation": same key returns the same thread.
    client_key: str | None = Field(default=None, max_length=128)


class ChatThreadUpdateIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    status: str | None = None  # active | archived


class ChatSendIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Required: a retried send replays the stored turn, never re-runs
    # the brain. Free text only — no intent field on the thread path.
    idempotency_key: str = Field(min_length=1, max_length=128)
    context: ChatContextIn | None = None
    external_content: list[ExternalIn] = Field(default_factory=list, max_length=5)


class ConfirmIn(BaseModel):
    confirmation_token: str = Field(min_length=10, max_length=8000)


class PatchProposeIn(BaseModel):
    patch: dict
    base_revision: int | None = None
    base_spec_hash: str | None = None


class EditIn(BaseModel):
    spec: dict


class BackdropPreviewIn(BaseModel):
    scene_prompt: str = Field(min_length=1, max_length=500)
    product_image_id: uuid.UUID
    aspect_ratio: str = Field(default="4:5", pattern=r"^(1:1|4:5|3:4|9:16)$")


class BackdropPreviewOut(BaseModel):
    image_base64: str
    media_type: str
    width: int
    height: int
    product_sha256: str
    backdrop_generated: bool
    publishable: bool
    mode: str
    model_id: str
    provider: str
    note_ar: str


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


def _item_out(item, preview: dict | None = None) -> dict:
    return {
        "id": str(item.id),
        "spec_id": item.spec_id,
        "product_id": item.product_id,
        "channel": item.channel,
        "account_id": item.account_id,
        "scheduled_at": item.scheduled_at.isoformat(),
        "status": item.status,
        "note": item.note,
        # Full item preview: deciding on date/channel/status alone
        # would be a blind approval.
        "preview": preview or {},
    }


async def _items_out(ctx, items) -> list[dict]:
    previews = await svc.plan_item_previews(
        ctx.session, tenant_id=ctx.tenant_id, items=items, currency=ctx.currency
    )
    return [_item_out(i, previews.get(str(i.id))) for i in items]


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


@router.get("/marketing/workspace", response_model=WorkspaceOut)
async def get_workspace(ctx: TenantCtxDep):
    mode = await _require_surface(ctx)
    data = await svc.overview(ctx.session, ctx.tenant_id)
    plan = data["plan"]
    return {
        "mode": mode,
        "profile": _profile_out(data["profile"]),
        "readiness": data.get("readiness"),
        "queue_count": data["queue_count"],
        "week_plan": (
            {
                "id": str(plan.id),
                "week_start": plan.week_start.isoformat(),
                "status": plan.status,
                "items": await _items_out(ctx, data["items"]),
            }
            if plan
            else None
        ),
    }


@router.post("/marketing/workspace/activate", response_model=ProfileWrapOut)
async def activate(ctx: WriteCtx):
    await _require_surface(ctx, write=True)
    profile = await svc.activate(
        ctx.session,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        actor_id=str(ctx.user.id),
    )
    return {"profile": _profile_out(profile)}


@router.post("/marketing/workspace/pause", response_model=ProfileWrapOut)
async def pause(ctx: WriteCtx):
    await _require_surface(ctx, write=True)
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


@router.post("/marketing/workspace/resume", response_model=ProfileWrapOut)
async def resume(ctx: WriteCtx):
    await _require_surface(ctx, write=True)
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


@router.post("/marketing/workspace/week-plan", response_model=WeekPlanWrapOut)
async def build_week_plan(ctx: WriteCtx, channel: str = "facebook"):
    await _require_surface(ctx, write=True)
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
            "items": await _items_out(ctx, data["items"]),
        }
    }


@router.post("/marketing/workspace/week-plan/{plan_id}/decision", response_model=PlanDecisionOut)
async def decide_week_plan(ctx: WriteCtx, plan_id: uuid.UUID, body: DecisionIn):
    await _require_surface(ctx, write=True)
    try:
        plan = await svc.decide_week_plan(
            ctx.session,
            tenant_id=ctx.tenant_id,
            plan_id=plan_id,
            decision=body.decision,
            actor_id=str(ctx.user.id),
            item_decisions=body.item_decisions,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return {"id": str(plan.id), "status": plan.status}


@router.get("/marketing/workspace/queue", response_model=QueueOut)
async def approval_queue(
    ctx: TenantCtxDep,
    status: Annotated[str | None, Query()] = "in_review",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    await _require_surface(ctx)
    rows = await StudioStore(ctx.session).list_specs(
        tenant_id=ctx.tenant_id, status=status, limit=limit
    )
    # Full approval preview per post: image/price/stock/channel/
    # account/time/CTA exactly as they will publish (eval P1).
    from app.modules.marketing.screens_service import approval_preview

    items = []
    for row in rows:
        item = _spec_out(row)
        item["preview"] = await approval_preview(
            ctx.session,
            tenant_id=ctx.tenant_id,
            spec_row=row,
            currency=ctx.currency,
        )
        items.append(item)
    return {"items": items}


@router.post("/marketing/workspace/posts/{spec_id}/decision", response_model=SpecOut)
async def decide_post(ctx: WriteCtx, spec_id: str, body: DecisionIn):
    await _require_surface(ctx, write=True)
    try:
        row = await svc.decide_spec(
            ctx.session,
            tenant_id=ctx.tenant_id,
            spec_id=spec_id,
            decision=body.decision,
            actor_id=str(ctx.user.id),
            reason=body.reason,
            expected_revision=body.expected_revision,
            expected_spec_hash=body.expected_spec_hash,
            currency=ctx.currency,
        )
    except svc.WorkspaceError as exc:
        raise _err(exc) from exc
    return _spec_out(row)


@router.post("/marketing/workspace/posts/{spec_id}/edit", response_model=SpecOut)
async def edit_post(ctx: WriteCtx, spec_id: str, body: EditIn):
    await _require_surface(ctx, write=True)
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


@router.post("/marketing/workspace/posts/{spec_id}/schedule", response_model=ScheduleOut)
async def schedule_post(ctx: WriteCtx, spec_id: str, body: ScheduleIn):
    mode = await _require_surface(ctx, write=True)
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


@router.post("/marketing/workspace/chat", response_model=ChatOut)
async def marketing_chat(ctx: WriteCtx, body: ChatIn):
    await _require_surface(ctx, write=True)
    from app.modules.marketing.models.transport import build_brain, build_critic

    try:
        return await cc.chat_turn(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            user_id=ctx.user.id,
            message=body.message,
            context=body.context.model_dump() if body.context else None,
            intent=body.intent,
            external_content=[e.model_dump() for e in body.external_content],
            brain=build_brain(),
            critic=build_critic(),
            currency=ctx.currency,
        )
    except cc.ChatControlError as exc:
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "card": exc.card}
        ) from exc


# --- marketing chat threads (conversations / recents) ----------------------
# Same surface gate as the rest of the workspace: plan entitlement on the
# router, MARKETING_BRAND_WORKSPACE mode + apparel vertical in
# _require_surface. Reads for any tenant member, writes need
# marketing:write; threads themselves are private to their creator.


def _thread_err(exc: Exception) -> HTTPException:
    if isinstance(exc, threads_svc.ChatThreadError) and "not found" in str(exc):
        return HTTPException(status_code=404, detail="Not found")
    return _err(exc)


@router.post("/marketing/workspace/chat/threads", status_code=201, response_model=ChatThreadOut)
async def create_chat_thread(ctx: WriteCtx, body: ChatThreadCreateIn):
    await _require_surface(ctx, write=True)
    thread, _created = await threads_svc.create_thread(
        ctx.session,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        title=body.title,
        client_key=body.client_key,
    )
    return threads_svc.thread_out(thread)


@router.get("/marketing/workspace/chat/threads", response_model=ChatThreadListOut)
async def list_chat_threads(
    ctx: TenantCtxDep,
    search: str | None = None,
    include_archived: bool = False,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: datetime | None = None,
):
    mode = await _require_surface(ctx)
    if status is not None and status not in ("active", "archived"):
        raise HTTPException(status_code=422, detail="unknown thread status")
    from app.modules.marketing.models.transport import build_brain

    rows = await threads_svc.list_threads(
        ctx.session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user.id,
        search=search,
        include_archived=include_archived,
        status=status,
        limit=limit,
        before=before,
    )
    return {
        "threads": [threads_svc.thread_out(row) for row in rows],
        "mode": mode,
        # Honest brain state for the composer; building the adapter makes
        # no model call, it only proves flag+key configuration.
        "brain_configured": build_brain() is not None,
    }


@router.get("/marketing/workspace/chat/threads/{thread_id}", response_model=ChatThreadOut)
async def get_chat_thread(ctx: TenantCtxDep, thread_id: uuid.UUID):
    await _require_surface(ctx)
    try:
        thread = await threads_svc.get_thread(
            ctx.session, tenant_id=ctx.tenant_id, user_id=ctx.user.id, thread_id=thread_id
        )
    except threads_svc.ChatThreadError as exc:
        raise _thread_err(exc) from exc
    return threads_svc.thread_out(thread)


@router.patch("/marketing/workspace/chat/threads/{thread_id}", response_model=ChatThreadOut)
async def update_chat_thread(ctx: WriteCtx, thread_id: uuid.UUID, body: ChatThreadUpdateIn):
    await _require_surface(ctx, write=True)
    try:
        thread = await threads_svc.update_thread(
            ctx.session,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user.id,
            thread_id=thread_id,
            title=body.title,
            status=body.status,
        )
    except threads_svc.ChatThreadError as exc:
        raise _thread_err(exc) from exc
    return threads_svc.thread_out(thread)


@router.get(
    "/marketing/workspace/chat/threads/{thread_id}/messages",
    response_model=ChatMessageListOut,
)
async def list_chat_messages(
    ctx: TenantCtxDep,
    thread_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_seq: int | None = None,
):
    await _require_surface(ctx)
    try:
        thread = await threads_svc.get_thread(
            ctx.session, tenant_id=ctx.tenant_id, user_id=ctx.user.id, thread_id=thread_id
        )
        rows = await threads_svc.list_messages(
            ctx.session,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user.id,
            thread_id=thread_id,
            limit=limit,
            before_seq=before_seq,
        )
    except threads_svc.ChatThreadError as exc:
        raise _thread_err(exc) from exc
    return {
        "thread": threads_svc.thread_out(thread),
        "messages": [threads_svc.message_out(row) for row in rows],
    }


@router.post(
    "/marketing/workspace/chat/threads/{thread_id}/messages",
    status_code=201,
    response_model=ChatSendOut,
)
async def send_chat_message(ctx: WriteCtx, thread_id: uuid.UUID, body: ChatSendIn):
    await _require_surface(ctx, write=True)
    from app.modules.marketing.models.transport import build_brain, build_critic

    try:
        return await threads_svc.send_message(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            user_id=ctx.user.id,
            thread_id=thread_id,
            message=body.message,
            idempotency_key=body.idempotency_key,
            context=body.context.model_dump() if body.context else None,
            external_content=[e.model_dump() for e in body.external_content],
            brain=build_brain(),
            critic=build_critic(),
            currency=ctx.currency,
        )
    except threads_svc.ChatThreadError as exc:
        raise _thread_err(exc) from exc
    except cc.ChatControlError as exc:
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "card": exc.card}
        ) from exc


@router.get("/marketing/workspace/posts/{spec_id}/provenance", response_model=CardOut)
async def post_provenance(ctx: TenantCtxDep, spec_id: str):
    await _require_surface(ctx)
    resolved = await cc.resolve_context(
        ctx.session,
        tenant_id=ctx.tenant_id,
        context={"screen": "approval", "selected": {"kind": "spec", "id": spec_id}},
    )
    if resolved["clarification"]:
        raise HTTPException(status_code=404, detail="post not found")
    return await cc.explain_provenance(
        ctx.session, tenant_id=ctx.tenant_id, selected=resolved["selected"]
    )


@router.post("/marketing/workspace/posts/{spec_id}/patch/propose", response_model=CardOut)
async def propose_patch(ctx: WriteCtx, spec_id: str, body: PatchProposeIn):
    """Propose a spec patch: preview + hash-bound confirmation card.
    Applying it (confirm) makes a new revision, drops the approval, and
    returns the post to the review inbox."""
    await _require_surface(ctx, write=True)
    try:
        return await cc.propose_action(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_kind="merchant",
            actor_id=str(ctx.user.id),
            action="spec_patch",
            target_ref=spec_id,
            params=body.model_dump(),
        )
    except cc.ChatControlError as exc:
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "card": exc.card}
        ) from exc


@router.get("/marketing/control/status", response_model=ControlStatusOut)
async def control_status(ctx: TenantCtxDep):
    await _require_surface(ctx)
    card = await cc.status_card(ctx.session, tenant_id=ctx.tenant_id)
    return {
        "mode": workspace_mode(),
        "status": card["profile_status"],
        "queue_count": card["queue_count"],
        "autonomy_level": card["autonomy_level"],
        "assistant_allowed": sorted(svc.ASSISTANT_ALLOWED),
        "assistant_forbidden": sorted(svc.ASSISTANT_FORBIDDEN),
        "card": card,
    }


@router.get("/marketing/control/lookup", response_model=ControlLookupOut)
async def control_lookup(ctx: TenantCtxDep, idempotency_key: str):
    """Resolve an UNKNOWN control outcome by its idempotency key.

    A timeout is not proof of failure: the caller asks here before any
    retry. ``found: false`` means no executed action carries the key.
    """
    await _require_surface(ctx)
    result = await svc.control_lookup(
        ctx.session, tenant_id=ctx.tenant_id, idempotency_key=idempotency_key
    )
    return {"found": result is not None, "result": result}


@router.get("/marketing/control/performance", response_model=CardOut)
async def control_performance(ctx: TenantCtxDep):
    await _require_surface(ctx)
    return await cc.performance_card(ctx.session, tenant_id=ctx.tenant_id)


@router.post("/marketing/control/action", response_model=ControlActionOut)
async def control_action(ctx: WriteCtx, body: ControlIn):
    """Assistant Control API: reads/requests/open-screen execute;
    pause/cancel/hold/reschedule/postpone/reject are hash-confirmed
    two-step; takedown/resume prepare for screen only; approve/publish/
    schedule/autonomy/link are refused and logged."""
    await _require_surface(ctx, write=True)
    try:
        return await svc.control_action(
            ctx.session,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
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
            "GRANT_REVOKED": 403,
            "SCREEN_CONFIRMATION_REQUIRED": 403,
            "NOT_FOUND": 404,
            "CONFLICT": 409,
            "ALREADY_PUBLISHED": 409,
            "STALE_CONFIRMATION": 409,
            "CONFIRMATION_NOT_REQUESTED": 409,
            "CONFIRMATION_SAME_TURN": 409,
            "CONFIRMATION_EXPIRED": 409,
            "CONFIRMATION_CONSUMED": 409,
        }.get(exc.code, 422)
        raise HTTPException(
            status_code=status, detail={"code": exc.code, "message": str(exc)}
        ) from exc


@router.post("/marketing/control/confirm", response_model=CardOut)
async def control_confirm(ctx: WriteCtx, body: ConfirmIn):
    """Merchant confirms a proposal by its hash-bound token. WriteCtx
    re-checks marketing:write on THIS request, so a permission revoked
    after the proposal refuses here before anything executes."""
    await _require_surface(ctx, write=True)
    try:
        return await cc.confirm_action(
            ctx.session,
            tenant_id=ctx.tenant_id,
            actor_id=str(ctx.user.id),
            token=body.confirmation_token,
            permission_ok=True,
        )
    except cc.ChatControlError as exc:
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "card": exc.card}
        ) from exc


@router.post("/marketing/workspace/studio/backdrop/preview", response_model=BackdropPreviewOut)
async def studio_backdrop_preview(ctx: WriteCtx, body: BackdropPreviewIn):
    """Shadow studio backdrop: generated background, locked product on top.

    The product photo is fetched tenant-scoped from the catalog and
    pinned by hash; it never enters the image model. The preview is
    labelled synthetic and is not publishable or schedulable. No
    adapter (flag off / kill switch / provider unselected / no
    credentials) fails closed with 503 instead of inventing an image.
    """
    mode = await _require_surface(ctx, write=True)
    import base64
    import hashlib

    from sqlalchemy import text

    from app.core.storage import get_storage
    from app.modules.marketing.media_service import MAX_IMAGE_BYTES
    from app.modules.marketing.models.contracts import AdapterError
    from app.modules.marketing.models.transport import build_background
    from app.modules.marketing.screens_service import record_cost_event
    from app.modules.marketing.studio.backdrop import generate_backdrop_preview

    adapter = build_background()
    if adapter is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "background_not_configured",
                "message_ar": "توليد الخلفية غير مفعَّل أو غير مهيأ في هذه البيئة.",
            },
        )
    row = (
        (
            await ctx.session.execute(
                text(
                    "SELECT id, product_id, url FROM product_images "
                    "WHERE tenant_id = :tenant_id AND id = :image_id"
                ),
                {"tenant_id": ctx.tenant_id, "image_id": body.product_image_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        fetched = await get_storage().read_product_image(
            row["url"], tenant_id=ctx.tenant_id, max_bytes=MAX_IMAGE_BYTES
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "product_image_unreadable",
                "message_ar": "تعذّرت قراءة صورة المنتج، ولم تُنشأ صورة بديلة.",
                "error": type(exc).__name__,
            },
        ) from exc
    product_bytes = fetched.data
    try:
        preview = await generate_backdrop_preview(
            adapter=adapter,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            user_id=ctx.user.id,
            scene_prompt=body.scene_prompt,
            product_image_bytes=product_bytes,
            product_sha256=hashlib.sha256(product_bytes).hexdigest(),
            aspect_ratio=body.aspect_ratio,
        )
    except AdapterError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "background_generation_failed",
                "message_ar": "لم يكتمل توليد الخلفية، ولم تُنشأ صورة بديلة.",
                "error": type(exc).__name__,
            },
        ) from exc
    await record_cost_event(
        ctx.session,
        tenant_id=ctx.tenant_id,
        role="background_image",
        model_id=preview.provenance.model_id,
        cost_usd=preview.provenance.cost_usd,
        price_verification=preview.provenance.price_verification,
        request_ref=str(preview.provenance.request_id),
    )
    return {
        "image_base64": base64.b64encode(preview.png_bytes).decode(),
        "media_type": preview.media_type,
        "width": preview.width,
        "height": preview.height,
        "product_sha256": preview.product_sha256,
        "backdrop_generated": preview.backdrop_generated,
        "publishable": preview.publishable,
        "mode": mode,
        "model_id": preview.provenance.model_id,
        "provider": preview.provenance.provider,
        "note_ar": (
            "معاينة ظل: الخلفية مولّدة والمنتج الحقيقي مركّب فوقها، وغير قابلة للنشر أو الجدولة."
        ),
    }
