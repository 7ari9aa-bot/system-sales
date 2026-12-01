"""المكالمة اللي وسيطها راح: التبويب مات أو الشبكة ما رجعتش، والسجل يفضل حي للأبد.

السوكت اللي بيتقفل بلا close بقى بيعلن الانقطاع، بس الإعلان ما بيقفلش الجلسة (عشان المتصفح
يرجع لنفسها). اللي بيقفلها هو الإيجار: كل اتصال وكل خمس دقايق صوت بيجددوه، فاللي بيخلص
إيجاره معناه إن الوسيط راح فعلًا. الكنس بيمشي على نفس مسار كنس الإعداد: القفل بالـmanager
نفسه والحدث في نفس المعاملة.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from app.modules.voice.application import session_reaper
from app.modules.voice.domain.states import VoiceSessionState


class FakeManager:
    """يقفل بالحالة، ويسجّل السبب، ويرفض اللي اتقفل من مسار تاني."""

    def __init__(self, closed_already: set[uuid.UUID] | None = None) -> None:
        self.reasons: dict[uuid.UUID, str] = {}
        self._closed_already = closed_already or set()

    async def close_if_live(self, session_id, *, reason):
        from app.core.errors import ConflictError

        record = type(
            "Record",
            (),
            {"tenant_id": uuid.uuid4(), "state": VoiceSessionState.CLOSED},
        )()
        if session_id in self._closed_already:
            raise ConflictError("voice session is already CLOSED")
        self.reasons[session_id] = reason
        return record, True

    async def close(self, session_id, *, reason):
        record, _ = await self.close_if_live(session_id, reason=reason)
        return record


class FakeSession:
    def __init__(self, rows) -> None:
        self._rows = rows
        self.added: list[object] = []

    async def execute(self, _statement):
        return type("Result", (), {"all": lambda _self: list(self._rows)})()

    def add(self, row) -> None:
        self.added.append(row)


@pytest.mark.asyncio
async def test_a_call_whose_lease_ran_out_is_closed_and_announced(monkeypatch) -> None:
    session_id = uuid.uuid4()
    session = FakeSession([(session_id, VoiceSessionState.ACTIVE.value)])
    manager = FakeManager()

    closed = await session_reaper.close_expired_live_sessions(session, manager=manager)

    assert closed == 1
    assert manager.reasons[session_id] == "media_lost_timeout"
    assert len(session.added) == 1
    event = session.added[0]
    assert event.payload["reason"] == "media_lost_timeout"
    assert event.payload["previous_state"] == "ACTIVE"


@pytest.mark.asyncio
async def test_a_call_closed_from_another_path_is_skipped_not_fought_over() -> None:
    """الكنس مهمته المكالمات المنسية، مش إنه يخانق على واحدة اتقفلت خلاص."""
    session_id = uuid.uuid4()
    session = FakeSession([(session_id, VoiceSessionState.ACTIVE.value)])
    manager = FakeManager(closed_already={session_id})

    closed = await session_reaper.close_expired_live_sessions(session, manager=manager)

    assert closed == 0
    assert session.added == []


def test_only_live_states_are_swept_for_expiry() -> None:
    """حالات ما قبل الصوت ليها كنسها (setup_timeout)، والحالات النهائية ما بتتقفلش تاني."""
    live = {state.value for state in session_reaper.LIVE_STATES}

    assert "ACTIVE" in live
    assert "HANDOFF_PENDING" in live
    for finished in ("CLOSED", "FAILED", "REJECTED", "CONFIGURING", "CREATED"):
        assert finished not in live


@pytest.mark.asyncio
async def test_the_sweeper_and_the_stream_agree_on_the_reason() -> None:
    """السبب اللي بيتسجل على الجلسة هو نفسه اللي في الحدث، وإلا الدعم ما يعرفش يفرّق."""
    from app.workers.scheduler_worker import GLOBAL_SWEEPERS

    every, _sweep = GLOBAL_SWEEPERS["voice.expired_leases"]
    assert every == dt.timedelta(minutes=5)
    assert session_reaper.LIVE_LEASE_REASON == "media_lost_timeout"
