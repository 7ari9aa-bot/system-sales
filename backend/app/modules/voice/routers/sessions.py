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
    record = await _authorized(ctx, session_id)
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
#   * the 6 catalog voices the gateway's ``/audio/speech`` model
#     (``openai/tts-1``) speaks are synthesised over HTTP through the voice
#     gateway (see ``tts_*`` in app/core/config.py — the chat provider is
#     an LLM-only endpoint and serves no ``/audio/speech`` at all);
#   * the other 32 GPT-Live-only voices have no ``/audio/speech`` model, so
#     their preview opens a live gateway session in that voice, has it say
#     the fixed sentence once, and collects the PCM it speaks.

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


#: The catalog voices the gateway's ``/audio/speech`` model speaks.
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

#: How long a Realtime preview may take to open its session and to speak.
#: Both bound the request the way the TTS client's 30s timeout bounds the
#: HTTP path; a cold preview is a one-time cost per voice (cached 24h).
_PREVIEW_REALTIME_START_TIMEOUT_SECONDS = 10.0
_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS = 20.0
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


#: In-process preview cache, keyed by voice id. The audio is the same for every tenant
#: (one fixed sentence), so one entry per voice is the whole cache; a process restart
#: re-generates at most one call per voice.
_PREVIEW_CACHE: dict[str, bytes] = {}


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


async def _synthesize_preview(voice_id: str) -> tuple[bytes, str]:
    """One short sample for ``voice_id``, by whichever provider speaks it.

    Returns ``(audio, media_type)`` — the media type is the upstream's, not a
    hardcoded ``audio/mpeg``. A preview must be the voice, not a stand-in,
    so a voice no provider can speak is reported as unavailable rather than
    faked with another voice.
    """
    if voice_id in _TTS_VOICES:
        return await _synthesize_preview_tts(voice_id)
    return await _synthesize_preview_realtime(voice_id)


async def _synthesize_preview_tts(voice_id: str) -> tuple[bytes, str]:
    """One short TTS sample for ``voice_id`` through the configured TTS endpoint.

    The endpoint is the voice gateway's OpenAI-compatible ``/audio/speech``
    (see ``tts_*`` in app/core/config.py): the chat provider is an LLM-only
    endpoint and serves no ``/audio/speech``, so falling back to it was
    exactly the production failure — every preview refused before any voice
    was considered.
    """
    from app.core.config import get_settings
    from app.core.net_guard import assert_public_url

    settings = get_settings()
    base_url = settings.tts_base_url
    api_key = settings.tts_api_key
    if not base_url or not api_key:
        raise StorageUnavailableError("voice previews are not configured")
    url = f"{assert_public_url(base_url).rstrip('/')}/audio/speech"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                json={
                    "model": settings.tts_model,
                    "voice": voice_id,
                    "input": _preview_text(voice_id),
                },
                headers={"Authorization": f"Bearer {api_key}"},
            )
    except httpx.HTTPError as exc:
        raise StorageUnavailableError("voice preview failed") from exc
    if response.status_code >= 400:
        logger.warning("voice.preview_failed voice=%s status=%s", voice_id, response.status_code)
        raise StorageUnavailableError(f"voice preview is not available for {voice_id}")
    return response.content, response.headers.get("content-type", "audio/mpeg")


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


async def _collect_preview_audio(provider, session_id: str, text: str) -> bytes:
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
    neither may be cached as the voice's preview.
    """
    from app.modules.voice.application.client_delegation import parse_delegation
    from app.modules.voice.runtime.gpt_live import GptLiveProtocolError

    spoken = bytearray()
    deadline = time.monotonic() + _PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS
    last_audio_at: float | None = None
    while True:
        now = time.monotonic()
        if now >= deadline:
            break
        if last_audio_at is not None and now - last_audio_at >= _PREVIEW_REALTIME_QUIET_SECONDS:
            break
        wait = deadline - now
        if last_audio_at is not None:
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
        if kind == "error":
            raise GptLiveProtocolError(str(event.get("error", "preview failed")))
        if kind == "session.delegation.created":
            request = parse_delegation(event)
            if request is not None:
                answer = getattr(provider, "append_commentary", None)
                if answer is not None:
                    with contextlib.suppress(Exception):
                        await answer(session_id, delegation_id=request.delegation_id, content=text)
            continue
        if kind in _TURN_END_EVENTS:
            break
        # Any other event (transcript deltas, delegation completions, idle
        # frames) is mid-turn noise: the wait timeout above already paces
        # the loop when the socket is quiet, and the quiet rule bounds how
        # long a chatty socket can keep it spinning.
    if not spoken:
        raise GptLiveProtocolError("the preview session never spoke")
    if not any(spoken):
        raise GptLiveProtocolError("the preview session returned only silence")
    return bytes(spoken)


async def _synthesize_preview_realtime(voice_id: str) -> tuple[bytes, str]:
    """One short sample of a GPT-Live-only voice, spoken by the live gateway.

    ``openai/tts-1`` speaks 6 catalog voices; the other 32 catalog voices
    exist only on the Realtime side, so no ``/audio/speech`` model can say
    them. The preview opens a live session in the voice and asks it — in
    the same Arabic the live greeting uses, and in a passive form so no
    gendered imperative is aimed at the wrong voice — to say the fixed
    sentence once, then collects the PCM it speaks. The session is closed
    either way: a preview must never leave a paid session open.
    """
    from app.modules.voice.runtime.gpt_live import GptLiveProtocolError, GptLiveUnavailable

    provider = _preview_provider()
    if provider is None:
        raise StorageUnavailableError("voice previews are not configured")
    instructions = (
        f"الجملة التالية تُقال مرة واحدة فقط بصوتك ثم يتوقف الكلام: «{_preview_text(voice_id)}»"
    )
    try:
        session_id = await asyncio.wait_for(
            provider.create_session({"voice": voice_id, "instructions": instructions}),
            timeout=_PREVIEW_REALTIME_START_TIMEOUT_SECONDS,
        )
    except (GptLiveProtocolError, GptLiveUnavailable, TimeoutError) as exc:
        raise StorageUnavailableError(f"voice preview is not available for {voice_id}") from exc
    try:
        pcm = await _collect_preview_audio(provider, session_id, _preview_text(voice_id))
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
            return config
    except Exception:  # noqa: BLE001 - a call is more important than the persona read
        logger.warning("voice.persona_read_failed tenant=%s", tenant_id, exc_info=True)
        return call_config_for(ShopVoiceSettings())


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
LEASE_RENEW_EVERY = dt.timedelta(minutes=5)


async def _renew_lease(session_id: uuid.UUID) -> None:
    """Extend the session lease. A failed renewal never reaches the caller.

    The sweeper closes calls whose lease ran out, so this is the difference between "the tab
    died" and "the caller has been quiet for a while". The socket is the evidence, not the turn.
    """
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
            await VoiceSessionManager(SqlSessionStore(session)).renew(session_id)
            await session.commit()
    except Exception:  # noqa: BLE001 - a heartbeat is never worth dropping a live call
        logger.warning("voice.lease_renew_failed session=%s", session_id, exc_info=True)


async def _close_overlong(session_id: uuid.UUID) -> bool:
    """End a call that has run past its cap, and say whether this heartbeat ended it."""
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
            closed = await VoiceSessionManager(SqlSessionStore(session)).close_if_too_long(
                session_id
            )
            await session.commit()
            return closed is not None
    except Exception:  # noqa: BLE001 - a heartbeat never drops a live call on its own error
        logger.warning("voice.duration_cap_failed session=%s", session_id, exc_info=True)
        return False


async def _lease_heartbeat(session_id: uuid.UUID) -> str:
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
        if await _close_overlong(session_id):
            return CALL_TOO_LONG
        await _renew_lease(session_id)


def control_frame(text: str) -> str | None:
    """The one control the browser may send on the audio socket: "interrupt".

    Anything else — malformed JSON, an unknown type, a field we do not act on — is
    ignored rather than guessed at, because a control frame that half-works is
    worse than one that is dropped.
    """
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return "interrupt" if payload.get("type") == "interrupt" else None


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
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.session_events import (
        EVENT_DISCONNECTED,
        emit_session_event,
    )
    from app.modules.voice.domain.models import VoiceSessionRow
    from app.modules.voice.domain.states import VoiceSessionState, session_is_terminal

    try:
        async with get_sessionmaker()() as session:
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
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.session_events import emit_session_event
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    try:
        async with get_sessionmaker()() as session:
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
    except (GptLiveUnavailable, MediaPlaneUnavailable):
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
    protocol_error = False
    #: How the model side ended, when it ended before the caller did. None means the caller did.
    ended_by_model: str | None = None
    await _renew_lease(session_id)
    pump = asyncio.create_task(_pump(call, session_id))
    heartbeat = asyncio.create_task(_lease_heartbeat(session_id))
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
                continue
            chunk = message.get("bytes")
            if not chunk:
                continue
            try:
                await call.push_audio(chunk)
            except GptLiveProtocolError:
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
            tenant_uuid = uuid.UUID(str(grant.tenant_id))
            if ended_by_model is not None:
                # The model ended the call: close the session for real, so the record says so and
                # nothing stays ACTIVE waiting for a lease that will never be renewed.
                await _announce_call_ended(session_id, tenant_uuid, pump_reason(ended_by_model))
            else:
                announce = exit_announcer(protocol_error)
                await announce(session_id, tenant_uuid)
        else:
            logger.info("voice.call_taken_over_quietly session=%s", session_id)
