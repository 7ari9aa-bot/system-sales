"""The control plane's HTTP surface: open a session, read it, interrupt it, hand it over, close it.

Nothing here carries audio. A browser or a phone asks the control plane for a session, the control
plane decides who the caller is and what they may do, and the media plane then connects with a
provider credential scoped to that one session. The persona is never read from the request body:
it comes from the authenticated principal, which is why a customer cannot ask for the merchant
assistant by sending ``persona: merchant_assistant``.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field

from app.core.db import bind_tenant
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    StorageUnavailableError,
)
from app.modules.ai.routers._deps import require_ai_entitlement
from app.modules.identity.deps import TenantContext, require_permission
from app.modules.voice.application.browser_call import build_browser_call
from app.modules.voice.application.control_registry import live_calls
from app.modules.voice.application.session_events import emit_session_event
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.session_thread import ensure_session_thread
from app.modules.voice.application.transport import VoiceTransportService
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import IllegalTransition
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
VoiceCtx = Annotated[
    TenantContext,
    Depends(require_permission("analytics:read")),
    Depends(require_ai_entitlement()),
]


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
    record = await _manager(ctx).start(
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
    closed = await _manager(ctx).close(session_id, reason=body.reason, tenant_id=ctx.tenant_id)
    # The rest of the platform learns a call ended from the same commit that ended it, so a
    # dropped call is not something anyone has to poll for.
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


async def _call_config(tenant_id) -> dict:
    """The persona a call opens with, read from the shop's own row.

    A settings read must never be the reason a call cannot start: if the read fails the call is
    opened with the default profile, which still carries instructions, instead of an empty prompt.
    """
    from app.core.db import get_sessionmaker
    from app.modules.voice.application.voice_profile import (
        ShopVoiceSettings,
        call_config_for,
        shop_voice_settings,
    )

    try:
        async with get_sessionmaker()() as session:
            return call_config_for(await shop_voice_settings(session, tenant_id))
    except Exception:  # noqa: BLE001 - a call is more important than the persona read
        logger.warning("voice.persona_read_failed tenant=%s", tenant_id, exc_info=True)
        return call_config_for(ShopVoiceSettings())


def _session_factory():  # noqa: ANN202 - a sessionmaker, replaced in tests
    """The sessionmaker the socket's own bookkeeping runs on.

    Kept behind a function so a test can drive the wiring without a database: the
    socket path is where the lifecycle is decided, and it must be testable on its own.
    """
    from app.core.db import get_sessionmaker

    return get_sessionmaker()


async def _lifecycle(tenant_id: uuid.UUID, step) -> None:  # noqa: ANN001 - a callable
    """Run one session-state step on its own short transaction.

    A socket that is already carrying audio is worth more than a tidy row, so a
    bookkeeping failure is logged and the call continues. The sweeper exists for
    exactly the rows this can leave behind.
    """
    try:
        async with _session_factory()() as session:
            await bind_tenant(session, tenant_id)
            await step(VoiceSessionManager(SqlSessionStore(session)))
            await session.commit()
    except Exception:  # noqa: BLE001 - bookkeeping never breaks a live call
        logger.warning("voice.lifecycle_step_failed tenant=%s", tenant_id, exc_info=True)


async def _connect_session(manager, session_id, provider_session_id: str) -> None:  # noqa: ANN001
    """Name the provider session, then say the call is live.

    CONFIGURING cannot reach ACTIVE directly — the state machine refuses that move —
    so both steps happen in one transaction: a row that records the provider and
    stays CONNECTING is just as wrong, only quieter.
    """
    await manager.attach_provider(session_id, provider_session_id)
    await manager.activate(session_id)


async def _end_session(manager, session_id, tenant_id, reason: str) -> None:  # noqa: ANN001
    """End the row the way the call actually ended.

    A socket that dies before the provider connected never reaches CLOSING, and a
    session that already ended needs nothing. Both become FAILED-with-a-reason or
    stay terminal; neither is left sitting in CONFIGURING.
    """
    try:
        await manager.close(session_id, reason=reason, tenant_id=tenant_id)
    except (ConflictError, IllegalTransition):
        try:
            await manager.fail(session_id, reason=reason)
        except (ConflictError, IllegalTransition):
            logger.info("voice.session_already_ended session=%s", session_id)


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


async def _transcript_sender(websocket: WebSocket):
    """One line of the spoken conversation as a JSON text frame on the audio socket."""

    async def send(event: dict) -> None:
        await websocket.send_text(json.dumps(event, ensure_ascii=False))

    return send


async def _pump(call, websocket: WebSocket) -> None:
    """Read model frames until the call closes or the transport breaks."""
    try:
        while not call.closed:
            await call.pump()
    except (GptLiveProtocolError, RuntimeError):
        return


@router.websocket("/sessions/{session_id}/stream")
async def stream_audio(websocket: WebSocket, session_id: uuid.UUID, ticket: str = "") -> None:
    """Carry one browser call: PCM in, model audio out — and record that it happened.

    The ticket is the whole authentication story for this socket, so it is
    verified before a single byte of audio is read; a ticket for another session
    is refused exactly like a forged one. If the voice runtime is not configured
    the socket closes with 1011 instead of pretending to listen.

    This is also the only place a session's state can be true: the provider session
    is named here, ACTIVE is claimed only once the transport really connected, and
    every ending — a hangup, a protocol error, a provider that never came up — is
    written as CLOSED or FAILED with its reason. A session that leaves here without
    an ending is the one thing the sweeper should never have to find.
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

    tenant_id = uuid.UUID(str(grant.tenant_id))

    async def finish(reason: str) -> None:
        async def step(manager) -> None:  # noqa: ANN001 - the manager is the only argument
            await _end_session(manager, session_id, tenant_id, reason)

        await _lifecycle(tenant_id, step)

    try:
        call = await _call_factory()(
            session_id=session_id,
            tenant_id=grant.tenant_id,
            user_id=grant.user_id,
            send_audio=websocket.send_bytes,
            config=await _call_config(grant.tenant_id),
            # The caller reads what was heard and what was answered on the same socket that
            # carries the audio, so the call screen is not an orb with no words on it.
            send_transcript=_transcript_sender(websocket),
        )
    except (GptLiveUnavailable, MediaPlaneUnavailable) as exc:
        # The call never became real. Say so on the row instead of leaving it CONFIGURING.
        await finish(f"provider_unavailable:{type(exc).__name__}")
        await websocket.close(code=1011)
        return

    live_calls.register(session_id, call)
    # The provider session the model actually opened is the one fact the row was
    # missing: without it a session cannot be resumed, reconnected or billed.
    provider_session_id = getattr(call, "provider_session_id", None)
    if provider_session_id:

        async def connected(manager) -> None:  # noqa: ANN001 - the manager is the only argument
            await _connect_session(manager, session_id, provider_session_id)

        await _lifecycle(tenant_id, connected)

    pump = asyncio.create_task(_pump(call, websocket))
    ending = "socket_closed"
    try:
        while True:
            message = await websocket.receive()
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
                ending = "protocol_error"
                break
    except WebSocketDisconnect:
        pass
    finally:
        pump.cancel()
        live_calls.unregister(session_id, call)
        await call.close()
        await finish(ending)
