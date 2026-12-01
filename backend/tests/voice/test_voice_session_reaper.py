"""الكنس بيقفل الجلسة اللي ما وصلتش للصوت، وبيعملها إعلان، وبيسيب اللي لسه في وقتها."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from app.modules.voice.application.session_manager import (
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.application.session_reaper import (
    SETUP_TIMEOUT_REASON,
    close_stale_setup_sessions,
)
from app.modules.voice.domain.personas import PersonaType, PrincipalType
from app.modules.voice.domain.states import VoiceSessionState
from app.modules.voice.security.capabilities import (
    AuthenticationLevel,
    ChannelType,
    SessionCapability,
)

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
USER = uuid.UUID("22222222-2222-4222-8222-222222222222")


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _StaleSession:
    """جلسة DB مزيّفة: بترجّع صفوف عالقة وبتسجّل أي حدث بيتكتب."""

    def __init__(self, rows):
        self._rows = rows
        self.added = []

    async def execute(self, *_args, **_kwargs):
        return _Rows(self._rows)

    def add(self, obj):
        self.added.append(obj)


def _capability() -> SessionCapability:
    return SessionCapability(
        tenant_id=TENANT,
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        persona=PersonaType.MERCHANT_ASSISTANT,
        channel=ChannelType.WEB_VOICE,
        authentication_level=AuthenticationLevel.VERIFIED,
        scopes=frozenset({"analytics:read"}),
        policy_version="v1",
        expires_at=None,
        agent_version_id=None,
        ai_chat_thread_id=None,
    )


async def _stuck_session():
    """جلسة حقيقية واقفة عند CONFIGURING: نفس اللي المزوّد سابها لما ما ردّش."""
    manager = VoiceSessionManager(InMemorySessionStore())
    record = await manager.start(
        tenant_id=TENANT,
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        held_scopes={"analytics:read"},
        channel=ChannelType.WEB_VOICE,
        authentication_level=AuthenticationLevel.VERIFIED,
        trace_id="trace-1",
    )
    assert record.state is VoiceSessionState.CONFIGURING
    return manager, record


@pytest.mark.asyncio
async def test_a_session_stuck_before_audio_is_closed_and_announced():
    manager, record = await _stuck_session()
    session = _StaleSession([(record.session_id, VoiceSessionState.CONFIGURING.value)])

    closed = await close_stale_setup_sessions(session, manager=manager)

    assert closed == 1
    after = await manager.require(record.session_id)
    assert after.state is VoiceSessionState.CLOSED
    assert after.closed_reason == SETUP_TIMEOUT_REASON
    # الحدث اتكتب في نفس المعاملة، وبيقول من أي حالة اتقفلت.
    assert len(session.added) == 1
    payload = session.added[0].payload
    assert payload["session_id"] == str(record.session_id)
    assert payload["state"] == VoiceSessionState.CLOSED.value
    assert payload["previous_state"] == VoiceSessionState.CONFIGURING.value
    assert payload["reason"] == SETUP_TIMEOUT_REASON


@pytest.mark.asyncio
async def test_the_sweep_is_idempotent_when_the_same_session_is_listed_again():
    # الجلسة اللي اتقفلت خلاص ما بترجعش في استعلام الكنس (حالتها بقت CLOSED)، لكن لو
    # وصلت تاني الكنس بيسيبها ويكمّل بدل ما يفشل الكنس كله.
    manager, record = await _stuck_session()
    first = _StaleSession([(record.session_id, VoiceSessionState.CONFIGURING.value)])
    await close_stale_setup_sessions(first, manager=manager)

    second = _StaleSession([(record.session_id, VoiceSessionState.CONFIGURING.value)])

    # ما بيفشلش الكنس كله، وما بيكتبش حدث تاني لنفس الجلسة.
    assert await close_stale_setup_sessions(second, manager=manager) == 0
    assert second.added == []


@pytest.mark.asyncio
async def test_nothing_listed_means_nothing_closed():
    manager, record = await _stuck_session()
    session = _StaleSession([])

    assert await close_stale_setup_sessions(session, manager=manager) == 0
    assert (await manager.require(record.session_id)).state is VoiceSessionState.CONFIGURING
    assert session.added == []


@pytest.mark.asyncio
async def test_the_cutoff_is_the_setup_timeout_not_now():
    manager, record = await _stuck_session()
    session = _StaleSession([])

    await close_stale_setup_sessions(
        session,
        manager=manager,
        stale_after=dt.timedelta(minutes=2),
        now=dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC),
    )

    # الاستعلام اللي اتبعت بيقارن بـupdated_at < (الوقت - المهلة).
    assert await close_stale_setup_sessions(session, manager=manager) == 0
