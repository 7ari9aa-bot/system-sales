"""Max-turns is an episode cap, not a lifetime mute; no-handover is not silence.

Two customer-facing failures shared one shape — the agent simply never
answered again:

* ``customer_agent.max_turns_before_handoff`` counted every AI reply the
  conversation had EVER received, so a long-lived thread crossed the
  default 5 once and every later message hit the cap forever, even after
  staff had served the customer and resolved the matter.
* With ``customer_agent.handoff_enabled`` off, hitting that cap (or a
  blocked reply) returned without a word: no handover row, no message.

The cap now counts only the current episode — since the last staff reply
or resolved handover — and a capped/blocked turn with handover disabled
sends a fallback that promises no human.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.modules.ai import hooks
from app.modules.ai.agents.customer.turn import TurnOutcome
from app.modules.ai.hooks import _ai_replies_in_current_episode, maybe_auto_reply
from app.modules.ai.models import Agent, AIHandover
from app.modules.conversations.models import Message
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer
from app.modules.settings.service import SettingsService

_BASE = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def _message(tenant_id, conversation_id, *, sender_type, minutes, direction="outbound"):
    return Message(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        direction=direction,
        sender_type=sender_type,
        body="x",
        created_at=_BASE + timedelta(minutes=minutes),
    )


async def _conversation(db, tenant_id):
    customer = Customer(tenant_id=tenant_id, name="Episode Customer")
    db.add(customer)
    await db.flush()
    conversation = await ConversationService.get_or_create(
        db, tenant_id, customer_id=customer.id, channel="webchat"
    )
    await db.flush()
    return customer, conversation


async def test_episode_count_resets_on_staff_reply_and_resolved_handover(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    _customer, conversation = await _conversation(db, tenant_id)
    # Five AI replies in the first episode...
    db.add_all(_message(tenant_id, conversation.id, sender_type="ai", minutes=i) for i in range(5))
    await db.flush()
    assert await _ai_replies_in_current_episode(db, tenant_id, conversation.id) == 5

    # ...a staff member answers, and the count starts over.
    db.add(_message(tenant_id, conversation.id, sender_type="agent", minutes=10))
    db.add_all(
        _message(tenant_id, conversation.id, sender_type="ai", minutes=11 + i) for i in range(2)
    )
    await db.flush()
    assert await _ai_replies_in_current_episode(db, tenant_id, conversation.id) == 2

    # A resolved handover is also an episode boundary, even with no staff
    # message after it.
    db.add(
        AIHandover(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            reason="customer_request",
            status="resolved",
            resolved_at=_BASE + timedelta(minutes=20),
        )
    )
    await db.flush()
    assert await _ai_replies_in_current_episode(db, tenant_id, conversation.id) == 0


async def _seed_agent_and_inbound(db, tenant_id, *, ai_replies: int, staff_after: bool):
    db.add(
        Agent(
            tenant_id=tenant_id,
            kind="customer",
            name="Sales Agent",
            model="fast",
            system_prompt="s",
            is_active=True,
        )
    )
    _customer, conversation = await _conversation(db, tenant_id)
    db.add_all(
        _message(tenant_id, conversation.id, sender_type="ai", minutes=i) for i in range(ai_replies)
    )
    if staff_after:
        db.add(_message(tenant_id, conversation.id, sender_type="agent", minutes=ai_replies + 1))
    await db.flush()
    inbound = await ConversationService.add_message(
        db,
        tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="عايز أعرف السعر",
    )
    await db.flush()
    return conversation, inbound


async def _outbound_bodies(db, tenant_id, conversation_id):
    rows = (
        (
            await db.execute(
                select(Message)
                .where(
                    Message.tenant_id == tenant_id,
                    Message.conversation_id == conversation_id,
                    Message.direction == "outbound",
                    Message.sender_type == "ai",
                    Message.reply_to_message_id.is_not(None),
                )
                .order_by(Message.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [row.body for row in rows]


async def test_staff_reply_rearms_the_agent_after_the_cap(db, tenant_ctx, monkeypatch):
    """Lifetime count would mute this thread; the episode count answers."""
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound = await _seed_agent_and_inbound(
        db, tenant_id, ai_replies=5, staff_after=True
    )
    await SettingsService(db, tenant_id).set("customer_agent.max_turns_before_handoff", 5)

    async def fake_turn(session, turn_input):
        return TurnOutcome(reply="تمام، أقدر أساعدك")

    monkeypatch.setattr(hooks, "run_customer_turn", fake_turn)

    await maybe_auto_reply(db, tenant_id, conversation.id)

    assert await _outbound_bodies(db, tenant_id, conversation.id) == ["تمام، أقدر أساعدك"]
    handovers = (
        (await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert handovers == []


async def test_max_turns_with_handoff_disabled_sends_a_fallback_not_silence(
    db, tenant_ctx, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound = await _seed_agent_and_inbound(
        db, tenant_id, ai_replies=5, staff_after=False
    )
    await SettingsService(db, tenant_id).set("customer_agent.max_turns_before_handoff", 5)
    await SettingsService(db, tenant_id).set("customer_agent.handoff_enabled", False)

    async def must_not_run(session, turn_input):  # pragma: no cover - the cap fires first
        raise AssertionError("the turn must not run past the cap")

    monkeypatch.setattr(hooks, "run_customer_turn", must_not_run)

    await maybe_auto_reply(db, tenant_id, conversation.id)

    bodies = await _outbound_bodies(db, tenant_id, conversation.id)
    assert len(bodies) == 1
    # The fallback promises no human — handover is disabled, none is coming.
    assert "الفريق" not in bodies[0]
    assert "موظف" not in bodies[0]
    handovers = (
        (await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert handovers == []


async def test_blocked_reply_with_handoff_disabled_sends_a_fallback_not_silence(
    db, tenant_ctx, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    conversation, _inbound = await _seed_agent_and_inbound(
        db, tenant_id, ai_replies=0, staff_after=False
    )
    await SettingsService(db, tenant_id).set("customer_agent.handoff_enabled", False)

    async def blocked_turn(session, turn_input):
        return TurnOutcome(reply=None, blocked_reason="guardrail:test")

    monkeypatch.setattr(hooks, "run_customer_turn", blocked_turn)

    await maybe_auto_reply(db, tenant_id, conversation.id)

    bodies = await _outbound_bodies(db, tenant_id, conversation.id)
    assert len(bodies) == 1
    assert "الفريق" not in bodies[0]
    handovers = (
        (await db.execute(select(AIHandover).where(AIHandover.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert handovers == []
