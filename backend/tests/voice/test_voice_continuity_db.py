"""A spoken turn lands in the conversation that was typed into.

Pressing the call button used to open a second conversation: the voice session always created its
own thread, so a merchant who typed a question and then talked got two separate conversations
with the same assistant. That is the opposite of "one assistant, two ways to talk to it".

Measured on the real database the CI shards provide: given the thread the client is already in,
the session continues it; without one it still opens its own; a thread from another shop is
refused with 404 semantics rather than adopted.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.core.db import bind_tenant
from app.core.errors import NotFoundError
from app.modules.ai.assistant.contracts import LIVE_VOICE, TEXT, AssistantTurnInput
from app.modules.ai.assistant.service import AssistantTurnService
from app.modules.ai.chat import service as chat_service
from app.modules.ai.models import Agent
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.session_thread import ensure_session_thread
from app.modules.voice.domain.models import VoiceSessionRow
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.infrastructure.sql_store import SqlSessionStore

SCOPES = frozenset({"assistant:use"})


async def _agent(db, tenant_id):
    agent = Agent(tenant_id=tenant_id, kind="sales_intelligence", name="مساعد المبيعات")
    db.add(agent)
    await db.flush()
    return agent


async def _session(db, tenant_ctx):
    manager = VoiceSessionManager(SqlSessionStore(db))
    return await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=tenant_ctx.user.id,
        tenant_id=tenant_ctx.tenant_id,
        held_scopes=SCOPES,
        client_key=f"tab-{uuid.uuid4().hex[:8]}",
    )


async def _threads(db, tenant_id) -> int:
    return (
        await db.execute(
            sa.text("SELECT count(*) FROM ai_chat_threads WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        )
    ).scalar_one()


async def test_the_call_button_continues_the_typed_conversation(db, tenant_ctx) -> None:
    agent = await _agent(db, tenant_ctx.tenant_id)
    typed = await chat_service.create_thread(db, tenant_ctx, title="محادثة")
    record = await _session(db, tenant_ctx)

    thread_id = await ensure_session_thread(
        db, tenant_ctx, session_id=record.session_id, thread_id=typed.id
    )

    assert thread_id == typed.id
    row = (
        await db.execute(sa.select(VoiceSessionRow).where(VoiceSessionRow.id == record.session_id))
    ).scalar_one()
    assert row.ai_chat_thread_id == typed.id
    # one conversation, not two: the call did not open a thread of its own
    assert await _threads(db, tenant_ctx.tenant_id) == 1
    # and the same brain answers both ways — one agent row, the thread's agent
    stored = (
        await db.execute(
            sa.text("SELECT agent_id FROM ai_chat_threads WHERE id = :i"), {"i": str(typed.id)}
        )
    ).scalar_one()
    assert stored == agent.id


async def test_a_session_without_a_thread_still_opens_its_own(db, tenant_ctx) -> None:
    await _agent(db, tenant_ctx.tenant_id)
    record = await _session(db, tenant_ctx)

    thread_id = await ensure_session_thread(db, tenant_ctx, session_id=record.session_id)
    again = await ensure_session_thread(db, tenant_ctx, session_id=record.session_id)

    assert thread_id == again
    assert await _threads(db, tenant_ctx.tenant_id) == 1


async def test_another_shops_thread_is_never_adopted(db, make_tenant, tenant_ctx) -> None:

    await _agent(db, tenant_ctx.tenant_id)
    mine = await chat_service.create_thread(db, tenant_ctx, title="محادثة")

    other = await make_tenant(slug=f"t-{uuid.uuid4().hex[:10]}", name="Other Shop")
    # The row must BELONG to the other shop: voice_sessions is RLS-forced, so inserting it while
    # bound to a different tenant is refused — and a test that only passes because the row went
    # in under the wrong tenant proves nothing about isolation.
    await bind_tenant(db, other.id)
    their_session = await _session(
        db,
        type("Ctx", (), {"tenant_id": other.id, "user": tenant_ctx.user})(),
    )
    await bind_tenant(db, tenant_ctx.tenant_id)

    with pytest.raises(NotFoundError):
        await ensure_session_thread(
            db, tenant_ctx, session_id=their_session.session_id, thread_id=mine.id
        )


async def test_a_typed_turn_and_a_spoken_turn_are_two_carriers_of_one_conversation(
    db, tenant_ctx, monkeypatch
) -> None:
    """Both carriers go through the same door and leave rows on the same thread.

    The thread and the agent are what the merchant experiences as "one assistant";
    the carrier is only how the words arrived. So this test does not stop at the
    session row: it runs a text turn and a live-voice turn through
    AssistantTurnService against the real database and then reads the answers back
    with SQL, checking they share a thread and that the thread still names the one
    agent that answered both.

    The model runtime is replaced, deliberately: what is measured here is the
    conversation's identity, not the quality of an answer, and a real model call
    would cost money and make the test non-deterministic. The real runtime is
    covered by tests/ai and by the live probes recorded on the goal.
    """
    from app.modules.ai.chat import turns as chat_turns
    from app.modules.ai.models import AIChatMessage

    agent = await _agent(db, tenant_ctx.tenant_id)
    typed = await chat_service.create_thread(db, tenant_ctx, title="محادثة")
    record = await _session(db, tenant_ctx)
    await ensure_session_thread(db, tenant_ctx, session_id=record.session_id, thread_id=typed.id)

    async def _stub_turn(session, ctx, thread, *, on_delta=None, **_kwargs):
        """Write the answer row the real runtime writes, without calling a model.

        ``run_chat_turn`` takes ``on_delta`` since the live-streaming turn
        landed; the stub stands in for it, so it must accept the same call.
        """
        _ = on_delta
        sequence_no = (
            await session.execute(
                sa.text(
                    "SELECT coalesce(max(sequence_no), 0) + 1 FROM ai_chat_messages "
                    "WHERE thread_id = :t"
                ),
                {"t": str(thread.id)},
            )
        ).scalar_one()
        row = AIChatMessage(
            tenant_id=thread.tenant_id,
            thread_id=thread.id,
            sequence_no=sequence_no,
            role="assistant",
            status="completed",
            content=f"answer-{sequence_no}",
        )
        session.add(row)
        await session.flush()
        return row

    monkeypatch.setattr(chat_turns, "run_chat_turn", _stub_turn)

    service = AssistantTurnService()
    text_turn = await service.run(
        db,
        tenant_ctx,
        typed,
        AssistantTurnInput(tenant_id=tenant_ctx.tenant_id, thread_id=typed.id, modality=TEXT),
    )
    voice_turn = await service.run(
        db,
        tenant_ctx,
        typed,
        AssistantTurnInput(
            tenant_id=tenant_ctx.tenant_id,
            thread_id=typed.id,
            modality=LIVE_VOICE,
            voice_session_id=record.session_id,
        ),
    )

    # One conversation answered both, and the same agent is named by both results.
    assert text_turn.thread_id == voice_turn.thread_id == typed.id
    assert text_turn.agent_id == voice_turn.agent_id == agent.id
    assert text_turn.modality == TEXT
    assert voice_turn.modality == LIVE_VOICE

    # Read back from the database, not from the objects the service returned.
    answers = (
        await db.execute(
            sa.text(
                "SELECT m.thread_id, t.agent_id FROM ai_chat_messages m "
                "JOIN ai_chat_threads t ON t.id = m.thread_id "
                "WHERE m.thread_id = :t AND m.role = 'assistant' ORDER BY m.sequence_no"
            ),
            {"t": str(typed.id)},
        )
    ).all()
    assert len(answers) == 2
    assert {str(row.thread_id) for row in answers} == {str(typed.id)}
    assert {row.agent_id for row in answers} == {agent.id}
    # The call did not open a second conversation for the spoken turn.
    assert await _threads(db, tenant_ctx.tenant_id) == 1
