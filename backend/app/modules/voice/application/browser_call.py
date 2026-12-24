"""One browser call, wired to the assistant's turn, on the chosen runtime.

``VOICE_RUNTIME`` decides what sits on the other side of the socket
(see ``runtime/selector.py``): ``off`` (the default) refuses the call,
``gpt_live`` is the original GPT-Live session in this process, and
``pipecat`` relays the same frames to the Pipecat pipeline in the
workers process. The turn runner below is shared by both runtimes —
one brain, one tool set, one memory, whichever carrier speaks.

The browser never holds the gateway key. It streams PCM to us over a websocket
(``/voice/sessions/{id}/stream``) and this module is what sits on the other side:
a real provider over the real gateway, a ``LiveCallLoop`` that pumps audio both
ways, and ``ClientDelegationService`` that answers the model's delegations with
the same assistant turn the text path runs.

What the caller said is captured by the loop itself: the gateway sends
``session.input_transcript.delta`` fragments (documented in the live-delegation
guide), and ``TranscriptBuffer`` keeps the pending question apart from a bounded
history, so a delegation is answered with the words that were actually spoken.

Permissions are not a gap: the caller is resolved through ``build_tenant_context``
— the same membership, lifecycle, role-permission and RLS code every HTTP request
uses — so a spoken turn is governed exactly like a typed one.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from app.modules.identity.deps import build_tenant_context_for_user
from app.modules.voice.application.client_delegation import ClientDelegationService
from app.modules.voice.application.live_loop import LiveCallLoop
from app.modules.voice.application.prefetch import VoicePrefetch
from app.modules.voice.runtime.gpt_live import GptLiveConfig, GptLiveProvider, GptLiveUnavailable
from app.modules.voice.runtime.gpt_live_transport import transport_factory

logger = logging.getLogger(__name__)

AudioSender = Callable[[bytes], Awaitable[None]]
#: A spoken turn told to the browser, so the caller can read what was heard.
TranscriptSender = Callable[[dict], Awaitable[None]]

#: The path a streamed turn is evaluated under. It is not a recovery path, so a
#: suspended shop cannot keep talking through an already-open socket.
STREAM_PATH = "/api/v1/voice/sessions/stream"


async def build_browser_call(
    *,
    session_id,
    tenant_id,
    user_id,
    send_audio: AudioSender,
    config: dict | None = None,
    send_transcript: TranscriptSender | None = None,
):
    """Open the chosen runtime's session and return the call, started.

    ``off`` and an unrecognised ``VOICE_RUNTIME`` refuse here, before any
    provider is touched — GPT-Live stays in code, disabled, until an
    operator sets ``VOICE_RUNTIME=gpt_live``.
    """
    from app.modules.voice.runtime.selector import VoiceRuntime, require_voice_runtime

    runtime = require_voice_runtime()
    if runtime is VoiceRuntime.PIPECAT:
        from app.modules.voice.application.pipecat_relay import build_pipecat_call

        return await build_pipecat_call(
            session_id=session_id,
            tenant_id=tenant_id,
            user_id=user_id,
            send_audio=send_audio,
            send_transcript=send_transcript,
            # The shop's carrier config (dialect/shop/greeting) the router
            # resolved. It used to be computed and then dropped here, so
            # every Pipecat call greeted in fixed فصحى whatever the shop.
            voice_config=(config or {}).get("pipecat"),
        )
    live_config = GptLiveConfig.from_settings()
    if live_config is None:
        raise GptLiveUnavailable("no gateway key is configured for voice")

    provider = GptLiveProvider(live_config, transport_factory=transport_factory)
    # Prefetch at session start + speculation on partial transcripts:
    # read-only tenant-context preparation overlaps session setup and the
    # caller's speech, so a delegation starts at the model.
    prefetch = VoicePrefetch(_prepare_context(tenant_id, user_id))
    # The card on the owner's screen, shared between the loop (which receives
    # focus frames) and the turn runner (which resolves them into facts).
    visual: dict = {"ref": None}
    delegations = ClientDelegationService(
        provider,
        _turn_runner(session_id, tenant_id, user_id, send_transcript, visual, prefetch),
    )
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=_sync_sink(send_audio),
        on_partial_transcript=_partial_sender(send_transcript),
        on_visual_context=lambda ref: visual.update(ref=ref),
        on_speculative_partial=prefetch.speculate,
    )
    prefetch.warm()
    await loop.start(voice_session_id=session_id, config=config or {})
    return loop


def _prepare_context(tenant_id, user_id):
    """Read-only preparation: resolve identity/permissions ahead of need."""

    async def prepare():
        from app.core.db import bind_tenant, get_sessionmaker

        async with get_sessionmaker()() as session:
            ctx = await build_tenant_context_for_user(
                session,
                user_id=uuid.UUID(str(user_id)),
                tenant_id=uuid.UUID(str(tenant_id)),
                path=STREAM_PATH,
            )
            # Bounded measured snapshot, built while the owner speaks so
            # the brain can answer headline questions in ONE round. Same
            # governed reads/permissions as the tools; a failure here is
            # preparation lost, never the call.
            snapshot = None
            try:
                await bind_tenant(session, uuid.UUID(str(tenant_id)))
                from app.modules.ai.assistant.service import AssistantTurnService

                snapshot = await AssistantTurnService.build_prefetch_snapshot(
                    session,
                    uuid.UUID(str(tenant_id)),
                    actor_permissions=getattr(ctx, "permission_codes", None),
                    user_id=uuid.UUID(str(user_id)),
                )
            except Exception:  # noqa: BLE001 - prefetch never costs the call
                logger.debug("voice.snapshot_prefetch_failed", exc_info=True)
            return ctx, snapshot

    return prepare


async def _partial(send_transcript: TranscriptSender | None, role: str, text: str) -> None:
    """Hand one interim caption to the browser. Never fails the call.

    The frame carries ``status: "partial"`` so the UI renders it as a live caption,
    never as a saved message. Partials go over the socket only — nothing here
    writes to the thread; ``transcript_sync`` remains the only writer of final turns.
    """
    if send_transcript is None or not (text or "").strip():
        return
    try:
        await send_transcript(
            {"type": "transcript", "status": "partial", "role": role, "text": text}
        )
    except Exception:  # noqa: BLE001 - the answer matters more than the caption
        logger.debug("voice.partial_transcript_send_failed role=%s", role, exc_info=True)


def _partial_sender(send_transcript: TranscriptSender | None):
    """The loop's partial callback, bound to this call's socket sender (or None)."""

    async def send(role: str, text: str) -> None:
        await _partial(send_transcript, role, text)

    return send


async def _tell(
    send_transcript: TranscriptSender | None,
    role: str,
    text: str,
    blocks: list | None = None,
) -> None:
    """Hand one line of the conversation to the browser. Never fails the turn.

    The call screen used to show an orb and nothing else: the caller spoke, heard an answer, and
    had no idea what the assistant thought it heard. The socket carries the line as a JSON text
    frame. A socket that already went away must not turn a spoken answer into an error, so a
    failed send is dropped.
    """
    if send_transcript is None or not (text or "").strip():
        return
    try:
        frame = {"type": "transcript", "status": "final", "role": role, "text": text}
        if blocks is not None:
            # The same stored blocks the chat turn carries (kpi/chart/...),
            # so a spoken analytics answer renders its chart on the call
            # screen exactly as the typed one does in the thread.
            frame["blocks"] = blocks
        await send_transcript(frame)
    except Exception:  # noqa: BLE001 - the answer matters more than the caption
        logger.debug("voice.transcript_send_failed role=%s", role, exc_info=True)


#: Background visual-focus lookups, held so they are not garbage
#: collected mid-flight; each removes itself when done.
_visual_focus_tasks: set = set()


async def _focus_visual_card(tenant_uuid, answer: str, send_transcript) -> None:
    """Focus the named product/supplier card, off the speech path."""
    try:
        from app.core.db import bind_tenant, get_sessionmaker
        from app.modules.voice.application.visual_context import find_visual_focus

        async with get_sessionmaker()() as session:
            await bind_tenant(session, tenant_uuid)
            focus = await find_visual_focus(session, tenant_id=tenant_uuid, answer=answer)
        if focus is not None:
            await send_transcript(
                {"type": "visual_focus", "deck": focus.deck, "item_id": focus.item_id}
            )
    except Exception:  # noqa: BLE001 — a card never costs the answer
        logger.debug("voice.visual_focus_send_failed", exc_info=True)


def _turn_runner(
    session_id,
    tenant_id,
    user_id,
    send_transcript: TranscriptSender | None = None,
    visual: dict | None = None,
    prefetch: VoicePrefetch | None = None,
):
    """Answer a delegation with the same assistant turn the text route runs.

    The caller was resolved once, over HTTP, when the ticket was minted; here that
    identity is resolved AGAIN through ``build_tenant_context`` — the same
    membership, lifecycle, role-permission and RLS code the rest of the API uses —
    so a spoken turn is governed by the same rules as a typed one and not by a
    second, weaker copy of them. A user who lost access between the ticket and the
    answer is refused by that same gate.
    """

    # One turn at a time per call, enforced here and not hoped for
    # from the carrier: a barge-in cancels the previous turn task,
    # but cancellation is not completion — the cancelled turn is
    # still unwinding its session/commit while the next turn starts
    # its own, and both write the same thread. That overlap is the
    # asyncpg concurrent-session failure that lost a complete
    # spoken answer (2026-12-19). The lock makes the new turn wait
    # for the old one's session to actually close; speech already
    # stopped at barge-in, so nothing audible waits on it.
    import asyncio as _asyncio

    _turn_lock = _asyncio.Lock()

    async def run(
        transcript: str,
        idempotency_key: str,
        *,
        on_partial=None,
        on_delta=None,
        turn_metrics: dict | None = None,
    ) -> str:
        async with _turn_lock:
            return await _run_locked(
                transcript,
                idempotency_key,
                on_partial=on_partial,
                on_delta=on_delta,
                turn_metrics=turn_metrics,
            )

    async def _run_locked(
        transcript: str,
        idempotency_key: str,
        *,
        on_partial=None,
        on_delta=None,
        turn_metrics: dict | None = None,
    ) -> str:
        if not (transcript or "").strip():
            return ""
        await _tell(send_transcript, "user", transcript)
        from app.core.db import bind_tenant, get_sessionmaker
        from app.modules.ai.budget import SHORT_TRANSACTION_FLAG
        from app.modules.voice.application.assistant_turn import run_voice_turn

        tenant_uuid = uuid.UUID(str(tenant_id))
        async with get_sessionmaker()() as session:
            # A spoken turn's transaction stays open while the model streams, and the
            # budget reservation takes an advisory lock that lives until that
            # transaction ends. Left as is, a second turn of the same shop waits out
            # BUDGET_LOCK_WAIT_SECONDS and fails on a rate limit it did not earn. The
            # mark makes the reservation take its own short transaction instead.
            session.sync_session.info[SHORT_TRANSACTION_FLAG] = True
            prepared = await prefetch.get() if prefetch is not None else None
            ctx, snapshot = prepared if isinstance(prepared, tuple) else (prepared, None)
            if ctx is not None:
                # Prepared seconds ago under the same gates; rebind it to
                # this turn's session (the prepared session is closed).
                ctx.session = session
            else:
                ctx = await build_tenant_context_for_user(
                    session,
                    user_id=uuid.UUID(str(user_id)),
                    tenant_id=tenant_uuid,
                    path=STREAM_PATH,
                )
            # The RLS binding is transaction-local to the session that built
            # the context. A prefetched context was built in a session that
            # is now closed, so this turn's fresh session has NO binding and
            # FORCE-RLS tables are invisible in it — the voice_sessions row
            # itself reads as missing and every delegation dies with
            # "voice session not found" before any data is fetched
            # (production 2026-12-11 19:01 UTC, four delegations, turn_ms
            # ~170). Bind THIS session, whichever path produced the ctx.
            await bind_tenant(session, tenant_uuid)
            result = await run_voice_turn(
                session,
                ctx,
                session_id=session_id,
                text=transcript,
                idempotency_key=idempotency_key,
                visual_ref=(visual or {}).get("ref"),
                on_tool_result=on_partial,
                on_delta=on_delta,
                prefetched_context=snapshot[0] if snapshot else None,
                prefetched_numbers=snapshot[1] if snapshot else (),
                turn_metrics=turn_metrics,
            )
            if turn_metrics is not None:
                # The carrier's post-turn metrics merge into this turn's
                # row by assistant message id (turn_metrics module).
                turn_metrics["assistant_message_id"] = (
                    str(result.assistant_message_id)
                    if getattr(result, "assistant_message_id", None)
                    else None
                )
            answer = str(result.content or "")
            stored_blocks = getattr(result.message, "structured_content", None) or []
            try:
                await session.commit()
            except Exception:  # noqa: BLE001 - the answer is already durable
                # run_chat_turn committed the answer itself; this commit only
                # carries the call's bookkeeping (the voice_turns row). When
                # it failed (RLS, 2026-12-11) the exception replaced a real,
                # data-backed answer with the delegation failure note. Roll
                # the bookkeeping back and still speak the answer.
                logger.warning(
                    "voice.turn_bookkeeping_commit_failed session=%s",
                    session_id,
                    exc_info=True,
                )
                await session.rollback()
            await _tell(send_transcript, "assistant", answer, blocks=list(stored_blocks))
            # Reverse direction: when the answer is about exactly one named
            # product/supplier, focus its card on the owner's screen. Only
            # when the owner has no card focused — a closed deck, an open
            # but empty/loading one, or no screen state at all. The owner's
            # own focus wins. This runs in the BACKGROUND on its own
            # session: the card lookup used to sit between the answer and
            # its first spoken word, and with streamed speech it would
            # still delay the tail. A card never costs the answer.
            visual_ref = (visual or {}).get("ref")
            owner_focused = visual_ref is not None and visual_ref.item_id is not None
            if send_transcript is not None and not owner_focused and answer:
                import asyncio

                task = asyncio.create_task(
                    _focus_visual_card(tenant_uuid, answer, send_transcript),
                    name="voice-visual-focus",
                )
                _visual_focus_tasks.add(task)
                task.add_done_callback(_visual_focus_tasks.discard)
            return answer

    # Read-only preparation hooks for the carrier: speculate on an
    # interim transcript, renew after a turn. Pipecat never wired
    # either, so its prefetch warmed once at call open and expired
    # 60 s into every long call (2026-12-19).
    if prefetch is not None:
        if getattr(prefetch, "speculate", None) is not None:
            run.speculate = prefetch.speculate  # type: ignore[attr-defined]
        if getattr(prefetch, "warm", None) is not None:
            run.renew = prefetch.warm  # type: ignore[attr-defined]
    return run


def _sync_sink(send_audio: AudioSender):
    """The loop hands audio to a sync sink; the websocket send is async.

    The frame is queued on the running loop instead of blocking the pump, so one
    slow client cannot stall the call's audio path.
    """
    import asyncio

    def sink(pcm: bytes) -> None:
        try:
            asyncio.get_running_loop().create_task(send_audio(pcm))
        except RuntimeError:  # pragma: no cover - no loop means no call
            pass

    return sink
