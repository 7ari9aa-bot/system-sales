"""G9 — voice transcripts are kept for a window the owner controls, then deleted.

The audit (agent.md §3.5, U4) found NO voice-transcript retention/purge job: turns are
stored as ``ai_chat_messages`` rows (``voice_session_id`` set, via
``voice.application.transcript_sync``) and nothing ever deleted them. The decided policy
is transcripts-only — audio is not retained, transcripts are — so the purge deletes the
words (the message rows) once they outlive ``voice.transcript_retention_days`` and keeps
everything else: the call's own record (``voice_turns`` rows, whose message links go
NULL), recent transcripts, typed messages, and other tenants' rows.

The daily job is ``voice.transcript_purge`` (same shape as ``ai.reasoning_purge``):
tenant-scoped, reads the window from settings, ``0`` means keep forever.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text

from app.core.db import bind_tenant
from app.modules.ai.models import Agent, AIChatMessage, AIChatThread
from app.modules.settings.service import SettingsService
from app.modules.voice.domain.models import VoiceSessionRow, VoiceTurnRow


async def _thread(db, tenant_ctx):
    agent = Agent(tenant_id=tenant_ctx.tenant_id, kind="sales_intelligence", name="SI")
    db.add(agent)
    await db.flush()
    thread = AIChatThread(
        tenant_id=tenant_ctx.tenant_id,
        agent_id=agent.id,
        title="t",
        created_by_user_id=tenant_ctx.user.id,
    )
    db.add(thread)
    await db.flush()
    return thread


async def _message(db, tenant_id, thread_id, seq, *, role, voice_session_id, content):
    row = AIChatMessage(
        tenant_id=tenant_id,
        thread_id=thread_id,
        sequence_no=seq,
        role=role,
        status="completed",
        content=content,
        voice_session_id=voice_session_id,
    )
    db.add(row)
    await db.flush()
    return row


async def _backdate(db, row_id, days):
    await db.execute(
        text(
            "UPDATE ai_chat_messages SET created_at = now() - make_interval(days => :days)"
            " WHERE id = :id"
        ),
        {"days": days, "id": row_id},
    )
    await db.flush()


async def _exists(db, row_id):
    return (
        await db.execute(text("SELECT 1 FROM ai_chat_messages WHERE id = :id"), {"id": row_id})
    ).scalar_one_or_none() is not None


async def test_purge_deletes_only_expired_voice_transcripts(db, tenant_ctx):
    """Old spoken words go; recent spoken words and old typed words stay."""
    from app.modules.voice.application.transcript_sync import purge_stale_voice_transcripts

    thread = await _thread(db, tenant_ctx)
    voice_session = uuid.uuid4()
    old_voice_user = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        1,
        role="user",
        voice_session_id=voice_session,
        content="old spoken question",
    )
    old_voice_assistant = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        2,
        role="assistant",
        voice_session_id=voice_session,
        content="old spoken answer",
    )
    recent_voice = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        3,
        role="user",
        voice_session_id=voice_session,
        content="recent spoken question",
    )
    old_typed = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        4,
        role="user",
        voice_session_id=None,
        content="old typed question",
    )
    await _backdate(db, old_voice_user.id, 31)
    await _backdate(db, old_voice_assistant.id, 31)
    await _backdate(db, old_typed.id, 31)

    deleted = await purge_stale_voice_transcripts(db, tenant_id=tenant_ctx.tenant_id, days=30)

    assert deleted == 2
    assert not await _exists(db, old_voice_user.id)
    assert not await _exists(db, old_voice_assistant.id)
    assert await _exists(db, recent_voice.id)
    assert await _exists(db, old_typed.id)


async def test_purge_leaves_other_tenants_alone(db, tenant_ctx, make_tenant):
    """Tenant scope is by construction (GUC) and by the explicit filter."""
    from app.modules.voice.application.transcript_sync import purge_stale_voice_transcripts

    other = await make_tenant(name="Other")
    await bind_tenant(db, other.id)
    agent = Agent(tenant_id=other.id, kind="sales_intelligence", name="SI")
    db.add(agent)
    await db.flush()
    thread = AIChatThread(
        tenant_id=other.id,
        agent_id=agent.id,
        title="t",
        created_by_user_id=tenant_ctx.user.id,
    )
    db.add(thread)
    await db.flush()
    foreign = await _message(
        db,
        other.id,
        thread.id,
        1,
        role="user",
        voice_session_id=uuid.uuid4(),
        content="another shop's call",
    )
    await _backdate(db, foreign.id, 31)
    await bind_tenant(db, tenant_ctx.tenant_id)

    deleted = await purge_stale_voice_transcripts(db, tenant_id=tenant_ctx.tenant_id, days=30)

    assert deleted == 0
    await bind_tenant(db, other.id)
    assert await _exists(db, foreign.id)


async def test_purge_keeps_the_turn_row_but_nulls_its_message_links(db, tenant_ctx):
    """The call's own record is metadata, not words: it survives, unlinked."""
    from app.modules.voice.application.transcript_sync import purge_stale_voice_transcripts

    thread = await _thread(db, tenant_ctx)
    session_id = uuid.uuid4()
    session_row = VoiceSessionRow(
        id=session_id,
        tenant_id=tenant_ctx.tenant_id,
        principal_type="customer",
        persona="customer_agent",
        channel="webchat",
        state="closed",
        authentication_level=0,
        scopes=[],
        ai_chat_thread_id=thread.id,
        trace_id="trace-g9",
    )
    db.add(session_row)
    await db.flush()
    user_msg = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        1,
        role="user",
        voice_session_id=session_id,
        content="old spoken question",
    )
    assistant_msg = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        2,
        role="assistant",
        voice_session_id=session_id,
        content="old spoken answer",
    )
    await _backdate(db, user_msg.id, 31)
    await _backdate(db, assistant_msg.id, 31)
    turn = VoiceTurnRow(
        id=uuid.uuid4(),
        session_id=session_id,
        tenant_id=tenant_ctx.tenant_id,
        sequence_number=1,
        speaker="caller",
        state="completed",
        user_message_id=user_msg.id,
        assistant_message_id=assistant_msg.id,
    )
    db.add(turn)
    await db.flush()

    deleted = await purge_stale_voice_transcripts(db, tenant_id=tenant_ctx.tenant_id, days=30)

    assert deleted == 2
    await db.refresh(turn)
    assert turn.user_message_id is None
    assert turn.assistant_message_id is None


async def test_purge_with_zero_days_deletes_nothing(db, tenant_ctx):
    """0 means keep forever — the same convention as security.audit_retention_days."""
    from app.modules.voice.application.transcript_sync import purge_stale_voice_transcripts

    thread = await _thread(db, tenant_ctx)
    old_voice = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        1,
        role="user",
        voice_session_id=uuid.uuid4(),
        content="old spoken question",
    )
    await _backdate(db, old_voice.id, 400)

    assert await purge_stale_voice_transcripts(db, tenant_id=tenant_ctx.tenant_id, days=0) == 0
    assert await _exists(db, old_voice.id)


async def test_transcript_purge_handler_reads_the_retention_window(db, tenant_ctx):
    """The daily job honours the owner's window, and skips when it is 0."""
    from app.workers.scheduler_worker import _handle_voice_transcript_purge

    thread = await _thread(db, tenant_ctx)
    old_voice = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        1,
        role="user",
        voice_session_id=uuid.uuid4(),
        content="old spoken question",
    )
    await _backdate(db, old_voice.id, 31)

    # No override: the registry default (30 days) deletes the 31-day-old transcript.
    result = await _handle_voice_transcript_purge(db, tenant_ctx.tenant_id, {})
    assert result["deleted"] == 1
    assert not await _exists(db, old_voice.id)

    # The owner sets 0: the same job skips instead of deleting.
    old_voice2 = await _message(
        db,
        tenant_ctx.tenant_id,
        thread.id,
        2,
        role="user",
        voice_session_id=uuid.uuid4(),
        content="another old call",
    )
    await _backdate(db, old_voice2.id, 400)
    await SettingsService(db, tenant_ctx.tenant_id).set("voice.transcript_retention_days", 0)
    result = await _handle_voice_transcript_purge(db, tenant_ctx.tenant_id, {})
    assert result.get("skipped") is True
    assert await _exists(db, old_voice2.id)


async def test_transcript_purge_job_is_declared_recurring():
    """The sweep only runs if it is declared: RECURRING_JOBS seeds the row per tenant."""
    from app.workers import scheduler_worker as sw

    assert "voice.transcript_purge" in sw.RECURRING_JOBS
    assert sw.RECURRING_JOBS["voice.transcript_purge"][0].days == 1
    assert "voice.transcript_purge" in sw._HANDLERS


def test_voice_retention_keys_are_registered_and_enforced():
    """The two keys the UI edits: types, defaults, home, and the enforced flag."""
    from app.modules.settings.registry import SettingType, get_definition

    mode = get_definition("voice.recording_mode")
    assert mode.type == SettingType.ENUM
    assert mode.default == "off"
    assert mode.allowed_values == ("off", "with_notice", "with_consent")
    assert mode.home == ("ai", "agent-management")
    assert mode.enforced

    retention = get_definition("voice.transcript_retention_days")
    assert retention.type == SettingType.NUMBER
    assert retention.default == 30
    assert retention.min_value == 0
    assert retention.max_value == 365
    assert retention.home == ("ai", "agent-management")
    assert retention.enforced
