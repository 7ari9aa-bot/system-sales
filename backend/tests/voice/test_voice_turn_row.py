"""A spoken turn leaves a row of its own, not only two messages.

`voice_turns` existed with a full schema and no writer: the words went into the conversation and
the call's own record stayed empty, so nothing could tell a spoken turn from a typed one and an
interrupted answer had nowhere to keep why it was never heard. These tests pin the writer: one row
per turn, numbered in order inside its session, carrying the modality and the two message ids.
"""

from __future__ import annotations

import uuid

from app.modules.voice.application.transcript_sync import TurnMessages, record_voice_turn

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()
USER_MSG = uuid.uuid4()
ASSISTANT_MSG = uuid.uuid4()


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value


class _FakeSession:
    """Enough of a session to see what the writer adds, and what it reads first."""

    def __init__(self, highest: int = 0) -> None:
        self.added: list = []
        self._highest = highest

    async def execute(self, _statement):
        return _Result(self._highest)

    def add(self, row) -> None:
        self.added.append(row)


async def test_a_spoken_turn_leaves_one_row() -> None:
    session = _FakeSession()

    await record_voice_turn(
        session,
        tenant_id=TENANT,
        voice_session_id=SESSION,
        messages=TurnMessages(user_message_id=USER_MSG, assistant_message_id=ASSISTANT_MSG),
    )

    assert len(session.added) == 1
    row = session.added[0]
    assert row.session_id == SESSION
    assert row.tenant_id == TENANT
    assert row.user_message_id == USER_MSG
    assert row.assistant_message_id == ASSISTANT_MSG
    assert row.state == "completed"


async def test_the_row_carries_the_modality_of_both_sides() -> None:
    session = _FakeSession()

    row = await record_voice_turn(
        session,
        tenant_id=TENANT,
        voice_session_id=SESSION,
        messages=TurnMessages(user_message_id=USER_MSG),
    )

    assert row.input_modality == "live_voice"
    assert row.output_modality == "live_voice"


async def test_the_sequence_continues_where_the_session_stopped() -> None:
    session = _FakeSession(highest=4)

    row = await record_voice_turn(
        session,
        tenant_id=TENANT,
        voice_session_id=SESSION,
        messages=TurnMessages(user_message_id=USER_MSG),
    )

    assert row.sequence_number == 5


async def test_an_interrupted_turn_keeps_its_reason() -> None:
    session = _FakeSession()

    row = await record_voice_turn(
        session,
        tenant_id=TENANT,
        voice_session_id=SESSION,
        messages=TurnMessages(user_message_id=USER_MSG),
        state="interrupted",
        completion_reason="caller_barge_in",
    )

    assert row.state == "interrupted"
    assert row.completion_reason == "caller_barge_in"
    assert row.assistant_message_id is None
