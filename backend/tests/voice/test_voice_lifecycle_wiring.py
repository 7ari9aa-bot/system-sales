"""The socket path must move the session record, not just carry audio.

Audit-proven defects pinned here:

* nothing on the socket path called attach_provider/activate, so a live
  call stayed CONFIGURING until the setup reaper closed it
  (``setup_timeout``) minutes in, and the duration cap never fired;
* a factory refusal left the record CONFIGURING for the reaper to blame
  on the caller;
* a terminal session could still mint a stream ticket and open a paid
  provider session;
* ``close_session`` hung up the live call before authorizing the tenant;
* the preview collector busy-spun on chatty non-audio frames;
* spoken question/answer rows were never stamped, so the transcript
  purge (keyed on ``voice_session_id``) deleted zero of them.

DB-free: the short-transaction helpers run against an in-memory store
behind a fake sessionmaker, the same seam the router tests use. The
purge assertion is therefore a unit/mock one — the DB-backed purge is
covered by test_voice_transcript_retention.py when a database exists.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.modules.voice.application.control_registry import LiveCallRegistry
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import VoiceSessionState
from app.modules.voice.routers import sessions as voice_routes
from app.modules.voice.runtime.gpt_live import GptLiveProtocolError, GptLiveUnavailable

TENANT = uuid.uuid4()
USER = uuid.uuid4()


class _FakeDbSession:
    """Just enough AsyncSession for the short-transaction helpers."""

    def __init__(self) -> None:
        self.commits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, *_args, **_kwargs):
        # bind_tenant's set_config round trip.
        return None

    async def commit(self) -> None:
        self.commits += 1


async def _started_manager() -> tuple[VoiceSessionManager, InMemorySessionStore, uuid.UUID]:
    store = InMemorySessionStore()
    manager = VoiceSessionManager(store)
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"analytics:read"}),
    )
    assert record.state is VoiceSessionState.CONFIGURING
    return manager, store, record.session_id


def _wire_store(monkeypatch, store: InMemorySessionStore) -> _FakeDbSession:
    """Point the helpers' short transactions at the in-memory store."""
    db = _FakeDbSession()

    class _Maker:
        def __call__(self):
            return db

    monkeypatch.setattr("app.core.db.get_sessionmaker", lambda: _Maker())
    monkeypatch.setattr(voice_routes, "SqlSessionStore", lambda _session: store)
    return db


class _Call:
    def __init__(self, provider_session_id: str = "provider-42") -> None:
        self.closed = False
        self.provider_session_id = provider_session_id

    async def pump(self) -> str:
        await asyncio.sleep(0.01)
        return "idle"

    async def push_audio(self, chunk: bytes) -> None:
        return None

    async def interrupt(self) -> None:
        return None

    async def handoff(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True


class _FakeWebSocket:
    def __init__(self) -> None:
        self.frames: list[dict] = []
        self.close_code: int | None = None

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        self.frames.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        return None

    async def receive(self) -> dict:
        return {"type": "websocket.disconnect"}

    async def close(self, code: int = 1000) -> None:
        self.close_code = code


def _wire_socket(monkeypatch, session_id: uuid.UUID, factory) -> None:
    class _Store:
        async def take(self, _jti: str):
            return SimpleNamespace(
                session_id=str(session_id), tenant_id=str(TENANT), user_id=str(USER)
            )

    class _Issuer:
        def verify(self, _ticket: str, session_id=None):
            return SimpleNamespace(jti="grant-1", tenant_id=str(TENANT))

    async def _config(_tenant_id, session_id=None):
        return {}

    async def _sleep_forever(_session_id, _tenant_id=None):
        await asyncio.sleep(3600)

    async def _noop_announce(_session_id, _tenant_id):
        return None

    monkeypatch.setattr(voice_routes, "live_calls", LiveCallRegistry())
    monkeypatch.setattr(voice_routes, "_stream_issuer", lambda: _Issuer())
    monkeypatch.setattr(voice_routes, "_grant_store", lambda: _Store())
    monkeypatch.setattr(voice_routes, "_call_factory", lambda: factory)
    monkeypatch.setattr(voice_routes, "_call_config", _config)
    monkeypatch.setattr(voice_routes, "_lease_heartbeat", _sleep_forever)
    monkeypatch.setattr(voice_routes, "_announce_media_lost", _noop_announce)
    monkeypatch.setattr(voice_routes, "_transcript_sender", lambda _ws: None)


async def test_a_live_socket_activates_the_session_record(monkeypatch) -> None:
    """Factory success -> attach_provider + activate, before call_ready."""
    manager, store, session_id = await _started_manager()
    _wire_store(monkeypatch, store)
    call = _Call()

    async def _factory(**_kwargs):
        return call

    _wire_socket(monkeypatch, session_id, _factory)
    ws = _FakeWebSocket()
    await asyncio.wait_for(voice_routes.stream_audio(ws, session_id, ticket="t"), timeout=5)

    record = await manager.require(session_id)
    assert record.state is VoiceSessionState.ACTIVE
    assert record.provider_session_id == "provider-42"
    # The lease was renewed in the same transaction: a live call does not
    # sit on the two-minute configuring lease.
    assert record.capability.expires_at is not None
    assert record.capability.expires_at > dt.datetime.now(dt.UTC) + dt.timedelta(minutes=10)
    assert ws.frames == [{"type": "call_ready"}]


async def test_a_factory_refusal_fails_the_session_record(monkeypatch) -> None:
    manager, store, session_id = await _started_manager()
    _wire_store(monkeypatch, store)

    async def _factory(**_kwargs):
        raise GptLiveUnavailable("no gateway key")

    _wire_socket(monkeypatch, session_id, _factory)
    ws = _FakeWebSocket()
    await asyncio.wait_for(voice_routes.stream_audio(ws, session_id, ticket="t"), timeout=5)

    record = await manager.require(session_id)
    assert record.state is VoiceSessionState.FAILED
    assert record.closed_reason == voice_routes.FACTORY_REFUSED_REASON
    assert ws.close_code == 1011
    assert ws.frames == []


async def test_a_terminal_session_opens_no_provider_session(monkeypatch) -> None:
    manager, store, session_id = await _started_manager()
    _wire_store(monkeypatch, store)
    await manager.close(session_id, reason="caller_hangup", tenant_id=TENANT)
    opened: list[bool] = []

    async def _factory(**_kwargs):
        opened.append(True)
        return _Call()

    _wire_socket(monkeypatch, session_id, _factory)
    ws = _FakeWebSocket()
    await asyncio.wait_for(voice_routes.stream_audio(ws, session_id, ticket="t"), timeout=5)

    assert opened == [], "a finished call must not open a paid provider session"
    assert ws.close_code == 1008


def test_the_heartbeat_beats_inside_the_setup_window() -> None:
    assert voice_routes.LEASE_RENEW_EVERY < dt.timedelta(minutes=2)


def _ctx(tenant_id: uuid.UUID) -> SimpleNamespace:
    return SimpleNamespace(
        session=SimpleNamespace(added=[]),
        user=SimpleNamespace(id=USER),
        tenant_id=tenant_id,
        workspace_id=None,
        permission_codes={"analytics:read"},
    )


async def test_close_authorizes_the_tenant_before_hanging_up(monkeypatch) -> None:
    manager, _store, session_id = await _started_manager()
    monkeypatch.setattr(voice_routes, "_manager", lambda _ctx: manager)
    call = _Call()
    registry = LiveCallRegistry()
    registry.register(session_id, call)
    monkeypatch.setattr(voice_routes, "live_calls", registry)

    stranger = _ctx(uuid.uuid4())
    with pytest.raises(NotFoundError):
        await voice_routes.close_session(
            stranger, session_id, voice_routes.CloseSessionRequest(reason="caller_hangup")
        )
    assert call.closed is False, "another shop's close must not hang up this call"
    assert (await manager.require(session_id)).state is VoiceSessionState.CONFIGURING


async def test_a_terminal_session_mints_no_stream_ticket(monkeypatch) -> None:
    manager, _store, session_id = await _started_manager()
    monkeypatch.setattr(voice_routes, "_manager", lambda _ctx: manager)
    await manager.close(session_id, reason="caller_hangup", tenant_id=TENANT)

    with pytest.raises(ConflictError):
        await voice_routes.open_stream_ticket(_ctx(TENANT), session_id)


# --- preview collector: pacing and the overall budget -----------------------


class _ChattyProvider:
    """Non-audio frames, instantly, forever — the busy-spin shape."""

    def __init__(self, events: list[dict] | None = None) -> None:
        self.events = list(events or [])
        self.calls = 0

    async def next_event(self, _session_id: str) -> dict:
        self.calls += 1
        if self.events:
            return self.events.pop(0)
        return {"type": "session.idle"}


async def test_the_preview_collector_paces_non_audio_frames(monkeypatch) -> None:
    monkeypatch.setattr(voice_routes, "_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(voice_routes, "_PREVIEW_REALTIME_FIRST_AUDIO_SECONDS", 0.3)
    provider = _ChattyProvider()
    started = time.monotonic()
    with pytest.raises(GptLiveProtocolError):
        await voice_routes._collect_preview_audio(provider, "s1", "text")
    elapsed = time.monotonic() - started
    assert elapsed < 1.0, "the deadline still bounds a chatty socket"
    # Paced at one frame (20ms) per non-audio event: ~15 reads in 0.3s,
    # not the hundreds of thousands an unpaced spin performs.
    assert provider.calls < 60


async def test_the_overall_preview_deadline_caps_collection(monkeypatch) -> None:
    import base64

    monkeypatch.setattr(voice_routes, "_PREVIEW_REALTIME_AUDIO_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(voice_routes, "_PREVIEW_REALTIME_FIRST_AUDIO_SECONDS", 30.0)
    monkeypatch.setattr(voice_routes, "_PREVIEW_REALTIME_QUIET_SECONDS", 30.0)
    audio = {
        "type": "session.output_audio.delta",
        "delta": base64.b64encode(b"\x01\x02").decode(),
    }
    provider = _ChattyProvider([audio])
    started = time.monotonic()
    pcm = await voice_routes._collect_preview_audio(
        provider, "s1", "text", overall_deadline=started + 0.15
    )
    assert pcm == b"\x01\x02"
    assert time.monotonic() - started < 1.0, "collection stops at the overall budget"


# --- transcript stamping and the purge --------------------------------------


async def test_append_user_message_stamps_a_spoken_question() -> None:
    from app.modules.ai.chat import service as chat_service

    added: list = []
    results = [
        SimpleNamespace(),  # advisory lock
        SimpleNamespace(scalar_one_or_none=lambda: None),  # no replay
        SimpleNamespace(scalar_one=lambda: 0),  # max sequence
    ]

    class _Session:
        async def execute(self, *_args, **_kwargs):
            return results.pop(0)

        def add(self, row):
            added.append(row)

        async def flush(self):
            return None

    thread = SimpleNamespace(id=uuid.uuid4(), last_message_at=None)
    voice_session = uuid.uuid4()
    row, created = await chat_service.append_user_message(
        _Session(),
        SimpleNamespace(tenant_id=TENANT),
        thread,
        content="بعت بكام؟",
        idempotency_key="k1",
        input_modality="live_voice",
        voice_session_id=voice_session,
        transcript_status="final",
    )
    assert created is True
    assert row.input_modality == "live_voice"
    assert row.voice_session_id == voice_session
    assert row.transcript_status == "final"


async def test_stamp_voice_messages_stamps_both_rows() -> None:
    from app.modules.voice.application.transcript_sync import (
        TurnMessages,
        stamp_voice_messages,
    )

    statements: list = []

    class _Session:
        async def execute(self, statement, *_args, **_kwargs):
            statements.append(statement)
            return SimpleNamespace(rowcount=1)

    user_id, assistant_id, voice_session = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await stamp_voice_messages(
        _Session(),
        tenant_id=TENANT,
        voice_session_id=voice_session,
        messages=TurnMessages(user_message_id=user_id, assistant_message_id=assistant_id),
    )
    assert len(statements) == 2
    compiled = [str(stmt.compile(compile_kwargs={"literal_binds": True})) for stmt in statements]
    assert "input_modality" in compiled[0] and user_id.hex in compiled[0]
    assert "output_modality" in compiled[1] and assistant_id.hex in compiled[1]
    for sql in compiled:
        assert voice_session.hex in sql
        assert "live_voice" in sql
        assert "final" in sql
        assert TENANT.hex in sql, "the stamp stays tenant-scoped"


async def test_the_purge_deletes_stamped_rows() -> None:
    """Unit/mock (no database here): the purge DELETE keys on the stamp.

    The DB-backed behaviour — stamped rows deleted, typed/recent/other
    tenants kept — is test_voice_transcript_retention.py; this pins that
    the rows the stamp writes are the rows the purge selects.
    """
    from app.modules.voice.application.transcript_sync import purge_stale_voice_transcripts

    seen: dict = {}

    class _Session:
        async def execute(self, statement, params=None):
            seen["sql"] = str(statement)
            seen["params"] = params
            return SimpleNamespace(rowcount=2)

    deleted = await purge_stale_voice_transcripts(_Session(), tenant_id=TENANT, days=30)
    assert deleted == 2
    assert "voice_session_id IS NOT NULL" in seen["sql"]
    assert seen["params"]["tenant_id"] == TENANT
