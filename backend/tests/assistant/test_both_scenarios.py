"""The rows that only exist because chat and voice are one system, not two products.

A merchant who types a question and then presses call must meet the same assistant, the same
conversation and the same number. These tests take the two rows of the matrix whose promise is a
server-side guarantee and prove it on the real database: the spoken turns of a call land in the
thread as ordinary lines marked as spoken, once each, and the vocabulary the voice side speaks maps
onto the very metrics the chat tool reads, so the same question cannot get two different numbers
because it arrived through a different door.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.modules.ai.chat import service as chat_service
from app.modules.ai.models import Agent, AIChatMessage
from app.modules.voice.application.session_manager import VoiceSessionManager
from app.modules.voice.application.session_thread import ensure_session_thread
from app.modules.voice.application.transcript_sync import (
    SPOKEN_MODALITY,
    TurnMessages,
    record_voice_turn,
    spoken_message_modalities,
)
from app.modules.voice.domain.metrics import METRIC_REGISTRY, NO_LIVE_EQUIVALENT
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.infrastructure.sql_store import SqlSessionStore

SCOPES = frozenset({"assistant:use"})


async def _agent(db, tenant_id):
    agent = Agent(tenant_id=tenant_id, kind="sales_intelligence", name="مساعد المبيعات")
    db.add(agent)
    await db.flush()
    return agent


async def _call(db, tenant_ctx):
    manager = VoiceSessionManager(SqlSessionStore(db))
    return await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=tenant_ctx.user.id,
        tenant_id=tenant_ctx.tenant_id,
        held_scopes=SCOPES,
        client_key=f"tab-{uuid.uuid4().hex[:8]}",
    )


async def _reply(db, tenant_ctx, thread, *, after: int, text: str) -> AIChatMessage:
    """The assistant's line, written the way the runner writes it: same thread, next number."""
    row = AIChatMessage(
        tenant_id=tenant_ctx.tenant_id,
        thread_id=thread.id,
        sequence_no=after + 1,
        role="assistant",
        status="completed",
        content=text,
    )
    db.add(row)
    await db.flush()
    return row


# --------------------------------------------------------------- both-10
@pytest.mark.asyncio
async def test_both_10_three_spoken_turns_read_as_three_voice_lines_in_the_thread(db, tenant_ctx):
    """both-10: a call with three questions leaves three lines, each marked spoken, none twice."""
    await _agent(db, tenant_ctx.tenant_id)
    thread = await chat_service.create_thread(db, tenant_ctx, title="محادثة")
    call = await _call(db, tenant_ctx)
    await ensure_session_thread(db, tenant_ctx, session_id=call.session_id, thread_id=thread.id)

    questions = ["مبيعات النهاردة كام؟", "أكبر صنف إيه؟", "مين أفضل زبون؟"]
    for question in questions:
        asked, _ = await chat_service.append_user_message(
            db, tenant_ctx, thread, content=question, idempotency_key=None
        )
        answered = await _reply(db, tenant_ctx, thread, after=asked.sequence_no, text="الرد")
        await record_voice_turn(
            db,
            tenant_id=tenant_ctx.tenant_id,
            voice_session_id=call.session_id,
            messages=TurnMessages(user_message_id=asked.id, assistant_message_id=answered.id),
        )
    await db.flush()

    messages = await chat_service.list_messages(db, tenant_ctx, thread, limit=50)
    # list_messages reads newest first; the thread as a person reads it is the reverse.
    lines = list(reversed(messages))
    assert len(lines) == 6, "three turns are three questions and three answers, nothing else"

    ids = [line.id for line in lines]
    assert len(set(ids)) == len(ids), "a turn must not appear twice"

    spoken = await spoken_message_modalities(db, tenant_id=tenant_ctx.tenant_id, message_ids=ids)
    # Every one of the six lines was said out loud in the call.
    assert set(spoken) == set(ids)
    assert set(spoken.values()) == {SPOKEN_MODALITY}

    # And the words are the words: the questions are in the thread in order, not summarised.
    said = [line.content for line in lines if line.role == "user"]
    assert said == questions


@pytest.mark.asyncio
async def test_both_10_a_typed_line_after_the_call_is_not_marked_spoken(db, tenant_ctx):
    """both-10: the call ends, the merchant types, and the typed line is not called spoken."""
    await _agent(db, tenant_ctx.tenant_id)
    thread = await chat_service.create_thread(db, tenant_ctx, title="محادثة")
    call = await _call(db, tenant_ctx)
    await ensure_session_thread(db, tenant_ctx, session_id=call.session_id, thread_id=thread.id)

    asked, _ = await chat_service.append_user_message(
        db, tenant_ctx, thread, content="مبيعات النهاردة كام؟", idempotency_key=None
    )
    answered = await _reply(db, tenant_ctx, thread, after=asked.sequence_no, text="الرد")
    await record_voice_turn(
        db,
        tenant_id=tenant_ctx.tenant_id,
        voice_session_id=call.session_id,
        messages=TurnMessages(user_message_id=asked.id, assistant_message_id=answered.id),
    )
    typed, _ = await chat_service.append_user_message(
        db, tenant_ctx, thread, content="وكمّل اللي كنا فيه", idempotency_key=None
    )
    await db.flush()

    spoken = await spoken_message_modalities(
        db,
        tenant_id=tenant_ctx.tenant_id,
        message_ids=[asked.id, answered.id, typed.id],
    )

    assert spoken[asked.id] == SPOKEN_MODALITY
    assert spoken[answered.id] == SPOKEN_MODALITY
    assert typed.id not in spoken


# --------------------------------------------------------------- both-03
def test_both_03_every_spoken_metric_is_a_metric_the_chat_tool_can_read():
    """both-03: the voice vocabulary has no arithmetic of its own, only names of chat metrics."""
    live = set(_analytics_metric_names())
    spoken = {code: d.analytics_metric for code, d in METRIC_REGISTRY.items()}

    # A spoken metric either names the analytics metric that answers it, or is declared as having
    # no counterpart with a written reason. Silence is the one thing not allowed: an undeclared
    # None is a question the assistant would answer with nothing.
    undeclared = [
        code for code, target in spoken.items() if target is None and code not in NO_LIVE_EQUIVALENT
    ]
    assert undeclared == [], f"spoken metrics with no live counterpart and no reason: {undeclared}"
    assert all(NO_LIVE_EQUIVALENT[code].strip() for code in NO_LIVE_EQUIVALENT)

    invented = {
        code: target for code, target in spoken.items() if target is not None and target not in live
    }
    assert invented == {}, f"spoken metrics pointing at metrics that do not exist: {invented}"


def _analytics_metric_names() -> list[str]:
    """The names the analytics registry accepts — the vocabulary the chat tool reads."""
    from app.modules.analytics.semantic import all_metrics

    return list(all_metrics())


@pytest.mark.asyncio
async def test_both_03_the_same_metric_read_twice_returns_one_number(db, tenant_ctx):
    """both-03: two readers of one metric read the same row, so the two channels cannot differ."""
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with
    from app.modules.ai.tools import TOOLS

    TOOLS.pop("si_metric", None)
    from app.modules.ai.agents.sales_intelligence import tools as si_tools

    si_tools.register_si_tools()

    # A spoken name that does have a live counterpart: the one the phone would say.
    # order_count is spoken as «عدد الطلبات» and answered by one direct read.
    target = METRIC_REGISTRY["order_count"].analytics_metric
    with asking_with({"orders:read", "finance:read", "analytics:read"}):
        first = await TOOLS["si_metric"].handler(
            db, tenant_ctx.tenant_id, mode="value", metric_name=target
        )
        second = await TOOLS["si_metric"].handler(
            db, tenant_ctx.tenant_id, mode="value", metric_name=target
        )

    def value(result, name: str) -> float:
        for entry in result["summary"]["metrics"]:
            if entry["metric"] == name:
                return float(entry["summary"]["value"])
        raise AssertionError(f"{name} missing from {result['summary']}")

    # Two reads, one number: nothing about the second read knows which channel asked.
    assert value(first, target) == value(second, target)
    # And that number is the table's own count, not a second opinion about it.
    assert value(first, target) == float(await _orders(db, tenant_ctx.tenant_id))


async def _orders(db, tenant_id) -> int:
    return (
        await db.execute(
            sa.text("SELECT count(*) FROM orders WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
    ).scalar_one()
