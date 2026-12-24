"""The control plane's HTTP surface: open a session, read it, interrupt it, hand it over, close it.

Nothing here carries audio. A browser or a phone asks the control plane for a session, the control
plane decides who the caller is and what they may do, and the media plane then connects with a
provider credential scoped to that one session. The persona is never read from the request body:
it comes from the authenticated principal, which is why a customer cannot ask for the merchant
assistant by sending ``persona: merchant_assistant``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as dt
import json
import logging
import struct
import time
import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitExceededError,
    StorageUnavailableError,
)
from app.modules.ai.routers._deps import require_ai_entitlement
from app.modules.identity.deps import TenantContext, require_permission
from app.modules.voice.application.browser_call import build_browser_call
from app.modules.voice.application.control_registry import live_calls
from app.modules.voice.application.limits import (
    MAX_DURATION_REASON,
    call_opens,
    caller_key,
    cap_reached,
    preview_synth,
    ticket_mints,
)
from app.modules.voice.application.session_events import (
    EVENT_RESUMED,
    EVENT_STARTED,
    emit_session_event,
)
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.session_thread import ensure_session_thread
from app.modules.voice.application.transport import VoiceTransportService
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.infrastructure.sql_store import SqlSessionStore
from app.modules.voice.infrastructure.stream_grants import (
    StreamGrantMissing,
    StreamGrantStore,
)
from app.modules.voice.runtime.gpt_live import GptLiveProtocolError, GptLiveUnavailable
from app.modules.voice.runtime.livekit import MediaPlaneUnavailable
from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable
from app.modules.voice.runtime.stream_ticket import (
    StreamTicketInvalid,
    StreamTicketIssuer,
    StreamTicketUnavailable,
)
from app.modules.voice.security.capabilities import ChannelType

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice", tags=["voice"])


# A voice session is opened by a signed-in shop user; the capability resolver then narrows the
# scopes to what that user already holds, so this dependency is the floor, not the ceiling.
# Opening a voice session is opening the assistant, so it asks for the same permission the text
# assistant asks for (``AnalyticsAICtx`` in app/modules/ai/routers/_deps.py). It used to require
# ``orders:read``, which meant an employee allowed to see analytics but not orders could type to
# the assistant and not speak to it — one assistant, two different doors. What the session may
# then READ is decided per tool by the capability scopes, never by this gate.
# The permission alone was the whole gate, and it is not the whole gate on the other door: the
# text assistant also asks the plan whether it allows AI at all (``AnalyticsAICtx`` carries
# ``require_ai_entitlement``). Without it a shop with no AI subscription could open a paid
# voice session and spend model budget, which is exactly what the entitlement exists to stop.
async def _voice_gate(
    ctx: Annotated[TenantContext, Depends(require_permission("analytics:read"))],
    _entitled: Annotated[None, Depends(require_ai_entitlement())] = None,
) -> TenantContext:
    """Both gates, composed — because FastAPI keeps only ONE ``Depends`` from an Annotated alias.

    Declared as two ``Depends`` on the alias, the permission gate silently vanished from the
    route's dependency tree: the AI entitlement was enforced and ``analytics:read`` was not, so
    any signed-in user of a shop with the AI plan could open, interrupt and close calls. A
    composed dependency puts both in the tree, where a test can see them.
    """
    return ctx


VoiceCtx = Annotated[TenantContext, Depends(_voice_gate)]


def _require_ai_not_killed(surface: str) -> None:
    """AI_KILL_SWITCH stops NEW live voice work, never the exits.

    Opening a session, minting its stream ticket/transport, previewing a
    voice and connecting the audio socket are all doors to a paid model
    session, so each refuses while the switch is engaged — the switch
    previously covered only gateway chat/embed calls, and voice kept
    billing through an incident. Read/interrupt/handoff/close stay open:
    an emergency stop must never trap a call that is already live.
    """
    from app.core.ai_kill_switch import enforce_ai_kill_switch

    enforce_ai_kill_switch(surface)


class StartSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: ChannelType = ChannelType.WEB_VOICE
    # The caller's own retry key (a phone leg id, a browser tab id). Two requests with the same key
    # return the same session instead of billing a second call.
    client_key: str | None = Field(default=None, max_length=128)
    # The conversation the merchant is already in. Given, the spoken turns join it instead of
    # opening a second conversation; omitted, the session opens its own thread as before.
    thread_id: uuid.UUID | None = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID
    tenant_id: uuid.UUID
    #: The conversation the spoken turns land in.
    #:
    #: The session owns a thread from its first second, but the id was never told to the client, so
    #: a call started from an empty screen wrote its transcript into a conversation the merchant
    #: could not open: the screen stayed empty, the sidebar did not move. The client adopts this id
    #: the moment the call connects.
    thread_id: uuid.UUID | None = None
    persona: str
    state: str
    scopes: list[str]
    trace_id: str
    last_completed_turn: int


class CloseSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=120)


def _manager(ctx: TenantContext) -> VoiceSessionManager:
    return VoiceSessionManager(SqlSessionStore(ctx.session))


async def _authorized(ctx: TenantContext, session_id: uuid.UUID):
    """A session id from another shop answers exactly like an id that never existed."""
    try:
        return await _manager(ctx).for_tenant(session_id, ctx.tenant_id)
    except PermissionDeniedError as exc:
        raise NotFoundError("voice session not found") from exc


def _respond(record, *, thread_id: uuid.UUID | None = None) -> SessionResponse:  # type: ignore[no-untyped-def]
    return SessionResponse(
        session_id=record.session_id,
        tenant_id=record.tenant_id,
        thread_id=thread_id,
        persona=record.persona.value,
        state=record.state.value,
        scopes=sorted(record.capability.scopes),
        trace_id=record.trace_id,
        last_completed_turn=record.last_completed_turn,
    )


@router.post("/sessions", response_model=SessionResponse, status_code=201)
async def start_session(ctx: VoiceCtx, body: StartSessionRequest) -> SessionResponse:
    _require_ai_not_killed("voice:session_start")
    manager = _manager(ctx)
    # A replayed browser key reopens the call that is already running; a fresh key starts one.
    # The rest of the platform is told which, in the same commit that opens the call, so a live
    # call count and an "a call began" notification do not have to poll the voice tables.
    existing = await manager.find_open(ctx.tenant_id, body.client_key)
    if existing is None:
        # A new call, not a replay of one already running. Both ceilings are checked here, before
        # anything paid exists: how often this person may open a call, and how many calls the shop
        # may have live at once. A refused request never creates a session to clean up later.
        if not call_opens.allow(caller_key(ctx.tenant_id, ctx.user.id)):
            raise RateLimitExceededError("too many voice calls opened in the last minute")
        live = await manager.live_count(ctx.tenant_id)
        if cap_reached(live):
            logger.info("voice.call_cap_reached tenant=%s live=%s", ctx.tenant_id, live)
            raise RateLimitExceededError(
                "this shop already has the maximum number of live voice calls"
            )
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=ctx.user.id,
        tenant_id=ctx.tenant_id,
        workspace_id=ctx.workspace_id,
        held_scopes=frozenset(ctx.permission_codes),
        channel=body.channel,
        client_key=body.client_key,
    )
    # The session owns a conversation from its first second: a spoken turn needs a thread to land
    # in, and a session that connects and stays silent must still be resumable. Idempotent, so a
    # client_key replay returns the thread the first request opened.
    thread_id = await ensure_session_thread(
        ctx.session, ctx, session_id=record.session_id, thread_id=body.thread_id
    )
    resumed = existing is not None and existing.session_id == record.session_id
    await emit_session_event(
        ctx.session,
        tenant_id=ctx.tenant_id,
        voice_session_id=record.session_id,
        state=record.state.value,
        event=EVENT_RESUMED if resumed else EVENT_STARTED,
    )
    return _respond(record, thread_id=thread_id)


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def read_session(ctx: VoiceCtx, session_id: uuid.UUID) -> SessionResponse:
    return _respond(await _authorized(ctx, session_id))


@router.post("/sessions/{session_id}/interrupt", response_model=SessionResponse)
async def interrupt_session(ctx: VoiceCtx, session_id: uuid.UUID) -> SessionResponse:
    """Stop the assistant, in the record and in the call itself.

    The stored state alone was not enough: the model kept talking after a successful interrupt
    because the loop lives in another task and nobody told it. The registry is asked first, and a
    call held by another replica simply is not found - the record still moves.
    """
    await _authorized(ctx, session_id)
    await live_calls.interrupt(session_id)
    return _respond(await _manager(ctx).interrupt(session_id, tenant_id=ctx.tenant_id))


@router.post("/sessions/{session_id}/handoff", response_model=SessionResponse)
async def hand_off_session(ctx: VoiceCtx, session_id: uuid.UUID) -> SessionResponse:
    """Hand the call to a person, in the record and in the call.

    A stored HANDOFF_PENDING with a talking assistant is the failure this closes: the registry is
    asked to silence the live call before the record moves, so the staff member who picks up is
    not talking over the shop's assistant.
    """
    await _authorized(ctx, session_id)
    await live_calls.handoff(session_id)
    return _respond(await _manager(ctx).begin_handoff(session_id, tenant_id=ctx.tenant_id))


@router.post("/sessions/{session_id}/close", response_model=SessionResponse)
async def close_session(
    ctx: VoiceCtx, session_id: uuid.UUID, body: CloseSessionRequest
) -> SessionResponse:
    # Authorize first: a session id from another shop must not hang up that
    # shop's live call on its way to a 404.
    await _authorized(ctx, session_id)
    await live_calls.close(session_id)
    closed, changed = await _manager(ctx).close_if_live(
        session_id, reason=body.reason, tenant_id=ctx.tenant_id
    )
    # The rest of the platform learns a call ended from the same commit that ended it, so a
    # dropped call is not something anyone has to poll for. A close that found the call already
    # closed announces nothing: the tab that died and the finger that pressed hang-up describe
    # one ending, and billing must not hear about two.
    if changed:
        await emit_session_event(
            ctx.session,
            tenant_id=ctx.tenant_id,
            voice_session_id=closed.session_id,
            state=closed.state.value,
            reason=body.reason,
        )
    return _respond(closed)


class TransportResponse(BaseModel):
    """Everything the client needs to join, and nothing about the shop behind the session."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    url: str
    token: str
    room: str
    identity: str
    expires_at: dt.datetime


def _transport() -> VoiceTransportService:
    return VoiceTransportService.from_settings()


@router.post("/sessions/{session_id}/transport", response_model=TransportResponse)
async def open_transport(ctx: VoiceCtx, session_id: uuid.UUID) -> TransportResponse:
    """Open the media path for a session the caller already owns.

    A session from another shop answers 404 exactly like an id that never existed, and a control
    plane with no media plane configured answers 503 rather than a credential that cannot connect.
    """
    _require_ai_not_killed("voice:transport")
    record = await _authorized(ctx, session_id)
    try:
        credential = _transport().issue_for(record)
    except MediaPlaneUnavailable as exc:
        raise StorageUnavailableError("voice media plane is not configured") from exc
    return TransportResponse(
        provider=credential.provider,
        url=credential.url,
        token=credential.token,
        room=credential.room,
        identity=credential.identity,
        expires_at=credential.expires_at,
    )


class StreamTicketResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket: str
    expires_in: int
    path: str


def _stream_issuer() -> StreamTicketIssuer:
    return StreamTicketIssuer.from_settings()


def _call_factory():
    """The call builder; replaced in tests so no test opens a real gateway socket."""
    return build_browser_call


def _grant_store() -> StreamGrantStore:
    return StreamGrantStore.from_settings()


@router.post("/sessions/{session_id}/stream-ticket", response_model=StreamTicketResponse)
async def open_stream_ticket(ctx: VoiceCtx, session_id: uuid.UUID) -> StreamTicketResponse:
    """Mint the one-minute ticket a browser presents on the audio websocket.

    The browser cannot hold the gateway key, so it streams PCM to us and the
    socket to GPT-Live stays on the server. That door is a credential of its own:
    signed with the app secret, bound to this session and this shop, and valid for
    a minute — long enough to open one stream, too short to be worth stealing.
    """
    _require_ai_not_killed("voice:stream_ticket")
    record = await _authorized(ctx, session_id)
    from app.modules.voice.domain.states import session_is_terminal

    if session_is_terminal(record.state):
        # A finished call gets no new door: minting a ticket for it would
        # open a paid provider session on a session that already ended.
        raise ConflictError(f"voice session is already {record.state.value}")
    # No runtime chosen (VOICE_RUNTIME=off, the default) = no door minted:
    # a ticket to a call that will be refused is a lie the screen repeats.
    from app.modules.voice.runtime.selector import require_voice_runtime

    try:
        require_voice_runtime()
    except VoiceRuntimeUnavailable as exc:
        raise StorageUnavailableError(str(exc)) from exc
    # A ticket is a door to a paid provider session, so it is minted at a human rate, not a loop's.
    if not ticket_mints.allow(caller_key(ctx.tenant_id, ctx.user.id)):
        raise RateLimitExceededError("too many stream tickets requested in the last minute")
    try:
        issuer = _stream_issuer()
    except StreamTicketUnavailable as exc:
        raise StorageUnavailableError("voice streaming is not configured") from exc
    # Who the caller is is resolved HERE, once, by the same gate every other
    # endpoint uses; the socket redeems that resolution instead of repeating it.
    jti = await _grant_store().grant(
        session_id=record.session_id, tenant_id=record.tenant_id, user_id=ctx.user.id
    )
    return StreamTicketResponse(
        ticket=issuer.issue(session_id=record.session_id, tenant_id=record.tenant_id, jti=jti),
        expires_in=issuer.ttl_seconds,
        path=f"/api/v1/voice/sessions/{record.session_id}/stream",
    )


# ---------- voice picker (GET /voice/voices, POST /voice/voices/{id}/preview) ----------
#
# The picker offers exactly the GPT-Live catalog — 38 real provider voices, no
# ChatGPT-app names. A preview is one short sample per voice, cached in-process,
# so a voice costs at most one provider call no matter how many owners tap it.
# The synthesis splits in two, because the providers do:
#   * the 6 catalog voices the gateway's speech model (``openai/tts-1``)
#     speaks are synthesised over HTTP through the gateway's v4
#     ``speech-model`` endpoint (see ``_gateway_speech_pcm`` — the gateway
#     has NO REST ``/audio/speech`` at all, and the chat provider is an
#     LLM-only endpoint);
#   * the other 32 GPT-Live-only voices have no HTTP speech model, so
#     their preview opens a live gateway session in that voice, speaks a
#     short prompt to it as caller audio (a live session never speaks
#     without input audio), and collects the PCM it speaks.

#: The fixed sentence every preview speaks: short, Arabic, and the same for every
#: voice, so the picker compares voices instead of sentences.
#: The fixed preview sentence, in the voice's own gender agreement — a feminine
#: voice previewing with "جاهز" would demo the very mismatch this file fixes.
_PREVIEW_TEXT = "أهلاً بيك في متجرك، أنا مساعدك الصوتي، جاهز أساعدك في أي حاجة."
_PREVIEW_TEXT_FEMININE = "أهلاً بيك في متجرك، أنا مساعدتك الصوتية، جاهزة أساعدك في أي حاجة."


def _preview_text(voice_id: str) -> str:
    from app.modules.voice.application.voice_profile import VOICES_BY_ID, Presentation

    voice = VOICES_BY_ID.get(voice_id)
    if voice is not None and voice.presentation is Presentation.FEMININE:
        return _PREVIEW_TEXT_FEMININE
    return _PREVIEW_TEXT


#: The catalog voices the gateway's speech model (``openai/tts-1``) speaks.
#: The gateway carries ``openai/tts-1`` (type ``speech``) and no
#: ``gpt-4o-mini-tts`` — the 2026-12-07 live check proved the old
#: 13-voice set wrong: every TTS-backed preview 400d. ``tts-1`` speaks 9
#: voices; 6 of them are in the 38-voice GPT-Live catalog (``fable``,
#: ``nova`` and ``onyx`` are TTS-only names and never appear in the
#: picker). Every other catalog voice — ballad, verse, marin, cedar
#: included — is GPT-Live-only and previews through the live gateway.
_TTS_VOICES: frozenset[str] = frozenset(
    {
        "alloy",
        "ash",
        "coral",
        "echo",
        "sage",
        "shimmer",
    }
)

#: The gateway's REAL speech API (fix/voice-previews-3, 2026-12-07). The
#: gateway has NO REST ``/v1/audio/speech`` — probed live, every
#: ``/v1/audio/*`` path 404s — so the round-2 fix, which posted
#: OpenAI-shaped JSON to that path, could never speak. The speech API is
#: the AI SDK v4 endpoint: the model travels in the ``ai-model-id``
#: header, the body carries ``text`` (not ``input``), and the audio comes
#: back base64-encoded in a JSON ``{"audio": ...}`` field. Probed live
#: with a dummy key: 401 "Authentication failed" (route exists, protocol
#: version accepted) — without the ``ai-gateway-protocol-version`` header
#: it 400s "Unsupported gateway protocol version".
_GATEWAY_SPEECH_MODEL_URL = "https://ai-gateway.vercel.sh/v4/ai/speech-model"
_GATEWAY_SPEECH_MODEL = "openai/tts-1"
_GATEWAY_PROTOCOL_VERSION = "0.0.1"
_SPEECH_MODEL_SPEC_VERSION = "4"

#: How long a Realtime preview may take to open its session and to speak.
#: Both bound the request the way the TTS client's 30s timeout bounds the
#: HTTP path; a cold preview is a one-time cost per voice (cached 24h).
_PREVIEW_REALTIME_START_TIMEOUT_SECONDS = 10.0
_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS = 20.0
#: The whole Realtime preview — prompt synthesis, open, nudge, prompt
#: stream, collection —
#: inside one budget. Each phase had its own timeout and they stacked: a
#: slow open plus a real-time prompt plus a silent collection held the
#: request (and the per-voice lock) far past any single bound. 40s covers
#: the 10s open, a ~8s spoken prompt and the 20s collection with room to
#: spare; past it the preview fails instead of stacking another wait.
_PREVIEW_REALTIME_OVERALL_TIMEOUT_SECONDS = 40.0
#: How long the collector rests after a non-audio event. A chatty socket
#: (idle/transcript frames arriving instantly) used to spin this loop at
#: full CPU until a deadline — under parallel CI that starved the very
#: timers the deadlines rely on. 20ms is one audio frame: inaudible to the
#: preview, fatal to the spin.
_PREVIEW_NON_AUDIO_PACE_SECONDS = 0.02
#: How long the collector waits after the last audio delta before deciding
#: the model has stopped speaking. The gateway does not promise a turn-end
#: event — it may simply stop sending audio — so a speaking session must
#: end on quiet, not on the 20s budget: a preview that waits out the whole
#: budget after the sentence ended is the slowness the 2026-12-07 live
#: check saw (Pearl ~45s). 1.5s is longer than any inter-word pause in a
#: short sentence and far shorter than the budget.
_PREVIEW_REALTIME_QUIET_SECONDS = 1.5
#: The PCM the gateway streams: 16-bit mono at 24 kHz (``PCM_RATE`` in the
#: live adapter). The WAV header below must name exactly this rate.
_PREVIEW_PCM_RATE = 24000
#: How long a Realtime preview may wait for the FIRST audio after the prompt
#: ends. A model that stays silent past this has nothing to say to the
#: prompt — waiting out the whole 20s budget is the slowness the 2026-12-07
#: live check saw (Realtime voices ~55s). Once audio starts, the quiet
#: rule below (not this deadline) ends the turn.
_PREVIEW_REALTIME_FIRST_AUDIO_SECONDS = 12.0
#: How long after the ``response.create`` nudge an "error" event is treated
#: as the gateway refusing the nudge, not as the session failing. The nudge
#: is speculative — the gateway only documents ``response.create`` for
#: resuming after tool results — so its refusal must not kill a preview
#: the prompt path can still save. The window covers the prompt stream
#: (~7s) plus the first seconds of collection; a real session error after
#: it still fails the preview as before.
_PREVIEW_REALTIME_NUDGE_ERROR_WINDOW_SECONDS = 15.0
#: The TTS voice that speaks the prompt the live model hears. Alloy is a
#: neutral catalog voice; the prompt is input, not the sample — the sample
#: is always the preview voice's own speech.
_PREVIEW_PROMPT_VOICE = "alloy"
#: The input frame the prompt streams in: 20ms of PCM16 mono at 24kHz, the
#: same frame the live loop streams mic audio in. Prompt audio is paced at
#: real-time rate so the gateway's turn detection sees natural speech.
_PREVIEW_PROMPT_FRAME_BYTES = 960
_PREVIEW_PROMPT_FRAME_SECONDS = 0.02
#: Silence after the prompt so the gateway's turn detection sees the turn
#: end and the model answers instead of waiting for more input.
_PREVIEW_PROMPT_TRAILING_SILENCE_SECONDS = 0.8


#: In-process preview cache, keyed by voice id. The audio is the same for every tenant
#: (one fixed sentence), so one entry per voice is the whole cache; a process restart
#: re-generates at most one call per voice.
_PREVIEW_CACHE: dict[str, bytes] = {}


@router.get("/readiness")
async def voice_readiness(ctx: VoiceCtx) -> dict:
    """One checklist proving the voice path before a call tries it.

    Flag on both services (workers presence over Redis), provider config
    refusals named, kill switch, relay bus, frontend origin. Booleans and
    refusal names only — no secret ever leaves through here, and no paid
    session is opened to answer it.
    """
    from app.core.config import get_settings
    from app.modules.voice.application.readiness import (
        build_voice_readiness,
        parse_unit_presence,
    )
    from app.modules.voice.runtime.pipecat_protocol import UNIT_PRESENCE_KEY, make_voice_redis

    presence = None
    redis_reachable = False
    client = make_voice_redis()
    try:
        presence = parse_unit_presence(await client.get(UNIT_PRESENCE_KEY))
        redis_reachable = True
    except Exception:  # noqa: BLE001 - unreachable bus is a check result, not a 500
        logger.warning("voice.readiness_redis_unreachable", exc_info=True)
    finally:
        with contextlib.suppress(Exception):
            await client.aclose()
    return build_voice_readiness(
        get_settings(), unit_presence=presence, redis_reachable=redis_reachable
    )


@router.get("/metrics")
async def voice_metrics(ctx: VoiceCtx, days: int = 7) -> dict:
    """Per-turn latency p50/p95, interruptions and STT confidence, this shop.

    Reads the persisted ``voice_turns.latency_breakdown`` rows the carrier
    now writes — the numbers used to live only in log lines, so "how slow
    is voice" had no answer a screen could show.
    """
    from app.core.db import bind_tenant
    from app.modules.voice.application.turn_metrics import summarize_turn_metrics
    from app.modules.voice.domain.models import VoiceTurnRow

    bounded_days = max(1, min(int(days or 7), 90))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=bounded_days)
    await bind_tenant(ctx.session, ctx.tenant_id)
    rows = (
        (
            await ctx.session.execute(
                select(VoiceTurnRow.latency_breakdown).where(
                    VoiceTurnRow.tenant_id == ctx.tenant_id,
                    VoiceTurnRow.started_at >= since,
                    VoiceTurnRow.latency_breakdown.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return {"days": bounded_days, **summarize_turn_metrics(list(rows))}


@router.get("/voices")
async def list_voices(ctx: VoiceCtx) -> list[dict]:
    """Every voice the provider offers, with the picker line for each."""
    from app.modules.voice.application.voice_profile import VOICE_CATALOG

    return [
        {
            "id": voice.voice_id,
            "label": voice.label,
            "language": voice.language,
            "region": voice.regional_influence,
            "presentation": voice.presentation.value,
        }
        for voice in VOICE_CATALOG
    ]


#: How long a cached preview stays valid. The audio is one fixed sentence per
#: voice, so a day is fine — and a process restart clears the cache anyway.
_PREVIEW_CACHE_TTL_SECONDS = 24 * 60 * 60
#: How long a refused voice stays refused. A voice the providers cannot
#: speak — refused by the TTS endpoint, or silent on the live gateway —
#: must not re-dial the provider on every tap. Ten minutes is long enough
#: to stop a hammering loop and short enough that a fixed voice recovers.
_PREVIEW_UNAVAILABLE_TTL_SECONDS = 10 * 60

#: In-process preview cache, keyed by voice id. The audio is the same for every tenant
#: (one fixed sentence), so one entry per voice is the whole cache; a process restart
#: re-generates at most one call per voice. Keys are catalog-validated, so the
#: cache is naturally bounded at 38 entries, and entries expire after
#: ``_PREVIEW_CACHE_TTL_SECONDS``.
_PREVIEW_CACHE: dict[str, bytes] = {}
_PREVIEW_CACHED_AT: dict[str, float] = {}
#: The upstream content type per cached voice (the TTS endpoint does not always
#: return MP3 — labelling everything ``audio/mpeg`` was a lie). Defaults to
#: ``audio/mpeg`` for entries seeded before this map existed.
_PREVIEW_MEDIA_TYPES: dict[str, str] = {}
#: One lock per voice: without it, concurrent first-taps for one voice each
#: synthesised (thundering herd) and the "at most one provider call" claim was
#: only true for sequential callers. A lock per voice, not one global lock, so
#: a slow synthesis for ``coral`` does not block a preview of ``marin``.
_PREVIEW_LOCKS: dict[str, asyncio.Lock] = {}
#: Voices the TTS endpoint refused, with the monotonic time of the refusal.
_PREVIEW_UNAVAILABLE: dict[str, float] = {}


def _preview_cache_get(voice_id: str) -> bytes | None:
    """A live cached preview, or None (missing or expired)."""
    audio = _PREVIEW_CACHE.get(voice_id)
    if audio is None:
        return None
    cached_at = _PREVIEW_CACHED_AT.get(voice_id)
    if cached_at is None:
        # Seeded directly (tests pre-seed ``_PREVIEW_CACHE`` without a
        # timestamp): treat it as live and stamp it now.
        _PREVIEW_CACHED_AT[voice_id] = time.monotonic()
        return audio
    if time.monotonic() - cached_at >= _PREVIEW_CACHE_TTL_SECONDS:
        _PREVIEW_CACHE.pop(voice_id, None)
        _PREVIEW_CACHED_AT.pop(voice_id, None)
        _PREVIEW_MEDIA_TYPES.pop(voice_id, None)
        return None
    return audio


def _preview_lock(voice_id: str) -> asyncio.Lock:
    lock = _PREVIEW_LOCKS.get(voice_id)
    if lock is None:
        lock = asyncio.Lock()
        _PREVIEW_LOCKS[voice_id] = lock
    return lock


def _require_preview_runtime() -> None:
    """Previews exist only under GPT-Live — cache hits included.

    The catalog is GPT-Live's; with VOICE_RUNTIME=off|pipecat a preview
    refuses honestly instead of serving yesterday's cached sample of a
    disabled runtime (or quietly opening its provider). The route
    checks this BEFORE the cache, and synthesis checks it again.
    """
    from app.modules.voice.runtime.selector import VoiceRuntime, resolve_voice_runtime

    try:
        runtime = resolve_voice_runtime()
    except VoiceRuntimeUnavailable as exc:
        raise StorageUnavailableError(str(exc)) from exc
    if runtime is not VoiceRuntime.GPT_LIVE:
        raise StorageUnavailableError(
            "voice previews belong to the GPT-Live catalog, which is disabled "
            f"(VOICE_RUNTIME={runtime.value})"
        )


async def _synthesize_preview(voice_id: str) -> tuple[bytes, str]:
    """One short sample for ``voice_id``, by whichever provider speaks it.

    Returns ``(audio, media_type)`` — the media type is the upstream's, not a
    hardcoded ``audio/mpeg``. A preview must be the voice, not a stand-in,
    so a voice no provider can speak is reported as unavailable rather than
    faked with another voice.
    """
    _require_preview_runtime()
    if voice_id in _TTS_VOICES:
        return await _synthesize_preview_tts(voice_id)
    return await _synthesize_preview_realtime(voice_id)


def _wav_pcm(wav: bytes) -> bytes:
    """The raw PCM inside a WAV container (the gateway's ``wav`` fallback).

    Walks the RIFF chunks and returns the ``data`` chunk's bytes, so a WAV
    reply becomes the same PCM16 the ``pcm`` reply already is.
    """
    if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise StorageUnavailableError("voice preview failed")
    offset = 12
    while offset + 8 <= len(wav):
        chunk_id = wav[offset : offset + 4]
        chunk_size = int.from_bytes(wav[offset + 4 : offset + 8], "little")
        body_start = offset + 8
        if chunk_id == b"data":
            return wav[body_start : body_start + chunk_size]
        offset = body_start + chunk_size + (chunk_size % 2)
    raise StorageUnavailableError("voice preview failed")


async def _gateway_speech_pcm(text: str, voice: str) -> bytes:
    """PCM16 mono 24kHz speech for ``text`` in ``voice`` via the gateway.

    The call goes to the gateway's v4 ``speech-model`` endpoint with the
    gateway key (``gpt_live_api_key``) — NOT the wavespeed TTS config in
    ``tts_*``: production's TTS config points at wavespeed, whose bare
    ``/audio/speech`` 404s after ~28s, and the gateway itself never served
    ``/v1/audio/speech`` at all. The endpoint answers JSON with the audio
    base64-encoded; ``outputFormat`` ``pcm`` is requested first (raw PCM,
    exactly what the preview pipeline wants) and retried once as ``wav``
    when the gateway refuses the format.
    """
    from app.core.config import get_settings
    from app.core.net_guard import assert_public_url

    settings = get_settings()
    api_key = (getattr(settings, "gpt_live_api_key", "") or "").strip()
    if not api_key:
        raise StorageUnavailableError("voice previews are not configured")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "ai-gateway-protocol-version": _GATEWAY_PROTOCOL_VERSION,
        "ai-model-id": _GATEWAY_SPEECH_MODEL,
        "ai-speech-model-specification-version": _SPEECH_MODEL_SPEC_VERSION,
    }
    url = assert_public_url(_GATEWAY_SPEECH_MODEL_URL)
    for output_format in ("pcm", "wav"):
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    url,
                    json={"text": text, "voice": voice, "outputFormat": output_format},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise StorageUnavailableError("voice preview failed") from exc
        if response.status_code == 400 and output_format == "pcm":
            body = (getattr(response, "text", "") or "").lower()
            if "format" in body:
                logger.warning("voice.preview_pcm_refused voice=%s", voice)
                continue
        if response.status_code >= 400:
            logger.warning("voice.preview_failed voice=%s status=%s", voice, response.status_code)
            raise StorageUnavailableError(f"voice preview is not available for {voice}")
        try:
            audio_b64 = response.json()["audio"]
            audio = base64.b64decode(audio_b64, validate=True)
        except (ValueError, KeyError, TypeError) as exc:
            raise StorageUnavailableError("voice preview failed") from exc
        pcm = _wav_pcm(audio) if audio[:4] == b"RIFF" else audio
        # Silence is not a sample. The Realtime collector already refuses
        # all-zero PCM; this path wrapped empty/silent audio in a WAV header,
        # cached it for 24h and reported success — UI-complete, inaudible.
        if not pcm or not any(pcm):
            logger.warning("voice.preview_silent voice=%s", voice)
            raise StorageUnavailableError(f"voice preview is not available for {voice}")
        return pcm
    raise StorageUnavailableError(f"voice preview is not available for {voice}")


async def _synthesize_preview_tts(voice_id: str) -> tuple[bytes, str]:
    """One short TTS sample for ``voice_id`` through the gateway's speech model.

    The 6 catalog voices ``openai/tts-1`` speaks are synthesised over HTTP
    through the voice gateway — the v4 ``speech-model`` endpoint (see
    ``_gateway_speech_pcm``), which is the gateway's real speech API. The
    old ``/audio/speech`` POST is deleted: the gateway never served it.
    """
    pcm = await _gateway_speech_pcm(_preview_text(voice_id), voice_id)
    return _pcm16_to_wav(pcm), "audio/wav"


def _preview_prompt_text(voice_id: str) -> str:
    """The spoken request the Realtime preview feeds the model.

    A natural Egyptian-Arabic request to say the preview sentence once —
    the same sentence the instructions name, in the voice's own gender
    agreement, so the model hears a request it can answer instead of a
    description it waits on.
    """
    from app.modules.voice.application.voice_profile import VOICES_BY_ID, Presentation

    voice = VOICES_BY_ID.get(voice_id)
    feminine = voice is not None and voice.presentation is Presentation.FEMININE
    verb = "تقولي" if feminine else "تقول"
    return f"ممكن {verb} الجملة دي مرة واحدة بصوتك: «{_preview_text(voice_id)}»"


async def _synthesize_preview_prompt(voice_id: str) -> bytes | None:
    """The spoken prompt the Realtime preview feeds the model, or None.

    Best-effort by design: a prompt that cannot be synthesised must not
    fail a preview the model might still speak to (via the response.create
    nudge or the instructions alone). Any failure — no gateway key, a
    refused endpoint, a timeout — returns None and is logged.
    """
    try:
        return await _gateway_speech_pcm(_preview_prompt_text(voice_id), _PREVIEW_PROMPT_VOICE)
    except Exception:  # noqa: BLE001 — best-effort; the preview proceeds without a prompt
        logger.warning("voice.preview_prompt_failed voice=%s", voice_id, exc_info=True)
        return None


def _preview_provider():
    """The GPT-Live provider a Realtime preview synthesises through.

    Built fresh per preview (one session per voice, then closed); replaced in
    tests so no test opens a real gateway socket — the same seam
    ``_call_factory`` provides for live calls.
    """
    from app.modules.voice.runtime.gpt_live import GptLiveConfig, GptLiveProvider
    from app.modules.voice.runtime.gpt_live_transport import transport_factory

    config = GptLiveConfig.from_settings()
    if config is None:
        return None
    return GptLiveProvider(config, transport_factory=transport_factory)


def _pcm16_to_wav(pcm: bytes) -> bytes:
    """Wrap raw PCM16 mono audio in a WAV header browsers can play.

    The gateway streams PCM, not a container: labelling raw PCM
    ``audio/mpeg`` would be the same lie the media-type fix removed.
    """
    data_len = len(pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_len,
        b"WAVE",
        b"fmt ",
        16,  # fmt chunk size
        1,  # PCM
        1,  # mono
        _PREVIEW_PCM_RATE,
        _PREVIEW_PCM_RATE * 2,  # byte rate: rate * channels * bytes/sample
        2,  # block align
        16,  # bits per sample
        b"data",
        data_len,
    )
    return header + pcm


#: A turn-end event: the model finished this spoken turn. Only these end
#: collection — the old rule ("any non-audio event after audio") ended it
#: at the first transcript delta, which the gateway interleaves with the
#: audio deltas of the very turn being collected (live check 2026-12-07:
#: 17 voices "completed" yet HAMED heard nothing — the returned sample
#: was the first few chunks only).
_TURN_END_EVENTS = frozenset(
    {
        "session.closed",
        "session.output_audio.done",
        "session.output_transcript.done",
        "response.done",
        "response.audio.done",
    }
)


async def _pace_preview_loop(
    deadline: float, first_audio_deadline: float, last_audio_at: float | None
) -> None:
    """Rest one frame after a non-audio event, never past the next deadline."""
    now = time.monotonic()
    wait = deadline - now
    if last_audio_at is None:
        wait = min(wait, first_audio_deadline - now)
    else:
        wait = min(wait, _PREVIEW_REALTIME_QUIET_SECONDS - (now - last_audio_at))
    if wait > 0:
        await asyncio.sleep(min(_PREVIEW_NON_AUDIO_PACE_SECONDS, wait))


async def _collect_preview_audio(
    provider,
    session_id: str,
    text: str,
    *,
    tolerate_errors_until: float | None = None,
    overall_deadline: float | None = None,
) -> bytes:
    """Read the spoken preview off a live session until the model stops.

    Audio deltas accumulate for the WHOLE turn. Collection ends only when
    the turn really ends: a turn-end event, or quiet — no audio delta for
    ``_PREVIEW_REALTIME_QUIET_SECONDS`` after some audio arrived (the
    gateway does not promise a turn-end event). Transcript deltas are
    expected mid-turn and never end it. A delegation is answered with the
    sentence via ``session.commentary.append`` — the gateway's own flow
    for a model that asks the backend what to say instead of speaking;
    an unanswered delegation waits out the whole budget in silence.

    A session that never speaks within the budget is a failed preview, not
    an empty file — and a turn of all-zero PCM is silence, not a sample:
    neither may be cached as the voice's preview. A session that never
    speaks at all fails at the FIRST-AUDIO deadline: the prompt was already
    spoken to it, so a model with nothing to say has had its chance — it
    must not wait out the whole budget.

    ``tolerate_errors_until`` is a monotonic deadline inside which an
    "error" event is treated as the gateway refusing the speculative
    ``response.create`` nudge, not as the session failing — the nudge is
    only documented for resuming after tool results, so its refusal must
    not kill a preview the prompt path can still save. After the
    deadline, an error fails the preview as before.
    """
    from app.modules.voice.application.client_delegation import parse_delegation
    from app.modules.voice.runtime.gpt_live import GptLiveProtocolError

    spoken = bytearray()
    started_at = time.monotonic()
    deadline = started_at + _PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS
    if overall_deadline is not None:
        # The overall preview budget caps collection too: time already
        # spent opening and prompting is not refunded here.
        deadline = min(deadline, overall_deadline)
    first_audio_deadline = min(started_at + _PREVIEW_REALTIME_FIRST_AUDIO_SECONDS, deadline)
    last_audio_at: float | None = None
    while True:
        now = time.monotonic()
        if now >= deadline:
            break
        if last_audio_at is None and now >= first_audio_deadline:
            break
        if last_audio_at is not None and now - last_audio_at >= _PREVIEW_REALTIME_QUIET_SECONDS:
            break
        wait = deadline - now
        if last_audio_at is None:
            wait = min(wait, first_audio_deadline - now)
        else:
            wait = min(wait, _PREVIEW_REALTIME_QUIET_SECONDS - (now - last_audio_at))
        try:
            event = await asyncio.wait_for(provider.next_event(session_id), timeout=wait)
        except TimeoutError:
            continue
        kind = str(event.get("type") or "")
        if kind == "session.output_audio.delta":
            delta = event.get("delta")
            if isinstance(delta, str) and delta:
                spoken.extend(base64.b64decode(delta))
                last_audio_at = time.monotonic()
                continue
            # An empty delta is not audio: pace it like any non-audio frame.
            await _pace_preview_loop(deadline, first_audio_deadline, last_audio_at)
            continue
        if kind == "error":
            if tolerate_errors_until is not None and time.monotonic() < tolerate_errors_until:
                logger.warning(
                    "voice.preview_nudge_refused session=%s error=%s",
                    session_id,
                    event.get("error"),
                )
                await _pace_preview_loop(deadline, first_audio_deadline, last_audio_at)
                continue
            raise GptLiveProtocolError(str(event.get("error", "preview failed")))
        if kind == "session.delegation.created":
            request = parse_delegation(event)
            if request is not None:
                answer = getattr(provider, "append_commentary", None)
                if answer is not None:
                    with contextlib.suppress(Exception):
                        await answer(session_id, delegation_id=request.delegation_id, content=text)
            await _pace_preview_loop(deadline, first_audio_deadline, last_audio_at)
            continue
        if kind in _TURN_END_EVENTS:
            break
        # Any other event (transcript deltas, delegation completions, idle
        # frames) is mid-turn noise. The wait timeout paces a QUIET socket;
        # a chatty one returns instantly, so pace explicitly — without this
        # the loop busy-spun at full CPU until a deadline, starving the
        # timers (and, in tests, every other worker) it was waiting on.
        await _pace_preview_loop(deadline, first_audio_deadline, last_audio_at)
    if not spoken:
        raise GptLiveProtocolError("the preview session never spoke")
    if not any(spoken):
        raise GptLiveProtocolError("the preview session returned only silence")
    return bytes(spoken)


def _preview_instructions(voice_id: str) -> str:
    """The instructions a Realtime preview session opens with.

    The live greeting's imperative form ("أول ما المكالمة تفتح سلّم...") —
    the form the working live call uses — not the passive description the
    old preview used ("الجملة التالية تُقال..."), which reads as context
    the model waits on instead of a direction to speak now. The imperative
    follows the voice's presentation, the same as the greeting does.
    """
    from app.modules.voice.application.voice_profile import VOICES_BY_ID, Presentation

    voice = VOICES_BY_ID.get(voice_id)
    feminine = voice is not None and voice.presentation is Presentation.FEMININE
    verb = "قولي" if feminine else "قول"
    return (
        f"أول ما الجلسة تفتح، {verb} الجملة دي مرة واحدة بصوتك وبعدين اسكت: "
        f"«{_preview_text(voice_id)}»"
    )


async def _stream_prompt_audio(provider, session_id: str, pcm: bytes) -> None:
    """Stream the prompt as caller audio, paced like a live microphone.

    The prompt is real speech the model hears, so it is streamed in 20ms
    frames at real-time rate (not blasted at once), then followed by
    trailing silence so the gateway's turn detection sees the turn end and
    the model answers instead of waiting for more input.
    """
    for offset in range(0, len(pcm), _PREVIEW_PROMPT_FRAME_BYTES):
        await provider.stream_audio(session_id, pcm[offset : offset + _PREVIEW_PROMPT_FRAME_BYTES])
        await asyncio.sleep(_PREVIEW_PROMPT_FRAME_SECONDS)
    silence = b"\x00" * _PREVIEW_PROMPT_FRAME_BYTES
    frames = int(_PREVIEW_PROMPT_TRAILING_SILENCE_SECONDS / _PREVIEW_PROMPT_FRAME_SECONDS)
    for _ in range(frames):
        await provider.stream_audio(session_id, silence)
        await asyncio.sleep(_PREVIEW_PROMPT_FRAME_SECONDS)


async def _synthesize_preview_realtime(voice_id: str) -> tuple[bytes, str]:
    """One short sample of a GPT-Live-only voice, spoken by the live gateway.

    ``openai/tts-1`` speaks 6 catalog voices; the other 32 catalog voices
    exist only on the Realtime side, so no HTTP speech model can say them.
    The preview opens a live session in the voice and makes it speak — the
    old preview only ASKED in the instructions and streamed zero input
    audio, and GPT-Live speaks in response to caller audio, so the model
    waited out the whole budget in silence (the 2026-12-07 live check:
    0 of 38 audible). This preview therefore (1) synthesises a short
    spoken prompt through the v4 speech model BEFORE the session opens
    (no paid session is held while the TTS call runs), (2) nudges the
    model with ``response.create`` once the session starts, and (3) streams
    the prompt as caller audio. The session is closed either way: a preview
    must never leave a paid session open.
    """
    from app.modules.voice.runtime.gpt_live import GptLiveProtocolError, GptLiveUnavailable

    provider = _preview_provider()
    if provider is None:
        raise StorageUnavailableError("voice previews are not configured")
    # One budget for prompt synthesis + open + nudge + prompt stream +
    # collection (see the constant): each phase's own timeout is capped by
    # what the budget has left, so phases cannot stack past it.
    overall_deadline = time.monotonic() + _PREVIEW_REALTIME_OVERALL_TIMEOUT_SECONDS
    try:
        prompt_pcm = await asyncio.wait_for(
            _synthesize_preview_prompt(voice_id),
            timeout=max(overall_deadline - time.monotonic(), 0.0),
        )
    except TimeoutError as exc:
        raise StorageUnavailableError(f"voice preview is not available for {voice_id}") from exc
    instructions = _preview_instructions(voice_id)
    try:
        session_id = await asyncio.wait_for(
            provider.create_session({"voice": voice_id, "instructions": instructions}),
            timeout=min(
                _PREVIEW_REALTIME_START_TIMEOUT_SECONDS,
                max(overall_deadline - time.monotonic(), 0.0),
            ),
        )
    except (GptLiveProtocolError, GptLiveUnavailable, TimeoutError) as exc:
        raise StorageUnavailableError(f"voice preview is not available for {voice_id}") from exc
    try:
        # Nudge first: a response.create asks the model to speak now. The
        # gateway may refuse it (it is only documented for resuming after
        # tool results) — a refusal arrives as an "error" event, which the
        # collector tolerates inside the nudge window below. The nudge is
        # best-effort: a transport failure here must not fail the preview
        # before the prompt path has run.
        nudge_at = time.monotonic()
        with contextlib.suppress(Exception):
            await provider.request_response(session_id)
        if prompt_pcm:
            await asyncio.wait_for(
                _stream_prompt_audio(provider, session_id, prompt_pcm),
                timeout=max(overall_deadline - time.monotonic(), 0.0),
            )
        pcm = await _collect_preview_audio(
            provider,
            session_id,
            _preview_text(voice_id),
            tolerate_errors_until=nudge_at + _PREVIEW_REALTIME_NUDGE_ERROR_WINDOW_SECONDS,
            overall_deadline=overall_deadline,
        )
    except (GptLiveProtocolError, GptLiveUnavailable, TimeoutError, OSError, RuntimeError) as exc:
        raise StorageUnavailableError(f"voice preview is not available for {voice_id}") from exc
    finally:
        with contextlib.suppress(Exception):
            await provider.close_session(session_id)
    return _pcm16_to_wav(pcm), "audio/wav"


async def _book_preview_usage(ctx, voice_id: str) -> None:
    """Book a preview synthesis into ``ai_usage`` (platform bucket).

    Previews used to be entirely unbilled and invisible to the §42 cap and the
    usage card. The booking is best-effort (it never fails the preview) and
    uses the same ``len // 4`` token estimate the codebase uses for embeddings
    — an estimate, not a metered count, like every other ``estimate_cost``
    booking. The request session is committed so the row persists.
    """
    from app.modules.ai.budget import estimate_cost
    from app.modules.ai.usage import PLATFORM_BUCKET, book_usage_best_effort

    tokens_in = max(len(_preview_text(voice_id)) // 4, 1)
    try:
        await book_usage_best_effort(
            ctx.session,
            ctx.tenant_id,
            agent_id=PLATFORM_BUCKET,
            tokens_in=tokens_in,
            tokens_out=0,
            cost=estimate_cost(tokens_in, 0),
        )
        await ctx.session.commit()
    except Exception:  # noqa: BLE001 — bookkeeping must never break the preview
        logger.warning("voice.preview_book_failed voice=%s", voice_id, exc_info=True)
        try:
            await ctx.session.rollback()
        except Exception:  # noqa: BLE001
            pass


@router.post("/voices/{voice_id}/preview")
async def preview_voice(ctx: VoiceCtx, voice_id: str) -> Response:
    """A short audio sample of one voice (cached per voice, at most one provider call).

    Cache hits cost nothing and are not rate-limited. A cold cache spends one
    provider call — a TTS call for the 6 voices ``openai/tts-1`` speaks, a
    live gateway session for the GPT-Live-only rest: rate-limited per caller
    (10/min, same as session opens), guarded by a per-voice lock so concurrent
    first-taps synthesise exactly once, and booked into ``ai_usage``. A refused
    voice is remembered briefly so every tap does not re-call the provider.
    """
    from app.modules.voice.application.voice_profile import VOICES_BY_ID

    if voice_id not in VOICES_BY_ID:
        raise NotFoundError(f"voice {voice_id} not found")
    # Before the cache: a sample synthesised while GPT-Live was on
    # must not keep serving after the runtime is switched off — and the
    # same for the AI kill switch, which is an operator stop, not a
    # cache-warming opportunity.
    _require_ai_not_killed("voice:preview")
    _require_preview_runtime()
    audio = _preview_cache_get(voice_id)
    if audio is None:
        refused_at = _PREVIEW_UNAVAILABLE.get(voice_id)
        if refused_at is not None:
            if time.monotonic() - refused_at < _PREVIEW_UNAVAILABLE_TTL_SECONDS:
                raise StorageUnavailableError(f"voice preview is not available for {voice_id}")
            _PREVIEW_UNAVAILABLE.pop(voice_id, None)
        if ctx is not None and not preview_synth.allow(caller_key(ctx.tenant_id, ctx.user.id)):
            raise RateLimitExceededError("too many voice previews in the last minute")
        async with _preview_lock(voice_id):
            audio = _preview_cache_get(voice_id)
            if audio is None:
                try:
                    audio, media_type = await _synthesize_preview(voice_id)
                except StorageUnavailableError:
                    _PREVIEW_UNAVAILABLE[voice_id] = time.monotonic()
                    raise
                _PREVIEW_CACHE[voice_id] = audio
                _PREVIEW_CACHED_AT[voice_id] = time.monotonic()
                _PREVIEW_MEDIA_TYPES[voice_id] = media_type
                if ctx is not None:
                    await _book_preview_usage(ctx, voice_id)
    return Response(content=audio, media_type=_PREVIEW_MEDIA_TYPES.get(voice_id, "audio/mpeg"))


async def _agent_id_for_voice_session(session, tenant_id, session_id) -> uuid.UUID | None:
    """The agent a voice session speaks as, via its thread — or None when unknown.

    The session owns a thread (``voice_sessions.ai_chat_thread_id``) and the thread
    carries the agent; that is the seam the per-agent voice reads through, not a new
    import: the voice module already reads AI rows through ``transcript_sync``.
    """
    from app.modules.voice.domain.models import VoiceSessionRow

    row = (
        await session.execute(
            select(VoiceSessionRow).where(
                VoiceSessionRow.id == session_id,
                VoiceSessionRow.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None or row.ai_chat_thread_id is None:
        return None
    from app.modules.ai.models import AIChatThread

    thread = (
        await session.execute(
            select(AIChatThread).where(
                AIChatThread.id == row.ai_chat_thread_id,
                AIChatThread.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    return thread.agent_id if thread is not None else None


async def _call_config(tenant_id, session_id=None) -> dict:
    """The persona a call opens with, read from the shop's own row.

    A settings read must never be the reason a call cannot start: if the read fails the call is
    opened with the default profile, which still carries instructions, instead of an empty prompt.

    The voice resolves from the AGENT's stored ``voice_id`` (via the session's thread → agent);
    the env ``gpt_live_voice`` stays as the fallback when the agent stored no voice, and
    ``marin`` when the env names nothing usable.
    """
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.voice_profile import (
        VOICES_BY_ID,
        ShopVoiceSettings,
        call_config_for,
        pipecat_call_config,
        shop_voice_settings,
    )

    try:
        async with get_sessionmaker()() as session:
            agent_id = None
            if session_id is not None:
                agent_id = await _agent_id_for_voice_session(session, tenant_id, session_id)
            settings = await shop_voice_settings(session, tenant_id, agent_id=agent_id)
            try:
                config = call_config_for(settings)
            except ValueError:
                # A stale/unknown stored voice_id used to strip the WHOLE call
                # persona: _pick_voice raised and the blanket except below
                # returned the default profile, so the owner saw their chosen
                # voice in Settings while every call lost the personality
                # block, dialect and shop name. Fall back on the voice only —
                # the default voice — and keep the rest of the persona. (New
                # writes are validated against the catalog at PATCH time; this
                # is the defense in depth for rows written before that.)
                from dataclasses import replace

                logger.warning(
                    "voice.unknown_stored_voice tenant=%s voice_id=%r — "
                    "falling back to the default voice, persona kept",
                    tenant_id,
                    settings.voice_id,
                )
                config = call_config_for(replace(settings, voice_id=None))
            if not settings.voice_id:
                # No stored voice: the env default is the fallback, not a hardcoded name.
                from app.core.config import get_settings

                env_voice = (get_settings().gpt_live_voice or "").strip()
                if env_voice in VOICES_BY_ID:
                    config = {**config, "voice": env_voice}
            # The Pipecat carrier's slice of the same shop settings
            # (dialect/shop/greeting). GPT-Live reads voice/instructions
            # only; the relay forwards this sub-dict to the workers unit.
            return {**config, "pipecat": pipecat_call_config(settings)}
    except Exception:  # noqa: BLE001 - a call is more important than the persona read
        logger.warning("voice.persona_read_failed tenant=%s", tenant_id, exc_info=True)
        return {
            **call_config_for(ShopVoiceSettings()),
            "pipecat": pipecat_call_config(ShopVoiceSettings()),
        }


#: The reason recorded on a drop announcement: the socket went away, the call did not hang up.
MEDIA_LOST_REASON = "media_lost"

#: The reason recorded when the model broke its own protocol: the call is over, not paused.
PROVIDER_PROTOCOL_REASON = "provider_protocol_error"

#: The reason recorded when the model closed its own session: an ending, not a failure.
PROVIDER_CLOSED_REASON = "provider_closed"

#: The reason recorded when the socket to the provider went away underneath us.
PROVIDER_TRANSPORT_REASON = "provider_transport_error"

#: How often a live socket proves it is still there. The lease itself is an hour, so this is only
#: a heartbeat: a call that keeps talking never expires, and a tab that dies stops renewing.
# Under the two-minute setup lease/reaper window on purpose: even if the
# activation transaction were lost, a live socket's heartbeat renews (and
# re-stamps ``updated_at``) before the reaper can call the call abandoned.
LEASE_RENEW_EVERY = dt.timedelta(minutes=1)


async def _renew_lease(session_id: uuid.UUID, tenant_id: uuid.UUID | None = None) -> None:
    """Extend the session lease. A failed renewal never reaches the caller.

    The sweeper closes calls whose lease ran out, so this is the difference between "the tab
    died" and "the caller has been quiet for a while". The socket is the evidence, not the turn.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
            if tenant_id is not None:
                # voice_sessions is FORCE-RLS: unbound, the row is invisible
                # and the renewal silently renews nothing.
                await bind_tenant(session, tenant_id)
            await VoiceSessionManager(SqlSessionStore(session)).renew(session_id)
            await session.commit()
    except Exception:  # noqa: BLE001 - a heartbeat is never worth dropping a live call
        logger.warning("voice.lease_renew_failed session=%s", session_id, exc_info=True)


async def _close_overlong(session_id: uuid.UUID, tenant_id: uuid.UUID | None = None) -> bool:
    """End a call that has run past its cap, and say whether this heartbeat ended it."""
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
            if tenant_id is not None:
                await bind_tenant(session, tenant_id)
            closed = await VoiceSessionManager(SqlSessionStore(session)).close_if_too_long(
                session_id
            )
            await session.commit()
            return closed is not None
    except Exception:  # noqa: BLE001 - a heartbeat never drops a live call on its own error
        logger.warning("voice.duration_cap_failed session=%s", session_id, exc_info=True)
        return False


async def _lease_heartbeat(session_id: uuid.UUID, tenant_id: uuid.UUID | None = None) -> str:
    """Keep the lease alive for as long as the socket is open — not for as long as audio flows.

    The first cut renewed from the audio path, which quietly tied "this call is alive" to the
    browser's microphone pipeline: a backgrounded tab, a locked phone screen or a mic track that
    ends all stop producing frames, and a caller who is simply listening looks exactly like a dead
    tab. The socket is the evidence the docstring promises, so the clock lives here, next to it,
    and the task is cancelled when the socket ends.

    It also stops at the call's cap. A tab left open with a microphone is a bill that renews
    itself, so the heartbeat that keeps a real call alive is the same one that ends a forgotten
    one: it returns ``CALL_TOO_LONG`` and the socket loop closes the call with that reason.
    """
    while True:
        await asyncio.sleep(LEASE_RENEW_EVERY.total_seconds())
        if await _close_overlong(session_id, tenant_id):
            return CALL_TOO_LONG
        await _renew_lease(session_id, tenant_id)


def control_frame(text: str) -> str | None:
    """The controls the browser may send on the audio socket.

    ``interrupt`` (barge-in) and ``visual_context`` (the card on the owner's
    screen — a deck + item reference, resolved server-side at turn time).
    Anything else — malformed JSON, an unknown type, a field we do not act
    on — is ignored rather than guessed at, because a control frame that
    half-works is worse than one that is dropped.
    """
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("type") == "interrupt":
        return "interrupt"
    if payload.get("type") == "visual_context":
        from app.modules.voice.application.visual_context import parse_visual_context_frame

        return "visual_context" if parse_visual_context_frame(text) != "invalid" else None
    return None


def _transcript_sender(websocket: WebSocket):
    """One line of the spoken conversation as a JSON text frame on the audio socket.

    Plain, not async: the caller needs the ``send`` callable itself, and an async version of this
    returned a coroutine the call then tried to CALL — every transcript raised «coroutine object
    is not callable» inside the turn runner, so a live call opened, connected and never said a
    word (seen in production as «coroutine '_transcript_sender' was never awaited» at hang-up).
    """
    if not callable(getattr(websocket, "send_text", None)):
        return None

    async def send(event: dict) -> None:
        await websocket.send_text(json.dumps(event, ensure_ascii=False))

    return send


async def _announce_media_lost(session_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    """Tell the rest of the system the audio socket went away on a call that is still open.

    A tab that dies mid-call never sends ``close``, so the session used to stay live and silent
    with nobody able to tell it apart from a caller who is just listening. This announces the gap
    and changes nothing: the browser reconnects to the same session, and a real hang-up still ends
    in ``ended`` when the close arrives. A failed announcement never reaches the caller.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.voice.application.session_events import (
        EVENT_DISCONNECTED,
        emit_session_event,
    )
    from app.modules.voice.domain.models import VoiceSessionRow
    from app.modules.voice.domain.states import VoiceSessionState, session_is_terminal

    try:
        async with get_sessionmaker()() as session:
            await bind_tenant(session, tenant_id)
            row = await session.get(VoiceSessionRow, session_id)
            if row is None or row.tenant_id != tenant_id:
                return
            if session_is_terminal(VoiceSessionState(row.state)):
                # The caller hung up: the close already announced the end of this call.
                return
            await emit_session_event(
                session,
                tenant_id=tenant_id,
                voice_session_id=session_id,
                state=row.state,
                reason=MEDIA_LOST_REASON,
                event=EVENT_DISCONNECTED,
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - the socket is already gone; nothing may raise here
        logger.warning("voice.media_lost_unannounced session=%s", session_id, exc_info=True)


def exit_announcer(protocol_error: bool):
    """Who to tell, and what to call it, when the audio socket ends.

    A dropped tab and a model that broke its own protocol are not the same event: the first is
    the caller's network and the call stays open for a reconnect, the second ends the call. The
    choice is a function so it can be exercised without opening a socket.
    """
    return _announce_protocol_error if protocol_error else _announce_media_lost


async def _announce_call_ended(session_id: uuid.UUID, tenant_id: uuid.UUID, reason: str) -> None:
    """End a call the platform ended, not the caller, and name why.

    Every ending that is not a hang-up goes through here: a model that broke its protocol, a
    model that closed its own session, and a transport to the provider that went away. The state
    moves to CLOSED in the same transaction that writes the event, so the shop's record and the
    platform agree on exactly one ending.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.voice.application.session_events import emit_session_event
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
            await bind_tenant(session, tenant_id)
            closed, changed = await VoiceSessionManager(SqlSessionStore(session)).close_if_live(
                session_id, reason=reason, tenant_id=tenant_id
            )
            if changed:
                await emit_session_event(
                    session,
                    tenant_id=tenant_id,
                    voice_session_id=session_id,
                    state=closed.state.value,
                    reason=reason,
                )
            await session.commit()
    except Exception:  # noqa: BLE001 - the socket is already gone; nothing may raise here
        logger.warning(
            "voice.call_end_unannounced session=%s reason=%s", session_id, reason, exc_info=True
        )


async def _announce_protocol_error(session_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    """End a call the model broke, instead of leaving it live and silent.

    A protocol error used to fall through the same path as a dropped tab: the session stayed
    ACTIVE until the lease sweeper collected it, and the event said ``media_lost``, which blames
    the browser for something the provider did. This closes the call for real and names the
    reason, so the shop's record and the next reconnect both know what happened.
    """
    await _announce_call_ended(session_id, tenant_id, PROVIDER_PROTOCOL_REASON)


#: What the pump saw when it stopped. The socket loop turns this into the ending, so a model that
#: closed its own session is not recorded as a provider that broke its protocol.
PUMP_CLOSED = "closed"
PUMP_PROTOCOL_ERROR = "protocol_error"
PUMP_TRANSPORT_ERROR = "transport_error"

#: What the heartbeat reports when the call outlived its cap. Not a pump outcome: the model is
#: fine, the call is simply over.
CALL_TOO_LONG = "too_long"


def pump_reason(outcome: str) -> str:
    """The reason a call that ended without the caller is closed with. Pure, so it is testable."""
    if outcome == PUMP_PROTOCOL_ERROR:
        return PROVIDER_PROTOCOL_REASON
    if outcome == PUMP_TRANSPORT_ERROR:
        return PROVIDER_TRANSPORT_REASON
    if outcome == CALL_TOO_LONG:
        return MAX_DURATION_REASON
    return PROVIDER_CLOSED_REASON


def pump_close_code(outcome: str) -> int:
    """1000 for an ending the model or the cap chose, 1011 for one that broke."""
    return 1000 if outcome in (PUMP_CLOSED, CALL_TOO_LONG) else 1011


async def _tell_the_caller_it_ended(websocket: WebSocket, reason: str) -> None:
    """Hand the browser the ending before the socket goes.

    Without this frame the screen kept its timer running on a call that was already over: the
    only thing that reached it was silence. A socket that already went away is not an error.
    """
    with contextlib.suppress(Exception):
        await websocket.send_text(json.dumps({"type": "call_ended", "reason": reason}))


async def _tell_the_caller_it_is_ready(websocket: WebSocket) -> None:
    """Hand the browser the moment the call can actually hear it.

    Socket-open is not readiness: the Pipecat unit may still be cold-
    building for seconds after the upgrade, and the screen used to
    announce LIVE (and the caller started talking into a bounded
    buffer) before anyone was listening. The factory returning is the
    readiness proof for both runtimes, so the frame is sent here.
    """
    with contextlib.suppress(Exception):
        await websocket.send_text(json.dumps({"type": "call_ready"}))


async def _pump(call, session_id: uuid.UUID) -> str:
    """Read model frames until the call closes, and say how it ended.

    The outcome is returned instead of swallowed: a provider that closed its session, a provider
    that broke its protocol and a transport that died are three different endings, and the caller
    is told which one happened.
    """
    try:
        while not call.closed:
            await call.pump()
    except GptLiveProtocolError:
        logger.warning("voice.provider_protocol_error session=%s", session_id)
        return PUMP_PROTOCOL_ERROR
    except (RuntimeError, OSError, ConnectionError):
        logger.warning("voice.provider_transport_error session=%s", session_id, exc_info=True)
        return PUMP_TRANSPORT_ERROR
    return PUMP_CLOSED


#: The reason recorded when the call factory refuses to open a provider session.
FACTORY_REFUSED_REASON = "provider_unavailable"


async def _stream_session_refused(session_id: uuid.UUID, tenant_id: uuid.UUID) -> bool:
    """True when this socket must not open a provider session at all.

    A terminal (or foreign, or missing) session is refused BEFORE the factory
    runs, so a finished call never opens a paid provider session on its way
    to being told no. Infrastructure failures raise: the caller closes 1011
    rather than guessing the session is fine.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.voice.domain.states import session_is_terminal

    async with get_sessionmaker()() as session:
        await bind_tenant(session, tenant_id)
        try:
            record = await VoiceSessionManager(SqlSessionStore(session)).for_tenant(
                session_id, tenant_id
            )
        except (NotFoundError, PermissionDeniedError):
            return True
        return session_is_terminal(record.state)


async def _activate_live_session(
    session_id: uuid.UUID, tenant_id: uuid.UUID, provider_session_id: str
) -> None:
    """Attach + activate in one short transaction, and renew the lease with it.

    The factory returning is the proof a provider session exists; until this
    commits the record still says CONFIGURING, which the setup reaper reads
    as abandoned and closes under a live call. Raises on refusal (terminal
    session, foreign tenant, lost row): the caller closes the provider
    session it just opened instead of carrying audio for a dead record.
    """
    from app.core.db import bind_tenant, get_sessionmaker

    async with get_sessionmaker()() as session:
        await bind_tenant(session, tenant_id)
        manager = VoiceSessionManager(SqlSessionStore(session))
        await manager.activate_live(session_id, provider_session_id, tenant_id=tenant_id)
        await manager.renew(session_id)
        await session.commit()


async def _fail_refused_session(session_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    """Mark a session FAILED when the factory refused to open its call.

    Best-effort: the socket is already being refused, and a session another
    path already ended stays ended. Without this the record sat in
    CONFIGURING until the reaper named it ``setup_timeout``, blaming the
    caller for a provider that never opened.
    """
    from app.core.db import bind_tenant, get_sessionmaker

    try:
        async with get_sessionmaker()() as session:
            await bind_tenant(session, tenant_id)
            manager = VoiceSessionManager(SqlSessionStore(session))
            record = await manager.for_tenant(session_id, tenant_id)
            from app.modules.voice.domain.states import session_is_terminal

            if session_is_terminal(record.state):
                return
            await manager.fail(session_id, reason=FACTORY_REFUSED_REASON)
            await session.commit()
    except Exception:  # noqa: BLE001 - the refusal already reached the caller
        logger.warning("voice.factory_refusal_unrecorded session=%s", session_id, exc_info=True)


@router.websocket("/sessions/{session_id}/stream")
async def stream_audio(websocket: WebSocket, session_id: uuid.UUID, ticket: str = "") -> None:
    """Carry one browser call: PCM in, model audio out.

    The ticket is the whole authentication story for this socket, so it is
    verified before a single byte of audio is read; a ticket for another session
    is refused exactly like a forged one. If the voice runtime is not configured
    the socket closes with 1011 instead of pretending to listen.
    """
    await websocket.accept()
    try:
        claims = _stream_issuer().verify(ticket, session_id=session_id)
        grant = await _grant_store().take(claims.jti)
    except (StreamTicketInvalid, StreamTicketUnavailable, StreamGrantMissing):
        await websocket.close(code=1008)
        return
    if grant.session_id != str(session_id) or grant.tenant_id != claims.tenant_id:
        # The ticket and the grant must name the same call and the same shop.
        await websocket.close(code=1008)
        return
    # A ticket minted before AI_KILL_SWITCH was flipped must not open a
    # paid provider session after it. 1011, like an unconfigured runtime:
    # the socket is refused, nothing is listening on the other side.
    from app.core.ai_kill_switch import ai_kill_switch_engaged

    if ai_kill_switch_engaged():
        logger.warning("voice.kill_switch_refused session=%s", session_id)
        await websocket.close(code=1011)
        return
    try:
        tenant_uuid = uuid.UUID(str(grant.tenant_id))
    except (ValueError, AttributeError, TypeError):
        await websocket.close(code=1008)
        return
    try:
        refused = await _stream_session_refused(session_id, tenant_uuid)
    except Exception:  # noqa: BLE001 - cannot prove the session is live: do not open a call
        logger.warning("voice.stream_session_check_failed session=%s", session_id, exc_info=True)
        await websocket.close(code=1011)
        return
    if refused:
        await websocket.close(code=1008)
        return

    # One live call per session, owned by the newest socket. A second tab, or a reload that beat
    # the old socket's close, used to open a second paid provider session on the same call; the
    # newcomer now takes the slot and the previous call is ended before this one starts.
    token = uuid.uuid4()
    previous = await live_calls.claim(session_id, token)
    if previous is not None:
        logger.info("voice.call_taken_over session=%s", session_id)

    try:
        call = await _call_factory()(
            session_id=session_id,
            tenant_id=grant.tenant_id,
            user_id=grant.user_id,
            send_audio=websocket.send_bytes,
            config=await _call_config(grant.tenant_id, session_id=session_id),
            # The caller reads what was heard and what was answered on the same socket that
            # carries the audio, so the call screen is not an orb with no words on it.
            send_transcript=_transcript_sender(websocket),
        )
    except (GptLiveUnavailable, MediaPlaneUnavailable, VoiceRuntimeUnavailable):
        # The factory refused: the record says so (FAILED), unless a newer
        # socket took the session over while the factory was deciding — that
        # socket's call is not this refusal's to end.
        if live_calls.owns(session_id, token):
            await _fail_refused_session(session_id, tenant_uuid)
        live_calls.release(session_id, token)
        await websocket.close(code=1011)
        return
    except BaseException:
        live_calls.release(session_id, token)
        raise
    if not live_calls.adopt(session_id, token, call):
        # Lost the slot while opening: this provider session is nobody's, so it is not billed twice.
        await call.close()
        await websocket.close(code=1008)
        return
    # The provider session exists; the record must say so before any audio
    # flows. attach_provider + activate (+ lease renewal) in one short
    # transaction — without it the session stayed CONFIGURING, the setup
    # reaper closed the live call as setup_timeout minutes in, and the
    # duration cap never saw a live call to cap. A refusal here (the session
    # ended while the factory opened) closes the provider session instead
    # of carrying audio for a dead record.
    provider_session_id = getattr(call, "provider_session_id", None)
    try:
        if not provider_session_id:
            raise ConflictError("the opened call named no provider session")
        await _activate_live_session(session_id, tenant_uuid, str(provider_session_id))
    except (ConflictError, NotFoundError, PermissionDeniedError):
        logger.warning("voice.activation_refused session=%s", session_id, exc_info=True)
        live_calls.release(session_id, token)
        await call.close()
        await websocket.close(code=1008)
        return
    except Exception:  # noqa: BLE001 - a call whose record cannot go live must not carry audio
        logger.warning("voice.activation_failed session=%s", session_id, exc_info=True)
        live_calls.release(session_id, token)
        await call.close()
        await websocket.close(code=1011)
        return
    protocol_error = False
    #: How the model side ended, when it ended before the caller did. None means the caller did.
    ended_by_model: str | None = None
    await _tell_the_caller_it_is_ready(websocket)
    pump = asyncio.create_task(_pump(call, session_id))
    heartbeat = asyncio.create_task(_lease_heartbeat(session_id, tenant_uuid))
    try:
        while True:
            receive = asyncio.create_task(websocket.receive())
            # Both sides are watched together. Waiting on the caller alone meant a provider that
            # closed its session left the screen live, the timer running, and the session ACTIVE
            # until the lease ran out an hour later.
            done, _ = await asyncio.wait(
                {receive, pump, heartbeat}, return_when=asyncio.FIRST_COMPLETED
            )
            if pump in done or heartbeat in done:
                receive.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await receive
                # The model ended the call, or the heartbeat found it past its cap; both are
                # endings the caller did not choose and must be told about.
                ended_by_model = PUMP_TRANSPORT_ERROR
                heartbeat_spoke = (
                    heartbeat in done
                    and not heartbeat.cancelled()
                    and heartbeat.exception() is None
                )
                if heartbeat_spoke:
                    ended_by_model = heartbeat.result()
                elif not pump.cancelled() and pump.exception() is None:
                    ended_by_model = pump.result()
                reason = pump_reason(ended_by_model)
                logger.info("voice.call_ended_by_model session=%s reason=%s", session_id, reason)
                # The caller hears it ended before the socket goes: silence is not an ending.
                await _tell_the_caller_it_ended(websocket, reason)
                with contextlib.suppress(RuntimeError):
                    await websocket.close(code=pump_close_code(ended_by_model))
                break
            message = receive.result()
            if message.get("type") == "websocket.disconnect":
                break
            control = message.get("text")
            if control:
                # Barge-in: the caller talked over the model. The loop stops
                # playing immediately; the model still owns its own turn.
                if control_frame(control) == "interrupt":
                    await call.interrupt()
                elif control_frame(control) == "visual_context":
                    # The card the owner is looking at. A reference only —
                    # facts are resolved at turn time under their permissions.
                    from app.modules.voice.application.visual_context import (
                        parse_visual_context_frame,
                    )

                    ref = parse_visual_context_frame(control)
                    if ref != "invalid":
                        call.set_visual_context(ref)
                continue
            chunk = message.get("bytes")
            if not chunk:
                continue
            try:
                await call.push_audio(chunk)
            except (GptLiveProtocolError, VoiceRuntimeUnavailable):
                # The model answered with something that is not the protocol. The call cannot be
                # continued and it must not be left looking like a tab that went quiet, so the
                # reason is recorded, the session is closed, and the browser is told 1011.
                logger.warning("voice.provider_protocol_error session=%s", session_id)
                protocol_error = True
                with contextlib.suppress(RuntimeError):
                    await websocket.close(code=1011)
                break
    except WebSocketDisconnect:
        pass
    finally:
        pump.cancel()
        heartbeat.cancel()
        # False means a newer socket took the call over while this one was closing: the session is
        # that socket's now, so this one announces no ending and closes nothing.
        still_ours = live_calls.release(session_id, token)
        await call.close()
        if still_ours:
            if ended_by_model is not None:
                # The model ended the call: close the session for real, so the record says so and
                # nothing stays ACTIVE waiting for a lease that will never be renewed.
                await _announce_call_ended(session_id, tenant_uuid, pump_reason(ended_by_model))
            else:
                announce = exit_announcer(protocol_error)
                await announce(session_id, tenant_uuid)
        else:
            logger.info("voice.call_taken_over_quietly session=%s", session_id)
