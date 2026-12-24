"""A spoken turn, answered by the assistant the shop already has.

This is the whole of the voice module's claim on the brain: it resolves the
conversation the voice session belongs to, writes what the caller said into it,
and hands the turn to ``AssistantTurnService`` with ``modality=live_voice``.
Nothing here decides which agent answers, which tools exist or what a number
means — voice contributes the carrier, the assistant contributes the thinking.

Same as the text route, the question is committed BEFORE the model is called, so
a dropped call leaves a durable question and a retryable answer instead of a
silent hole.

Marketing parity: a spoken turn reaches the same si_marketing /
si_marketing_control tools as chat (modality=LIVE_VOICE -> spoken ->
channel="voice" bound server-side around the run). Voice reads, requests,
prepares, and read-back-confirms single reversible controls exactly like
chat; the one narrowing lives in the Marketing Control service, not here:
voice alone never approves content and never confirms takedown, resume,
or a bulk cancel — those wait for screen confirmation.
"""

from __future__ import annotations

import logging

from app.core.db import bind_tenant
from app.core.errors import ConflictError, ValidationError
from app.modules.ai.assistant.contracts import LIVE_VOICE, AssistantTurnInput, AssistantTurnResult
from app.modules.ai.assistant.service import AssistantTurnService
from app.modules.ai.chat import service as chat_service
from app.modules.voice.application.session_thread import ensure_session_thread
from app.modules.voice.application.transcript_sync import (
    VOICE_MODALITY,
    TurnMessages,
    record_voice_turn,
    stamp_voice_messages,
)

logger = logging.getLogger(__name__)


async def run_voice_turn(
    session,
    ctx,
    *,
    session_id,
    text: str,
    idempotency_key: str | None = None,
    visual_ref=None,
    on_tool_result=None,
    on_delta=None,
    prefetched_context: str | None = None,
    prefetched_numbers: tuple[str, ...] = (),
    turn_metrics: dict | None = None,
) -> AssistantTurnResult:
    """Answer one spoken turn on the thread its voice session belongs to.

    ``text`` is the transcript the caller's words produced; an empty one is
    refused rather than sent to the model, because a turn with no question would
    still cost a paid call and produce an answer nobody asked for.
    """
    if not (text or "").strip():
        raise ValidationError("a spoken turn needs an intelligible transcript")

    # BUG 1 (live, 2026-12-05): ensure_session_thread returns the thread's UUID,
    # not the row — every collaborator below (append_user_message, the runtime,
    # get_assistant_reply_for) reads thread.id. Passing the UUID straight through
    # crashed every spoken turn at the advisory lock with
    # AttributeError: 'UUID' object has no attribute 'id', so the voice agent
    # could never reach any store data. Resolve the id to the row first.
    thread_id = await ensure_session_thread(session, ctx, session_id=session_id)
    thread = await chat_service.get_thread(session, ctx, thread_id)
    user_row, created = await chat_service.append_user_message(
        session,
        ctx,
        thread,
        content=text.strip(),
        idempotency_key=idempotency_key,
        # Stamped at birth: this row is a voice transcript from its first
        # commit, so the retention purge can see it even if the turn's
        # bookkeeping below never lands.
        input_modality=VOICE_MODALITY,
        voice_session_id=session_id,
        transcript_status="final",
    )
    await session.commit()
    # COMMIT ends the transaction-local RLS binding; everything below reads
    # FORCE-RLS tables, so re-bind before the replay lookup or the turn.
    await bind_tenant(session, ctx.tenant_id)
    if not created:
        reply = await chat_service.get_assistant_reply_for(
            session, ctx, thread, user_seq=user_row.sequence_no
        )
        if chat_service.replay_in_progress(reply):
            raise ConflictError(
                "this turn is still generating; retry the same key shortly",
                details={"reason": "turn_in_progress"},
            )
        if reply is not None:
            # Replayed key: the answer already exists. Running it again would
            # double-bill the gateway for the same spoken question.
            return AssistantTurnResult(
                thread_id=thread.id,
                agent_id=getattr(thread, "agent_id", None),
                assistant_message_id=reply.id,
                content=reply.content or "",
                status=reply.status,
                modality=LIVE_VOICE,
                message=reply,
            )

    # The card on the owner's screen, resolved fresh under this caller's
    # permissions. A card from another shop, or a deck this caller may not
    # read, resolves to None and the turn runs exactly as before.
    visual_context = None
    visual_image_urls: tuple[str, ...] = ()
    visual_numbers: tuple[str, ...] = ()
    if visual_ref is not None:
        from app.modules.voice.application.visual_context import resolve_visual_context

        resolved = await resolve_visual_context(
            session,
            tenant_id=ctx.tenant_id,
            ref=visual_ref,
            permission_codes=getattr(ctx, "permission_codes", None),
            # Photo -> catalog matching for the MAIN agent only, via the
            # assistant service voice already imports (no new module
            # edge, and nothing flows to the customer agent).
            photo_matcher=AssistantTurnService.match_visual_photo,
        )
        if resolved is not None:
            visual_context = resolved.text
            visual_image_urls = resolved.image_urls
            visual_numbers = resolved.numbers
    result = await AssistantTurnService().run(
        session,
        ctx,
        thread,
        AssistantTurnInput(
            tenant_id=ctx.tenant_id,
            thread_id=thread.id,
            modality=LIVE_VOICE,
            voice_session_id=session_id,
            visual_context=visual_context,
            visual_image_urls=visual_image_urls,
            visual_numbers=visual_numbers,
            prefetched_context=prefetched_context,
            prefetched_numbers=prefetched_numbers,
        ),
        on_tool_result=on_tool_result,
        on_delta=on_delta,
    )
    # The call's own record of the turn. A failure here must not lose the answer the caller is
    # already hearing: the conversation is the record of what was said, this row is the call's
    # bookkeeping of how it arrived.
    #
    # The runtime COMMITS the answer (run_chat_turn), and COMMIT ends the
    # transaction-local RLS binding. Writing the turn row after that without
    # re-binding made its INSERT violate the voice_turns RLS policy at the
    # caller's commit — outside this try — so every spoken turn that had
    # actually fetched its data was replaced by the delegation failure note
    # ("مقدرتش أجيب بيانات", production 2026-12-11 10:56 UTC: assistant.turn
    # succeeded, then voice.delegation_failed on the commit). Re-bind, and
    # flush inside a savepoint so a bookkeeping failure is caught HERE and
    # rolled back alone instead of poisoning the caller's commit.
    try:
        await bind_tenant(session, ctx.tenant_id)
        async with session.begin_nested():
            messages = TurnMessages(
                user_message_id=user_row.id,
                assistant_message_id=getattr(result, "assistant_message_id", None),
            )
            # Both rows stamped in the turn row's own savepoint: a replayed
            # question or a retried answer row that predates stamping is
            # still a transcript the purge can delete.
            await stamp_voice_messages(
                session,
                tenant_id=ctx.tenant_id,
                voice_session_id=session_id,
                messages=messages,
            )
            await record_voice_turn(
                session,
                tenant_id=ctx.tenant_id,
                voice_session_id=session_id,
                messages=messages,
                completion_reason=getattr(result, "status", None),
                latency_breakdown=dict(turn_metrics) if turn_metrics else None,
                interruption_state=(
                    str(turn_metrics.get("interruption_reason"))
                    if turn_metrics and turn_metrics.get("interrupted")
                    else None
                ),
            )
            await session.flush()
    except Exception:  # noqa: BLE001 - the answer outranks the bookkeeping
        logger.warning("voice.turn_row_not_written session=%s", session_id, exc_info=True)
    return result
