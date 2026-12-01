"""A call's end is announced in the commit that ends it.

Nothing published voice session lifecycle, so the rest of the platform could only learn a call had
ended by polling the voice tables. The row is staged in outbox_events - the table the relay already
drains - so the state change and its announcement are one commit.
"""

from __future__ import annotations

import uuid

from app.modules.platform.models import OutboxEvent
from app.modules.voice.application.session_events import (
    VOICE_SESSION_STREAM,
    emit_session_event,
    session_event,
)

TENANT = uuid.uuid4()
SESSION = uuid.uuid4()


def test_a_closed_call_names_its_shop_and_its_session() -> None:
    row = session_event(tenant_id=TENANT, voice_session_id=SESSION, state="closed")

    assert isinstance(row, OutboxEvent)
    assert row.aggregate_type == "voice_session"
    assert row.aggregate_id == SESSION
    assert row.stream == VOICE_SESSION_STREAM
    assert row.payload["session_id"] == str(SESSION)
    assert row.payload["tenant_id"] == str(TENANT)
    assert row.payload["state"] == "closed"
    assert row.status == "pending"


def test_the_reason_travels_with_the_state() -> None:
    row = session_event(
        tenant_id=TENANT, voice_session_id=SESSION, state="closed", reason="caller_hangup"
    )

    assert row.payload["reason"] == "caller_hangup"


def test_a_transition_keeps_where_it_came_from() -> None:
    row = session_event(
        tenant_id=TENANT, voice_session_id=SESSION, state="active", previous_state="connecting"
    )

    assert row.payload["previous_state"] == "connecting"


class _Session:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, instance: object) -> None:
        self.added.append(instance)


async def test_the_row_is_staged_in_the_callers_session() -> None:
    session = _Session()

    row = await emit_session_event(
        session, tenant_id=TENANT, voice_session_id=SESSION, state="closed"
    )

    assert session.added == [row]
