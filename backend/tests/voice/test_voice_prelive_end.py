"""A call that never connected must still be closable, and interrupt must not 500.

The session machine refused CONFIGURING -> CLOSING, so a caller who hung up while the session was
still being configured got a 500 on close; and it refused CONFIGURING -> INTERRUPTED, so the
browser's stop button 500'd for the same reason. Neither is a bug in the caller: the browser does
not know the state machine, and a tab can close at any moment.
"""

from __future__ import annotations

import uuid

from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.domain.states import (
    SESSION_MOVES,
    VoiceSessionState,
    next_session_state,
)

TENANT = uuid.uuid4()
USER = uuid.uuid4()


async def _configuring() -> tuple[VoiceSessionManager, uuid.UUID]:
    manager = VoiceSessionManager(InMemorySessionStore())
    record = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"orders:read"}),
    )
    assert record.state is VoiceSessionState.CONFIGURING
    return manager, record.session_id


def test_a_pre_live_session_may_end() -> None:
    for state in (
        VoiceSessionState.CREATED,
        VoiceSessionState.AUTHENTICATING,
        VoiceSessionState.CONFIGURING,
    ):
        assert next_session_state(state, VoiceSessionState.CLOSING) is VoiceSessionState.CLOSING


def test_a_pre_live_session_still_may_not_go_live() -> None:
    """The line the change must not cross: no ACTIVE without a media path."""
    for state in (
        VoiceSessionState.CREATED,
        VoiceSessionState.AUTHENTICATING,
        VoiceSessionState.CONFIGURING,
    ):
        assert VoiceSessionState.ACTIVE not in SESSION_MOVES[state]


async def test_closing_a_session_that_never_connected_ends_it() -> None:
    manager, session_id = await _configuring()

    record = await manager.close(session_id, tenant_id=TENANT)

    assert record.state is VoiceSessionState.CLOSED
    assert record.closed_reason == "caller_hangup"


async def test_interrupting_a_session_that_never_spoke_is_a_no_op() -> None:
    manager, session_id = await _configuring()

    record = await manager.interrupt(session_id, tenant_id=TENANT)

    assert record.state is VoiceSessionState.CONFIGURING


async def test_interrupting_a_live_session_still_stops_it() -> None:
    manager = VoiceSessionManager(InMemorySessionStore())
    started = await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"orders:read"}),
    )
    await manager.attach_provider(started.session_id, "provider-1")
    await manager.activate(started.session_id)

    record = await manager.interrupt(started.session_id, tenant_id=TENANT)

    assert record.state is VoiceSessionState.INTERRUPTED
