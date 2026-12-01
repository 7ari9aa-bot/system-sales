"""A call's state changes reach the rest of the system, durably.

The voice tables answer "what did this call do" for whoever reads them; nothing told the rest of
the platform that a call started, ended or dropped, so no downstream surface could react without
polling. The row is staged in ``outbox_events`` inside the caller's transaction, which is what the
relay already drains: a state change and its announcement commit together or not at all.
"""

from __future__ import annotations

import uuid

from app.modules.platform.models import OutboxEvent

#: The stream a consumer subscribes to for call lifecycle.
VOICE_SESSION_STREAM = "voice.sessions"

#: What kind of lifecycle moment the row announces. A consumer that only cares about ended calls
#: reads ``ended``; one that keeps a live-call count reads ``started`` and ``resumed`` too.
EVENT_STARTED = "started"
EVENT_RESUMED = "resumed"
EVENT_STATE_CHANGED = "state_changed"
#: The audio socket went away while the call was still live. The session is NOT closed: the
#: browser reconnects to the same call, and a drop that is really a hang-up ends in ``ended``
#: when the close arrives. This exists so the rest of the system hears the gap instead of
#: waiting for a call that already lost its media.
EVENT_DISCONNECTED = "disconnected"


def session_event(
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID,
    state: str,
    previous_state: str | None = None,
    reason: str | None = None,
    event: str = EVENT_STATE_CHANGED,
) -> OutboxEvent:
    """The row a call's transition stages. Nothing is published from here."""
    payload: dict[str, object] = {
        "session_id": str(voice_session_id),
        "tenant_id": str(tenant_id),
        "state": state,
        "event": event,
    }
    if previous_state is not None:
        payload["previous_state"] = previous_state
    if reason is not None:
        payload["reason"] = reason
    return OutboxEvent(
        id=uuid.uuid4(),
        aggregate_type="voice_session",
        aggregate_id=voice_session_id,
        stream=VOICE_SESSION_STREAM,
        payload=payload,
        meta={"tenant_id": str(tenant_id)},
        # Stated here rather than left to the column default: the relay claims rows by status,
        # and a row that only becomes "pending" after a flush is invisible to anything reading
        # the object before that.
        status="pending",
    )


async def emit_session_event(
    session,
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID,
    state: str,
    previous_state: str | None = None,
    reason: str | None = None,
    event: str = EVENT_STATE_CHANGED,
) -> OutboxEvent:
    """Stage one transition for the relay to publish with the commit it belongs to."""
    row = session_event(
        tenant_id=tenant_id,
        voice_session_id=voice_session_id,
        state=state,
        previous_state=previous_state,
        reason=reason,
        event=event,
    )
    session.add(row)
    return row
