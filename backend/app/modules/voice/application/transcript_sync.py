"""A spoken turn becomes a message in the conversation, not a parallel record.

The voice tables answer "what did this call do"; the conversation answers "what was said". Until
this module there was no bridge, so a spoken question could not be found by the next typed one and
a reconnect could not resume anything. Everything here writes INTO ``ai_chat_messages``: the turn
row keeps the two ids (``user_message_id``/``assistant_message_id``) and never a second copy of the
words.

Two rules are enforced rather than documented:

* A session with no ``ai_chat_thread_id`` cannot record a turn. Guessing a thread would attach a
  stranger's words to somebody's conversation, so it is refused.
* A turn with no heard words is not a message. An empty transcript is a failed recognition, not a
  user who said nothing, and writing it would put a blank bubble in the timeline.

Ordering is the conversation's own (``sequence_no`` = max + 1), so a spoken turn and a typed turn
interleave correctly and a repeated write cannot jump the queue.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, or_, select, text, update

from app.modules.ai.models import AIChatMessage
from app.modules.voice.domain.models import VoiceTurnRow

VOICE_MODALITY = "live_voice"
TranscriptStatus = Literal["partial", "final"]
_VALID_STATUS: frozenset[str] = frozenset({"partial", "final"})


class TranscriptError(ValueError):
    """A spoken turn that cannot honestly become a message in the conversation."""


@dataclass(frozen=True, slots=True)
class TranscriptPlan:
    """The two messages a turn will become, before anything is written."""

    thread_id: uuid.UUID
    user_text: str
    assistant_text: str | None
    transcript_status: str


@dataclass(frozen=True, slots=True)
class TurnMessages:
    """What the turn row keeps: the ids of the messages it became."""

    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID | None = None
    replayed: bool = False


def plan_turn(
    *,
    thread_id: uuid.UUID | None,
    user_text: str | None,
    assistant_text: str | None = None,
    transcript_status: str = "final",
) -> TranscriptPlan:
    """Validate a turn and turn it into a plan, or refuse it."""
    if thread_id is None:
        raise TranscriptError(
            "this voice session belongs to no conversation, so its words have nowhere to go"
        )
    clean = (user_text or "").strip()
    if not clean:
        raise TranscriptError("a turn with no recognised words is not a message")
    if transcript_status not in _VALID_STATUS:
        raise TranscriptError(
            f"transcript_status must be one of {sorted(_VALID_STATUS)}, not {transcript_status!r}"
        )
    reply = (assistant_text or "").strip() or None
    return TranscriptPlan(
        thread_id=thread_id,
        user_text=clean,
        assistant_text=reply,
        transcript_status=transcript_status,
    )


def _message(
    *,
    tenant_id: uuid.UUID,
    plan: TranscriptPlan,
    voice_session_id: uuid.UUID | None,
    sequence_no: int,
    role: str,
    content: str,
    idempotency_key: str | None,
) -> AIChatMessage:
    spoken = VOICE_MODALITY
    return AIChatMessage(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        thread_id=plan.thread_id,
        sequence_no=sequence_no,
        role=role,
        status="completed",
        content=content,
        idempotency_key=idempotency_key,
        # The row says how it arrived and how it was answered. Text keeps NULL, which is what
        # every message written before this column existed already reads as.
        input_modality=spoken if role == "user" else None,
        output_modality=spoken if role != "user" else None,
        voice_session_id=voice_session_id,
        transcript_status=plan.transcript_status,
    )


async def record_turn(
    session: Any,
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID | None,
    plan: TranscriptPlan,
    idempotency_key: str | None = None,
) -> TurnMessages:
    """Write the plan into the conversation and return the ids the turn should keep."""
    key = (idempotency_key or "").strip() or None

    if key is not None:
        # A worker that reconnects mid-turn replays the same key. Returning the existing message
        # is the whole point: the user must not see their question twice, and the backend must
        # not run the same analysis twice.
        existing = (
            await session.execute(
                select(AIChatMessage).where(
                    AIChatMessage.tenant_id == tenant_id,
                    AIChatMessage.thread_id == plan.thread_id,
                    AIChatMessage.idempotency_key == key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return TurnMessages(user_message_id=existing.id, replayed=True)

    next_seq = (
        await session.execute(
            select(func.coalesce(func.max(AIChatMessage.sequence_no), 0)).where(
                AIChatMessage.tenant_id == tenant_id,
                AIChatMessage.thread_id == plan.thread_id,
            )
        )
    ).scalar_one() + 1

    user_row = _message(
        tenant_id=tenant_id,
        plan=plan,
        voice_session_id=voice_session_id,
        sequence_no=next_seq,
        role="user",
        content=plan.user_text,
        idempotency_key=key,
    )
    session.add(user_row)

    assistant_row: AIChatMessage | None = None
    if plan.assistant_text is not None:
        assistant_row = _message(
            tenant_id=tenant_id,
            plan=plan,
            voice_session_id=voice_session_id,
            sequence_no=next_seq + 1,
            role="assistant",
            content=plan.assistant_text,
            idempotency_key=None,
        )
        session.add(assistant_row)

    await session.flush()
    return TurnMessages(
        user_message_id=user_row.id,
        assistant_message_id=assistant_row.id if assistant_row is not None else None,
    )


async def link_turn(session: Any, *, turn_id: uuid.UUID, messages: TurnMessages) -> None:
    """Point the turn row at the messages it became."""
    await session.execute(
        update(VoiceTurnRow)
        .where(VoiceTurnRow.id == turn_id)
        .values(
            user_message_id=messages.user_message_id,
            assistant_message_id=messages.assistant_message_id,
        )
    )
    await session.flush()


async def sync_turn(
    session: Any,
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID,
    thread_id: uuid.UUID | None,
    turn_id: uuid.UUID | None = None,
    user_text: str | None,
    assistant_text: str | None = None,
    transcript_status: str = "final",
    idempotency_key: str | None = None,
) -> TurnMessages:
    """The whole job for one turn: validate, write the messages, link the turn row."""
    plan = plan_turn(
        thread_id=thread_id,
        user_text=user_text,
        assistant_text=assistant_text,
        transcript_status=transcript_status,
    )
    messages = await record_turn(
        session,
        tenant_id=tenant_id,
        voice_session_id=voice_session_id,
        plan=plan,
        idempotency_key=idempotency_key,
    )
    if turn_id is not None and not messages.replayed:
        await link_turn(session, turn_id=turn_id, messages=messages)
    return messages


#: The modality a spoken turn is stored with. A typed message has no turn row at all.
SPOKEN_MODALITY = "live_voice"


async def spoken_message_modalities(
    session: Any, *, tenant_id: uuid.UUID, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Which of these conversation messages were spoken, and with what modality.

    The turn rows already carry the two message ids, so a reader of a thread can mark the
    spoken lines without parsing anything. A message with no row is typed: that is the whole
    distinction, and it is why the writer exists.
    """
    if not message_ids:
        return {}
    rows = (
        await session.execute(
            select(
                VoiceTurnRow.user_message_id,
                VoiceTurnRow.assistant_message_id,
                VoiceTurnRow.input_modality,
                VoiceTurnRow.output_modality,
            ).where(
                VoiceTurnRow.tenant_id == tenant_id,
                or_(
                    VoiceTurnRow.user_message_id.in_(message_ids),
                    VoiceTurnRow.assistant_message_id.in_(message_ids),
                ),
            )
        )
    ).all()
    spoken: dict[uuid.UUID, str] = {}
    for user_id, assistant_id, input_modality, output_modality in rows:
        if user_id is not None:
            spoken[user_id] = input_modality or SPOKEN_MODALITY
        if assistant_id is not None:
            spoken[assistant_id] = output_modality or SPOKEN_MODALITY
    return spoken


def _session_lock_key(session_id: uuid.UUID) -> int:
    """A stable signed 64-bit key for one session, for pg_advisory_xact_lock."""
    return int.from_bytes(session_id.bytes[:8], "big", signed=True)


async def purge_stale_voice_transcripts(
    session: Any, *, tenant_id: uuid.UUID, days: int, limit: int = 500
) -> int:
    """Delete voice-transcript messages older than ``days``. Returns rows deleted.

    A voice transcript is an ``ai_chat_messages`` row with ``voice_session_id`` set — the
    words a spoken turn became (``record_turn``). Typed messages (NULL
    ``voice_session_id``) are never touched, and neither are other tenants' rows: the
    scheduler binds the tenant GUC and the DELETE carries the tenant filter anyway,
    for tests that run without RLS.

    ``days <= 0`` deletes nothing: 0 means keep forever, the same convention as
    ``security.audit_retention_days``. The call's own record (``voice_turns``) is
    metadata, not words: its message links are ON DELETE SET NULL, so the turn row
    survives the purge unlinked. At most ``limit`` rows per call; the daily sweep
    picks up the next batch tomorrow, oldest first. The window itself is the owner's
    ``voice.transcript_retention_days`` setting (default 30); this function takes the
    resolved number so a caller cannot silently purge on a stale default.
    """
    if days is None or int(days) <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=int(days))
    result = await session.execute(
        text(
            "DELETE FROM ai_chat_messages WHERE id IN ("
            " SELECT id FROM ai_chat_messages"
            " WHERE tenant_id = :tenant_id"
            " AND voice_session_id IS NOT NULL"
            " AND created_at < :cutoff"
            " ORDER BY created_at ASC LIMIT :limit)"
        ),
        {"tenant_id": tenant_id, "cutoff": cutoff, "limit": limit},
    )
    return result.rowcount or 0


async def stamp_voice_messages(
    session: Any,
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID,
    messages: TurnMessages,
) -> None:
    """Stamp both message rows of a spoken turn as voice transcripts.

    The question is stamped when it is appended and the answer when its row
    is created, but a replayed or retried row can predate that stamping —
    and the retention purge keys on ``voice_session_id``, so an unstamped
    spoken row is a transcript that is kept forever. This runs in the same
    savepoint as ``record_voice_turn``: the turn row and the stamps land
    together or not at all. Tenant-scoped like every other write here.
    """
    await session.execute(
        update(AIChatMessage)
        .where(
            AIChatMessage.tenant_id == tenant_id,
            AIChatMessage.id == messages.user_message_id,
        )
        .values(
            input_modality=VOICE_MODALITY,
            voice_session_id=voice_session_id,
            transcript_status="final",
        )
    )
    if messages.assistant_message_id is not None:
        await session.execute(
            update(AIChatMessage)
            .where(
                AIChatMessage.tenant_id == tenant_id,
                AIChatMessage.id == messages.assistant_message_id,
            )
            .values(
                output_modality=VOICE_MODALITY,
                voice_session_id=voice_session_id,
                transcript_status="final",
            )
        )


async def record_voice_turn(
    session: Any,
    *,
    tenant_id: uuid.UUID,
    voice_session_id: uuid.UUID,
    messages: TurnMessages,
    state: str = "completed",
    speaker: str = "caller",
    completion_reason: str | None = None,
    latency_breakdown: dict | None = None,
    interruption_state: str | None = None,
) -> VoiceTurnRow:
    """The turn row: which two messages a spoken turn became.

    The words live in ``ai_chat_messages``; this row is the call's own record of the turn, so a
    reader can tell a spoken turn from a typed one without parsing the conversation, and an
    interrupted answer can keep the reason it was never heard.
    """
    # The sequence is read-then-written, and two writers can hold this session at once: a
    # reconnect opens a new socket while the old loop is still finishing a turn. Without a lock
    # both compute the same next number and the unique index refuses the second insert — the turn
    # keeps its words in ai_chat_messages but loses its row here, so the call's own record of it
    # disappears silently. A transaction-scoped lock per session makes the pair atomic, and it is
    # released by the same commit that writes the row.
    # The key is an int computed from the session id, never caller text, so it goes into the
    # statement itself: fake sessions in the tests take a statement and nothing else.
    lock_key = _session_lock_key(voice_session_id)
    await session.execute(text(f"SELECT pg_advisory_xact_lock({lock_key})"))
    next_seq = (
        await session.execute(
            select(func.coalesce(func.max(VoiceTurnRow.sequence_number), 0)).where(
                VoiceTurnRow.session_id == voice_session_id
            )
        )
    ).scalar_one() + 1
    row = VoiceTurnRow(
        id=uuid.uuid4(),
        session_id=voice_session_id,
        tenant_id=tenant_id,
        sequence_number=next_seq,
        speaker=speaker,
        state=state,
        input_modality=VOICE_MODALITY,
        output_modality=VOICE_MODALITY,
        user_message_id=messages.user_message_id,
        assistant_message_id=messages.assistant_message_id,
        completion_reason=completion_reason,
        # The carrier's per-turn numbers (latency, STT confidence,
        # interruption) persist on the turn row — they used to exist
        # only in log lines, so no p50/p95 could ever be answered.
        latency_breakdown=dict(latency_breakdown) if latency_breakdown else None,
        interruption_state=interruption_state[:32] if interruption_state else None,
    )
    session.add(row)
    return row
