"""AI sales routes — sales analyses, deep analyses, and merchant sales chat."""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.db import bind_tenant
from app.core.errors import ConflictError
from app.modules.ai.agents.sales_intelligence.agent import (
    AnalysisOut as SalesAnalysisOut,
)
from app.modules.ai.agents.sales_intelligence.agent import (
    AnalysisRequest as SalesAnalysisRequest,
)
from app.modules.ai.agents.sales_intelligence.agent import (
    AnalysisStoredOut as SalesAnalysisStoredOut,
)
from app.modules.ai.agents.sales_intelligence.agent import (
    DeepAnalysisQueuedOut as SalesDeepAnalysisQueuedOut,
)
from app.modules.ai.agents.sales_intelligence.agent import (
    FindingOut,
    FindingStoredOut,
)
from app.modules.ai.assistant.contracts import TEXT, AssistantTurnInput
from app.modules.ai.assistant.service import AssistantTurnService
from app.modules.ai.chat import service as chat_service
from app.modules.ai.chat.schemas import (
    MessageOut as SalesChatMessageOut,
)
from app.modules.ai.chat.schemas import (
    MessageSendRequest as SalesChatMessageSendRequest,
)
from app.modules.ai.chat.schemas import SalesChatTimingOut
from app.modules.ai.chat.schemas import (
    ThreadCreateRequest as SalesChatThreadCreateRequest,
)
from app.modules.ai.chat.schemas import (
    ThreadOut as SalesChatThreadOut,
)
from app.modules.ai.chat.schemas import (
    ThreadUpdateRequest as SalesChatThreadUpdateRequest,
)
from app.modules.ai.chat.turns import retry_chat_turn, turn_session
from app.modules.ai.routers._deps import AnalyticsAICtx, AnalyticsCtx
from app.modules.applications.dependencies import workspace_gate
from app.modules.identity.deps import TenantContext, get_tenant_ctx


async def sales_intelligence_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Sales analyses and the merchant chat are ``ai.business_intelligence``.

    These routes answered every workspace that could sign in: a shop that never bought
    the intelligence product could still ask for a full sales investigation and read the
    findings, which is the thing the product exists to sell.
    """
    return await workspace_gate("ai.business_intelligence", ctx)


logger = logging.getLogger(__name__)


async def _chat_turn_input(session, ctx, thread, body) -> AssistantTurnInput:
    """The turn input for a typed question, with its photo if one rode along.

    Same resolution voice uses for the focused photo card: the browser
    sends only the upload id, the server resolves facts + signed picture
    tenant-scoped. An unresolvable photo degrades to a plain text turn.
    """
    visual_context = None
    visual_image_urls: tuple[str, ...] = ()
    photo_id = getattr(body, "photo_id", None)
    if photo_id is not None:
        from app.modules.voice.application.visual_context import (
            VisualContextRef,
            resolve_visual_context,
        )

        resolved = await resolve_visual_context(
            session,
            tenant_id=ctx.tenant_id,
            ref=VisualContextRef(deck="photo", item_id=str(photo_id)),
            permission_codes=getattr(ctx, "permission_codes", None),
            photo_matcher=AssistantTurnService.match_visual_photo,
        )
        if resolved is not None:
            visual_context = resolved.text
            visual_image_urls = resolved.image_urls
    return AssistantTurnInput(
        tenant_id=ctx.tenant_id,
        thread_id=thread.id,
        modality=TEXT,
        visual_context=visual_context,
        visual_image_urls=visual_image_urls,
        # Page context: where the owner is standing. The schema already
        # constrained it to a plain in-app path; retrieval treats it as
        # a ranking hint only. It was accepted by every layer below and
        # never set by this router, so the hint never fired.
        current_path=getattr(body, "current_path", None),
    )


router = APIRouter(prefix="/ai", tags=["ai"])

# The gate rides on each route, not on the router: the aggregator flattens sub-routers with
# ``routes.extend``, which drops router-level dependencies. A product gate that silently
# disappears on the way to the app is worse than none, because it reads as enforced.
_GATE = [Depends(sales_intelligence_gate)]


@router.post("/sales/analyses", dependencies=_GATE)
async def create_sales_analysis(
    ctx: AnalyticsAICtx, body: SalesAnalysisRequest
) -> SalesAnalysisOut:
    """§12.1 — one sales question → one evidence-backed analysis.

    The store's first active agent runs the investigation with the SI tools
    attached idempotently; the SI gates hold before anything reaches the
    merchant."""
    from app.modules.ai.agents.sales_intelligence.agent import (
        ensure_si_tools,
        run_sales_analysis,
    )
    from app.modules.ai.core.resolver import resolve_agent_by_kind

    agent = await resolve_agent_by_kind(ctx.session, ctx.tenant_id, "sales_intelligence")

    await ensure_si_tools(ctx.session, ctx.tenant_id, agent.id)
    result = await run_sales_analysis(
        ctx.session,
        ctx.tenant_id,
        agent_id=agent.id,
        question=body.question,
        # WHO is asking, exactly as the chat door passes it: without these
        # the run read as an unknown asker and every gated tool either
        # refused or — before the per-read gates — answered ungated.
        actor_permissions=set(ctx.permission_codes),
        user_id=ctx.user.id,
    )
    return SalesAnalysisOut(
        outcome=result.outcome.value,
        answer=result.answer,
        findings=[
            FindingOut(
                statement=f.statement,
                type=f.type,
                relationship=f.relationship.value,
                confidence=f.confidence,
                confidence_reasons=f.confidence_reasons,
                evidence_refs=f.evidence_refs,
            )
            for f in result.findings
        ],
        facts=result.facts,
        data_quality_status=result.data_quality.status.value,
        guardrail_reason=result.guardrail_reason,
    )


@router.post(
    "/sales/deep-analyses",
    status_code=202,
    response_model=SalesDeepAnalysisQueuedOut,
    dependencies=_GATE,
)
async def create_deep_analysis(
    ctx: AnalyticsAICtx, body: SalesAnalysisRequest
) -> SalesDeepAnalysisQueuedOut:
    """§13 — queue a DEEP analysis: durable background job, streamed progress.

    The shell row stores the question (the one input a background handler
    cannot otherwise receive); the Job row is the control surface the
    dashboard polls. 202 Accepted — the analysis has NOT run yet."""
    from app.modules.ai.agents.sales_intelligence.agent import ensure_si_tools
    from app.modules.ai.core.resolver import resolve_agent_by_kind
    from app.modules.analytics.persistence import create_pending_analysis
    from app.modules.platform.service import JobService

    agent = await resolve_agent_by_kind(ctx.session, ctx.tenant_id, "sales_intelligence")

    await ensure_si_tools(ctx.session, ctx.tenant_id, agent.id)
    analysis_id = await create_pending_analysis(ctx.session, ctx.tenant_id, question=body.question)
    job = await JobService.create(
        ctx.session,
        ctx.tenant_id,
        kind="si.deep_analysis",
        actor_user_id=ctx.user.id,
        correlation_id=str(analysis_id),
    )
    await ctx.session.commit()
    return SalesDeepAnalysisQueuedOut(job_id=job.id, analysis_id=analysis_id, status="queued")


@router.get(
    "/sales/analyses/{analysis_id}", response_model=SalesAnalysisStoredOut, dependencies=_GATE
)
async def get_sales_analysis(ctx: AnalyticsCtx, analysis_id: uuid.UUID) -> SalesAnalysisStoredOut:
    """§12.4 — a stored analysis: the immutable pack plus its graded findings."""
    from app.core.errors import NotFoundError
    from app.modules.analytics.persistence import load_analysis

    stored = await load_analysis(ctx.session, ctx.tenant_id, analysis_id)
    if stored is None:
        raise NotFoundError(f"analysis {analysis_id} not found")
    return SalesAnalysisStoredOut(
        analysis_id=stored["analysis_id"],
        run_id=stored["run_id"],
        question=stored["question"],
        outcome=stored["outcome"],
        content_hash=stored["content_hash"],
        model=stored["model"],
        provider=stored["provider"],
        model_version=stored["model_version"],
        prompt_version=stored["prompt_version"],
        created_at=stored["created_at"],
        pack=stored["pack"],
        findings=[
            FindingStoredOut(
                statement=f["statement"],
                type=f["type"],
                relationship=f["relationship"],
                confidence=f["confidence"],
                confidence_reasons=f["confidence_reasons"],
                evidence_refs=f["evidence_refs"],
                materiality=f["materiality"],
            )
            for f in stored["findings"]
        ],
    )


# ————————————————————— Sales chat (spec §SI-chat) ———————————————————————
# Merchant-facing analysis chat. `analytics:read` gates every route because a
# turn IS an analysis run; the thread is creator-scoped unless the caller is
# the tenant owner (service-enforced on every read).


@router.post(
    "/sales-chat/threads", status_code=201, response_model=SalesChatThreadOut, dependencies=_GATE
)
async def create_sales_chat_thread(
    body: SalesChatThreadCreateRequest, ctx: AnalyticsCtx
) -> SalesChatThreadOut:
    return await chat_service.create_thread(
        ctx.session,
        ctx,
        title=body.title,
        context=body.context.model_dump() if body.context else None,
    )


@router.get("/sales-chat/threads", response_model=list[SalesChatThreadOut], dependencies=_GATE)
async def list_sales_chat_threads(
    ctx: AnalyticsCtx,
    include_archived: bool = False,
    search: str | None = None,
    limit: Annotated[int, Query(ge=1)] = 50,
    before: datetime | None = None,
) -> list[SalesChatThreadOut]:
    return await chat_service.list_threads(
        ctx.session,
        ctx,
        include_archived=include_archived,
        search=search,
        limit=limit,
        before=before,
    )


@router.get("/sales-chat/timing", response_model=SalesChatTimingOut, dependencies=_GATE)
async def sales_chat_timing(
    ctx: AnalyticsCtx, days: Annotated[int, Query(ge=1, le=90)] = 7
) -> SalesChatTimingOut:
    """Where the assistant's answers spent their time, and the causes of the slow ones."""
    return SalesChatTimingOut(**await chat_service.timing_report(ctx.session, ctx, days=days))


@router.get(
    "/sales-chat/threads/{thread_id}", response_model=SalesChatThreadOut, dependencies=_GATE
)
async def get_sales_chat_thread(thread_id: uuid.UUID, ctx: AnalyticsCtx) -> SalesChatThreadOut:
    return await chat_service.get_thread(ctx.session, ctx, thread_id)


@router.patch(
    "/sales-chat/threads/{thread_id}", response_model=SalesChatThreadOut, dependencies=_GATE
)
async def update_sales_chat_thread(
    thread_id: uuid.UUID, body: SalesChatThreadUpdateRequest, ctx: AnalyticsCtx
) -> SalesChatThreadOut:
    thread = await chat_service.get_thread(ctx.session, ctx, thread_id)
    return await chat_service.update_thread(
        ctx.session, ctx, thread, title=body.title, status=body.status
    )


@router.delete("/sales-chat/threads/{thread_id}", status_code=204, dependencies=_GATE)
async def delete_sales_chat_thread(thread_id: uuid.UUID, ctx: AnalyticsCtx) -> None:
    thread = await chat_service.get_thread(ctx.session, ctx, thread_id)
    await chat_service.delete_thread(ctx.session, ctx, thread)


@router.get(
    "/sales-chat/threads/{thread_id}/messages",
    response_model=list[SalesChatMessageOut],
    dependencies=_GATE,
)
async def list_sales_chat_messages(
    thread_id: uuid.UUID,
    ctx: AnalyticsCtx,
    limit: Annotated[int, Query(ge=1)] = 50,
    before_seq: int | None = None,
) -> list[SalesChatMessageOut]:
    thread = await chat_service.get_thread(ctx.session, ctx, thread_id)
    rows = await chat_service.list_messages(
        ctx.session, ctx, thread, limit=limit, before_seq=before_seq
    )
    return await _with_modality(ctx, rows)


async def _with_modality(ctx, rows) -> list[SalesChatMessageOut]:
    """Mark the lines that were spoken in a call, so a thread shows how each was said.

    The conversation stores words once; the voice turn rows say which of them came through the
    microphone. A read that fails must not fail the conversation, so the lines come back typed
    rather than not at all.
    """
    from app.modules.voice.application.transcript_sync import spoken_message_modalities

    try:
        spoken = await spoken_message_modalities(
            ctx.session, tenant_id=ctx.tenant_id, message_ids=[row.id for row in rows]
        )
    except Exception:  # noqa: BLE001 - the conversation is more important than the label
        logger.warning("chat.modality_read_failed tenant=%s", ctx.tenant_id, exc_info=True)
        spoken = {}
    # Author attribution: resolve display names for user turns so a
    # thread read by someone other than its writer names whose words
    # these are. Direct SQL on users (no identity import — boundary
    # ratchet), best-effort like the modality read above.
    author_names: dict = {}
    author_ids = {row.author_user_id for row in rows if getattr(row, "author_user_id", None)}
    if author_ids:
        try:
            from sqlalchemy import text as _text

            found = (
                await ctx.session.execute(
                    _text("SELECT id, full_name FROM users WHERE id = ANY(:ids)"),
                    {"ids": list(author_ids)},
                )
            ).all()
            author_names = {row_id: name for row_id, name in found}
        except Exception:  # noqa: BLE001 — attribution label, not the conversation
            logger.warning("chat.author_read_failed tenant=%s", ctx.tenant_id, exc_info=True)
    out = []
    for row in rows:
        message = SalesChatMessageOut.model_validate(row)
        update = {}
        modality = spoken.get(row.id)
        if modality:
            update["modality"] = modality
        author_name = author_names.get(getattr(row, "author_user_id", None))
        if author_name:
            update["author_name"] = author_name
        out.append(message.model_copy(update=update) if update else message)
    return out


@router.post(
    "/sales-chat/threads/{thread_id}/messages",
    status_code=201,
    response_model=SalesChatMessageOut,
    dependencies=_GATE,
)
async def send_sales_chat_message(
    thread_id: uuid.UUID,
    body: SalesChatMessageSendRequest,
    ctx: AnalyticsAICtx,
    response: Response,
) -> SalesChatMessageOut:
    # Every phase is timed and reported on ``X-Chat-Timing``. The turn already traces its own
    # phases, but a measured 7.34 s reply was 4.6 s of run and ~2.7 s the trace never saw, and
    # guessing at that stretch (it was first blamed on the structured blocks, which are a pure
    # function over eight facts) is how time gets spent on the wrong thing. This header names
    # what the handler itself costs: opening the session, reading the thread, writing the
    # question, the turn, and serialising the answer.
    _marks: list[tuple[str, float]] = []
    _last = time.perf_counter()

    def _mark(name: str) -> None:
        nonlocal _last
        now = time.perf_counter()
        _marks.append((name, round((now - _last) * 1000)))
        _last = now

    # The turn runs on a session it owns (see ``turn_session``): it commits the
    # question before calling the model, which the request session cannot do.
    async with turn_session(ctx.tenant_id) as session:
        _mark("session")
        thread = await chat_service.get_thread(session, ctx, thread_id)
        _mark("thread")
        user_row, created = await chat_service.append_user_message(
            session, ctx, thread, content=body.content, idempotency_key=body.idempotency_key
        )
        await session.commit()
        _mark("question")
        # COMMIT ends the transaction-local RLS binding. The replay lookup and the
        # turn executor below both query FORCE-RLS tables, so re-bind first.
        await bind_tenant(session, ctx.tenant_id)
        if not created:
            # Replayed key: the answer already exists — return it verbatim. A
            # second run here would double-bill the gateway for the same question.
            # Unless that turn FAILED: then the re-send is the retry the banner
            # asked for, and returning the failed row would make it a no-op.
            reply = await chat_service.get_assistant_reply_for(
                session, ctx, thread, user_seq=user_row.sequence_no
            )
            if chat_service.replay_in_progress(reply):
                raise ConflictError(
                    "this turn is still generating; retry the same key shortly",
                    details={"reason": "turn_in_progress"},
                )
            if reply is not None and not await chat_service.replay_is_retryable(
                session, ctx, thread, user_row=user_row, reply=reply
            ):
                return SalesChatMessageOut.model_validate(reply)
        # One turn entry point, shared with the voice layer: the carrier is a
        # field on the turn, not a second path with its own brain.
        turn = await AssistantTurnService().run(
            session,
            ctx,
            thread,
            await _chat_turn_input(session, ctx, thread, body),
        )
        _mark("turn")
        # Serialised INSIDE the session: the row is detached once it closes.
        out = SalesChatMessageOut.model_validate(turn.message)
        _mark("serialize")
    _timing = " ".join(f"{name}={ms}" for name, ms in _marks)
    # The header is for a direct caller; the log line is what survives the proxy in front of
    # the service, which drops response headers it does not know (measured: absent both at
    # fihrist.world and at the Northflank origin, so the phases were unreadable in production).
    response.headers["X-Chat-Timing"] = _timing
    logger.info("chat.handler_timing tenant=%s %s", ctx.tenant_id, _timing)
    return out


class SalesChatStreamDelta(BaseModel):
    """The ``data:`` payload of a ``delta`` frame: one piece of the answer.

    ``validated`` is False on every delta: streamed text has NOT passed
    the numbers/grounding gate yet, and the client must be able to say
    so (draft affordance) instead of presenting it as the final answer.
    The ``done`` frame's stored message carries ``validated: true``.
    """

    text: str
    validated: bool = False


class SalesChatStreamError(BaseModel):
    """The ``data:`` payload of an ``error`` frame: the turn failed, nothing stored."""

    code: str
    status: int
    message: str
    detail: str


class SalesChatStreamFrame(BaseModel):
    """One SSE frame of the sales-chat stream, as the client reads it.

    The wire is ``event: <kind>`` + ``data: <json>`` (``text/event-stream``);
    this model types the pair: ``event`` is the SSE event name and ``data`` is
    that event's payload — a ``text`` fragment for ``delta``, the STORED
    message (``SalesChatMessageOut``) for ``done``, the failure for ``error``.
    Declared as the route's ``response_model`` so the stream is a typed
    contract like its JSON sibling: FastAPI skips serialisation for a returned
    ``StreamingResponse``, so this changes only the published schema, never
    the frames on the wire.
    """

    event: Literal["delta", "done", "error"]
    data: SalesChatStreamDelta | SalesChatMessageOut | SalesChatStreamError


@router.post(
    "/sales-chat/threads/{thread_id}/messages/stream",
    response_model=SalesChatStreamFrame,
    dependencies=_GATE,
)
async def stream_sales_chat_message(
    thread_id: uuid.UUID, body: SalesChatMessageSendRequest, ctx: AnalyticsAICtx
) -> StreamingResponse:
    """The same turn as ``POST .../messages``, delivered while it is being written.

    Why: on a measured production turn the answer was finished at 4.2 s but the person saw
    nothing until 6.3 s, because nothing left the server until the whole completion had arrived,
    been validated and been committed. OpenAI's latency guide is explicit that streaming does not
    shorten an answer, it moves what the reader waits for onto the first token — 1.76 s on that
    same trace. So the write-out round hands every fragment here, and the frames are:

    * ``event: delta`` — a piece of the answer, shown as it arrives;
    * ``event: done`` — the STORED message as JSON. Always the authority: if the numbers gate
      changed the draft, this is the corrected text, and a client replaces what it was showing
      rather than keeping a number the server refused;
    * ``event: error`` — the turn failed; nothing was stored, the same shape as the JSON route.

    The answer is persisted exactly once, by the turn, whether or not anyone is still listening:
    a client that closes the tab loses the picture, never the record or the cost row.
    """
    queue: asyncio.Queue = asyncio.Queue()

    async def on_delta(text: str) -> None:
        await queue.put(("delta", {"text": text, "validated": False}))

    async def run() -> None:
        try:
            async with turn_session(ctx.tenant_id) as session:
                thread = await chat_service.get_thread(session, ctx, thread_id)
                user_row, created = await chat_service.append_user_message(
                    session,
                    ctx,
                    thread,
                    content=body.content,
                    idempotency_key=body.idempotency_key,
                )
                await session.commit()
                await bind_tenant(session, ctx.tenant_id)
                if not created:
                    reply = await chat_service.get_assistant_reply_for(
                        session, ctx, thread, user_seq=user_row.sequence_no
                    )
                    # A failed turn replayed under its key is a retry (see the
                    # JSON route): fall through and re-run it instead of
                    # streaming the failed row back as a done frame.
                    if chat_service.replay_in_progress(reply):
                        raise ConflictError(
                            "this turn is still generating; retry the same key shortly",
                            details={"reason": "turn_in_progress"},
                        )
                    if reply is not None and not await chat_service.replay_is_retryable(
                        session, ctx, thread, user_row=user_row, reply=reply
                    ):
                        await queue.put(
                            (
                                "done",
                                SalesChatMessageOut.model_validate(reply).model_dump(mode="json"),
                            )
                        )
                        return
                turn = await AssistantTurnService().run(
                    session,
                    ctx,
                    thread,
                    await _chat_turn_input(session, ctx, thread, body),
                    on_delta=on_delta,
                )
                await queue.put(
                    (
                        "done",
                        SalesChatMessageOut.model_validate(turn.message).model_dump(mode="json"),
                    )
                )
        except Exception as exc:  # noqa: BLE001 - the client must be told, not left hanging
            logger.warning("chat.stream_failed tenant=%s", ctx.tenant_id, exc_info=True)
            # The reason, not the class name: a spent budget answered the owner with
            # «AIBudgetExhaustedError» on the screen while the log named the cause. A
            # DomainError already carries a code, a status and a sentence written for
            # the merchant, so the frame carries them; anything else stays internal.
            await queue.put(
                (
                    "error",
                    {
                        "code": getattr(exc, "code", "internal_error"),
                        "status": getattr(exc, "http_status", 500),
                        "message": getattr(exc, "message", None)
                        or "assistant turn failed; retry is available",
                        "detail": type(exc).__name__,
                    },
                )
            )
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())

    async def frames():
        # Open the pipe before the model has written anything. An edge that holds a response until
        # it has bytes to forward would otherwise push the first word back to the end of the answer
        # however early the model writes it — measured on fihrist.world: 21 delta frames that all
        # landed at 6.19 s. A comment frame is ignored by every SSE client and is what flips a proxy
        # into streaming mode, and the same frame keeps a slow round's connection alive.
        yield ": ping\n\n"
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=1.0)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                kind, payload = item
                yield f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        finally:
            # The reader went away (closed tab, navigated off). The turn still owns its own
            # session and finishes the write; cancelling here would throw away a paid answer
            # the owner already asked for. Only the delivery stops.
            if not task.done():
                await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        # no-transform: an edge that re-compresses the body buffers it until it has enough to
        # compress, which is exactly the burst this route exists to avoid.
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/sales-chat/threads/{thread_id}/messages/{message_id}/retry",
    response_model=SalesChatMessageOut,
    dependencies=_GATE,
)
async def retry_sales_chat_message(
    thread_id: uuid.UUID, message_id: uuid.UUID, ctx: AnalyticsAICtx
) -> SalesChatMessageOut:
    async with turn_session(ctx.tenant_id) as session:
        thread = await chat_service.get_thread(session, ctx, thread_id)
        return SalesChatMessageOut.model_validate(
            await retry_chat_turn(session, ctx, thread, message_id=message_id)
        )
