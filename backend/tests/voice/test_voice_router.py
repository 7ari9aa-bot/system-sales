"""The control-plane endpoints, driven directly: the request cannot choose the persona.

Calling the endpoint functions (instead of going through HTTP) keeps this test free of a database
while still proving the two things that matter: the persona and scopes come from the authenticated
context, and a retried client key returns the session that is already open.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.modules.ai.chat import service as chat_service
from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.routers import sessions as api

TENANT = uuid.uuid4()
USER = uuid.uuid4()


class _SessionRow:
    """The voice_sessions row the start path reads to find (or open) its conversation."""

    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.ai_chat_thread_id = None


class _DbStub:
    """Just enough AsyncSession for the thread bridge, with no database behind it."""

    def __init__(self, row: object) -> None:
        self.row = row
        self.flushed = 0
        # Rows staged in this session, the way a real session holds them until commit.
        self.added: list[object] = []

    def add(self, instance: object) -> None:
        self.added.append(instance)

    async def execute(self, _statement: object) -> object:
        row = self.row
        # ``scalar_one`` answers the count behind the live-call ceiling: this stub has no shop at
        # the ceiling, so it reports the one row it was built with.
        return SimpleNamespace(scalar_one_or_none=lambda: row, scalar_one=lambda: 1)

    async def flush(self) -> None:
        self.flushed += 1


def _ctx(permissions: set[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        session=_DbStub(_SessionRow()),
        user=SimpleNamespace(id=USER),
        tenant_id=TENANT,
        workspace_id=None,
        permission_codes=permissions or {"orders:read", "inventory:read"},
    )


@pytest.fixture()
def manager(monkeypatch: pytest.MonkeyPatch) -> VoiceSessionManager:
    built = VoiceSessionManager(InMemorySessionStore())
    monkeypatch.setattr(api, "_manager", lambda _ctx: built)

    # Starting a session opens its conversation through the chat module. That module needs the
    # real agent registry, so it is stubbed here: what this file proves is the control plane, and
    # the bridge itself is covered by tests/voice/test_session_thread.py.
    async def _fake_create_thread(_session, _ctx, *, title=None, context=None):
        return SimpleNamespace(id=uuid.uuid4())

    monkeypatch.setattr(chat_service, "create_thread", _fake_create_thread)
    return built


class TestStartSession:
    async def test_the_persona_comes_from_the_context_not_the_body(
        self, manager: VoiceSessionManager
    ) -> None:
        response = await api.start_session(_ctx(), api.StartSessionRequest())

        assert response.persona == "merchant_assistant"
        assert response.tenant_id == TENANT
        assert response.state == "CONFIGURING"
        assert response.scopes == ["inventory:read", "orders:read"]
        assert response.trace_id

    def test_a_caller_cannot_ask_for_a_persona(self) -> None:
        with pytest.raises(ValidationError):
            api.StartSessionRequest.model_validate(
                {"channel": "web_voice", "persona": "merchant_assistant"}
            )

    async def test_a_retried_client_key_returns_the_open_session(
        self, manager: VoiceSessionManager
    ) -> None:
        body = api.StartSessionRequest(client_key="browser-tab-1")
        first = await api.start_session(_ctx(), body)
        second = await api.start_session(_ctx(), body)

        assert first.session_id == second.session_id

    async def test_the_client_is_told_which_conversation_the_call_joins(
        self, manager: VoiceSessionManager
    ) -> None:
        """A call from an empty screen used to write into a thread nobody could open.

        The session owns a conversation from its first second, but the id was not in the response,
        so the client could not switch to it: the transcript was real and invisible.
        """
        # One context for both calls: the session row is the thing that remembers its thread, and
        # the stub models that row per context (a real row survives between requests).
        ctx = _ctx()
        body = api.StartSessionRequest(client_key="browser-tab-2")
        first = await api.start_session(ctx, body)

        assert first.thread_id is not None

        # A retried client key joins the conversation the first request opened, not a second one.
        second = await api.start_session(ctx, body)
        assert second.thread_id == first.thread_id

    async def test_a_member_with_no_readable_scope_cannot_open_a_session(self) -> None:
        from app.core.errors import PermissionDeniedError

        with pytest.raises(PermissionDeniedError):
            await api.start_session(_ctx({"settings:write"}), api.StartSessionRequest())


class TestSessionLifecycle:
    async def test_interrupt_handoff_and_close_are_reflected_in_the_response(
        self, manager: VoiceSessionManager
    ) -> None:
        started = await api.start_session(_ctx(), api.StartSessionRequest())
        # A call can only be interrupted once the media path is up.
        await manager.attach_provider(started.session_id, "prov-1")
        await manager.activate(started.session_id)

        interrupted = await api.interrupt_session(_ctx(), started.session_id)
        assert interrupted.state == "INTERRUPTED"

        handoff = await api.hand_off_session(_ctx(), started.session_id)
        assert handoff.state == "HANDOFF_PENDING"

        closed = await api.close_session(
            _ctx(), started.session_id, api.CloseSessionRequest(reason="caller_hangup")
        )
        assert closed.state == "CLOSED"

    async def test_reading_another_tenants_session_is_a_not_found(
        self, manager: VoiceSessionManager
    ) -> None:
        from app.core.errors import NotFoundError

        started = await api.start_session(_ctx(), api.StartSessionRequest())
        stranger = _ctx()
        stranger.tenant_id = uuid.uuid4()

        with pytest.raises(NotFoundError):
            await api.read_session(stranger, started.session_id)

    async def test_an_unknown_channel_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            api.StartSessionRequest.model_validate({"channel": "carrier_pigeon"})


class _TicketIssuer:
    ttl_seconds = 60

    def issue(self, *, session_id, tenant_id, jti: str) -> str:
        # The ticket is opaque here; what matters is that it was minted for THIS session.
        return f"ticket:{session_id}:{jti}"


class _GrantStub:
    async def grant(self, *, session_id, tenant_id, user_id) -> str:
        return f"jti-{session_id}"


class TestStreamTicket:
    """The ticket route had no coverage, and production paid for it.

    Measured on the live service: POST /voice/sessions/{id}/stream-ticket returned 500
    AttributeError 'VoiceSessionRecord' object has no attribute 'id' — the handler read
    record.id while the domain object names it session_id. This test drives the real
    handler with the real record the manager builds, so a wrong attribute fails here.
    """

    async def test_the_ticket_names_the_session_it_was_minted_for(
        self, manager: VoiceSessionManager, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.modules.voice.domain.personas import PrincipalType

        record = await manager.start(
            principal_type=PrincipalType.MERCHANT_USER,
            principal_id=USER,
            tenant_id=TENANT,
            held_scopes=frozenset({"orders:read", "inventory:read"}),
            client_key="screen-ticket",
        )
        monkeypatch.setattr(api, "_stream_issuer", lambda: _TicketIssuer())
        monkeypatch.setattr(api, "_grant_store", lambda: _GrantStub())
        from app.core.config import get_settings

        # Tickets mint only while a runtime is chosen (default off).
        monkeypatch.setattr(get_settings(), "voice_runtime", "pipecat", raising=False)

        response = await api.open_stream_ticket(_ctx(), record.session_id)

        assert response.path == f"/api/v1/voice/sessions/{record.session_id}/stream"
        assert response.ticket == f"ticket:{record.session_id}:jti-{record.session_id}"
        assert response.expires_in == 60


class TestCallLifecycleIsAnnounced:
    """A call that starts is announced when it starts, not only when it ends."""

    async def test_opening_a_call_stages_a_started_event(
        self, manager: VoiceSessionManager
    ) -> None:
        ctx = _ctx()
        response = await api.start_session(ctx, api.StartSessionRequest(client_key="tab-a"))

        events = [
            row for row in ctx.session.added if getattr(row, "stream", "") == "voice.sessions"
        ]
        assert len(events) == 1
        payload = events[0].payload
        assert payload["session_id"] == str(response.session_id)
        assert payload["state"] == "CONFIGURING"
        assert payload["event"] == "started"
        assert "previous_state" not in payload

    async def test_the_same_key_again_is_announced_as_a_resume(
        self, manager: VoiceSessionManager
    ) -> None:
        body = api.StartSessionRequest(client_key="tab-b")
        first_ctx = _ctx()
        await api.start_session(first_ctx, body)

        second_ctx = _ctx()
        await api.start_session(second_ctx, body)

        resumed = [
            row
            for row in second_ctx.session.added
            if getattr(row, "stream", "") == "voice.sessions"
        ]
        assert len(resumed) == 1
        assert resumed[0].payload["event"] == "resumed"

    async def test_a_call_with_no_browser_key_is_always_a_start(
        self, manager: VoiceSessionManager
    ) -> None:
        ctx = _ctx()
        await api.start_session(ctx, api.StartSessionRequest())

        events = [
            row for row in ctx.session.added if getattr(row, "stream", "") == "voice.sessions"
        ]
        assert [row.payload["event"] for row in events] == ["started"]
