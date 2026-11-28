"""One browser call: the socket to GPT-Live, wired to the assistant's turn.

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

from app.modules.voice.application.client_delegation import (
    ClientDelegationService,
    TurnRequest,
)
from app.modules.voice.application.live_loop import LiveCallLoop
from app.modules.voice.application.spoken_turns import TurnLedger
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
) -> LiveCallLoop:
    """Open the gateway session and return a loop already started on it."""
    live_config = GptLiveConfig.from_settings()
    if live_config is None:
        raise GptLiveUnavailable("no gateway key is configured for voice")

    provider = GptLiveProvider(live_config, transport_factory=transport_factory)
    # ONE ledger for the call: the delegation begins each turn on it, the assistant turn reads it
    # to see whether that turn is still wanted, and the loop drops the turn on a barge-in.
    ledger = TurnLedger()
    delegations = ClientDelegationService(
        provider,
        _turn_runner(session_id, tenant_id, user_id, send_transcript, ledger),
        call_id=str(session_id),
        ledger=ledger,
    )
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=_sync_sink(send_audio),
    )
    await loop.start(voice_session_id=session_id, config=config or {})
    return loop


async def _tell(send_transcript: TranscriptSender | None, role: str, text: str) -> None:
    """Hand one line of the conversation to the browser. Never fails the turn.

    The call screen used to show an orb and nothing else: the caller spoke, heard an answer, and
    had no idea what the assistant thought it heard. The socket carries the line as a JSON text
    frame. A socket that already went away must not turn a spoken answer into an error, so a
    failed send is dropped.
    """
    if send_transcript is None or not (text or "").strip():
        return
    try:
        await send_transcript({"type": "transcript", "role": role, "text": text})
    except Exception:  # noqa: BLE001 - the answer matters more than the caption
        logger.debug("voice.transcript_send_failed role=%s", role, exc_info=True)


def _turn_runner(
    session_id,
    tenant_id,
    user_id,
    send_transcript: TranscriptSender | None = None,
    ledger: TurnLedger | None = None,
):
    """Answer a delegation with the same assistant turn the text route runs.

    The caller was resolved once, over HTTP, when the ticket was minted; here that
    identity is resolved AGAIN through ``build_tenant_context`` — the same
    membership, lifecycle, role-permission and RLS code the rest of the API uses —
    so a spoken turn is governed by the same rules as a typed one and not by a
    second, weaker copy of them. A user who lost access between the ticket and the
    answer is refused by that same gate.

    The turn arrives with the id the delegation minted for it and goes down the
    same ledger, so the answer can be recognised as stale before it is spoken.
    """

    async def run(request: TurnRequest) -> str:
        if not (request.transcript or "").strip():
            return ""
        await _tell(send_transcript, "user", request.transcript)
        from app.core.db import get_sessionmaker
        from app.modules.ai.budget import SHORT_TRANSACTION_FLAG
        from app.modules.identity.deps import build_tenant_context_for_user
        from app.modules.voice.application.assistant_turn import run_voice_turn

        tenant_uuid = uuid.UUID(str(tenant_id))
        async with get_sessionmaker()() as session:
            # A spoken turn's transaction stays open while the model streams, and the
            # budget reservation takes an advisory lock that lives until that
            # transaction ends. Left as is, a second turn of the same shop waits out
            # BUDGET_LOCK_WAIT_SECONDS and fails on a rate limit it did not earn. The
            # mark makes the reservation take its own short transaction instead.
            session.sync_session.info[SHORT_TRANSACTION_FLAG] = True
            ctx = await build_tenant_context_for_user(
                session,
                user_id=uuid.UUID(str(user_id)),
                tenant_id=tenant_uuid,
                path=STREAM_PATH,
            )
            result = await run_voice_turn(
                session,
                ctx,
                session_id=session_id,
                text=request.transcript,
                idempotency_key=request.idempotency_key,
                turn=request.turn,
                ledger=ledger,
            )
            await session.commit()
            if result.superseded:
                # The caller asked something else while this one was being answered. The record
                # keeps the work; the audio and the caption do not.
                return ""
            answer = str(result.content or "")
            await _tell(send_transcript, "assistant", answer)
            return answer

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
