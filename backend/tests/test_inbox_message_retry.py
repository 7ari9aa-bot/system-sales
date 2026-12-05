"""Retry for a failed outbound message (fix #1).

A send that failed used to be a dead end: the reason was stored on the row but
never shown, and there was no way to try again short of retyping the message.
The route re-queues ONLY a failed outbound row — one conditional UPDATE, so two
concurrent retries cannot double-send — and stages a fresh message.outbound
event in the same transaction.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.core.errors import ConflictError, NotFoundError
from app.modules.conversations.models import Conversation, Message
from app.modules.conversations.routers.inbox import list_messages, retry_message
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer
from app.modules.platform.models import OutboxEvent
from tests._pos_helpers import ctx_for


async def _conversation(db, tenant_ctx, channel="whatsapp", status="open"):
    customer = Customer(tenant_id=tenant_ctx.tenant_id, name="Retry test")
    db.add(customer)
    await db.flush()
    conv = Conversation(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        channel=channel,
        status=status,
    )
    db.add(conv)
    await db.flush()
    return conv


async def _outbound(db, tenant_ctx, conv, status="failed", error="Meta refused: 131047"):
    # Inserted directly: add_message enforces the WhatsApp 24h-window policy,
    # and these tests need a failed outbound row, not a policy decision.
    msg = Message(
        tenant_id=tenant_ctx.tenant_id,
        conversation_id=conv.id,
        channel=conv.channel,
        direction="outbound",
        sender_type="agent",
        body="العرض لسه موجود",
        status=status,
        error=error,
    )
    db.add(msg)
    await db.flush()
    return msg


async def _outbox_for(db, message_id):
    rows = (
        (await db.execute(sa.select(OutboxEvent).where(OutboxEvent.aggregate_id == message_id)))
        .scalars()
        .all()
    )
    return [row for row in rows if (row.payload or {}).get("event_type") == "message.outbound"]


async def test_retry_requeues_a_failed_message_and_stages_a_fresh_event(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv)
    assert await _outbox_for(db, msg.id) == []

    await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))

    row = (await db.execute(sa.select(Message).where(Message.id == msg.id))).scalar_one()
    assert row.status == "queued"
    assert row.error is None
    staged = await _outbox_for(db, msg.id)
    assert len(staged) == 1
    assert staged[0].payload["message_id"] == str(msg.id)


async def test_retry_refuses_a_message_that_is_not_failed(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv, status="queued", error=None)

    with pytest.raises(ConflictError, match="not failed"):
        await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))


async def test_a_second_retry_while_one_is_in_flight_is_refused(db, tenant_ctx):
    """The first retry already flipped the row to queued, so the second finds
    nothing failed to claim — the idempotency the conditional UPDATE buys."""
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv)

    await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))
    with pytest.raises(ConflictError, match="not failed"):
        await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))


async def test_retry_refuses_a_missing_message(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    with pytest.raises(NotFoundError, match="message not found"):
        await retry_message(conv.id, uuid.uuid4(), ctx=await ctx_for(db, tenant_ctx, "owner"))


async def test_retry_refuses_another_conversations_message(db, tenant_ctx):
    mine = await _conversation(db, tenant_ctx)
    other = await _conversation(db, tenant_ctx)
    foreign = await _outbound(db, tenant_ctx, other)

    with pytest.raises(NotFoundError, match="message not found"):
        await retry_message(mine.id, foreign.id, ctx=await ctx_for(db, tenant_ctx, "owner"))
    # The foreign row was not touched.
    row = (await db.execute(sa.select(Message).where(Message.id == foreign.id))).scalar_one()
    assert row.status == "failed"


async def test_retry_refuses_an_inbound_message(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    inbound = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conv.id,
        direction="inbound",
        sender_type="customer",
        body="السعر؟",
    )
    inbound.status = "failed"
    inbound.error = "not a send"
    await db.flush()

    with pytest.raises(ConflictError, match="only outbound messages can be retried"):
        await retry_message(conv.id, inbound.id, ctx=await ctx_for(db, tenant_ctx, "owner"))


async def test_retry_refuses_a_closed_conversation(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx, status="closed")
    msg = await _outbound(db, tenant_ctx, conv)

    with pytest.raises(ConflictError, match="closed"):
        await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))


async def test_retry_refuses_a_message_owned_by_another_tenant(db, tenant_ctx):
    """A message (and conversation) under a different tenant must not be
    retryable from this tenant — not even to learn it exists."""
    from unittest.mock import MagicMock

    from app.modules.identity.models import Tenant
    from app.core.db import bind_tenant

    other = Tenant(slug=f"other-{uuid.uuid4().hex[:8]}", name="Other Tenant")
    db.add(other)
    await db.flush()
    await bind_tenant(db, other.id)
    customer = Customer(tenant_id=other.id, name="Foreign")
    db.add(customer)
    await db.flush()
    conv = Conversation(
        tenant_id=other.id, customer_id=customer.id, channel="whatsapp", status="open"
    )
    db.add(conv)
    await db.flush()
    msg = Message(
        tenant_id=other.id,
        conversation_id=conv.id,
        channel="whatsapp",
        direction="outbound",
        sender_type="agent",
        body="hi",
        status="failed",
        error="Meta refused",
    )
    db.add(msg)
    await db.flush()
    await bind_tenant(db, tenant_ctx.tenant_id)

    with pytest.raises(NotFoundError, match="conversation not found"):
        await retry_message(conv.id, msg.id, ctx=await ctx_for(db, tenant_ctx, "owner"))
    # The foreign row was not touched.
    await bind_tenant(db, other.id)
    row = (await db.execute(sa.select(Message).where(Message.id == msg.id))).scalar_one()
    assert row.status == "failed"


async def test_deliver_one_fails_a_message_whose_conversation_closed_after_retry(
    db, tenant_ctx
):
    """The retry re-queued the message, but the conversation was closed
    before the worker picked it up: _deliver_one must not send it."""
    from unittest.mock import MagicMock

    from app.workers.base import PermanentError
    from app.workers.message_worker import MessageWorker

    conv = await _conversation(db, tenant_ctx, status="closed")
    msg = await _outbound(db, tenant_ctx, conv, status="queued", error=None)

    worker = MessageWorker(bus=MagicMock())
    with pytest.raises(PermanentError, match="conversation is closed"):
        await worker._deliver_one(db, tenant_ctx.tenant_id, msg.id)

    row = (await db.execute(sa.select(Message).where(Message.id == msg.id))).scalar_one()
    assert row.status == "failed"
    assert row.error == "conversation is closed"


async def test_list_messages_serializes_the_failure_reason(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv, error="Meta refused: 131047")

    result = await list_messages(
        ctx=await ctx_for(db, tenant_ctx, "owner"), conversation_id=conv.id
    )
    [presented] = [item for item in result["items"] if item["id"] == str(msg.id)]
    assert presented["error"] == "Meta refused: 131047"
    assert presented["status"] == "failed"


async def test_list_messages_serializes_the_provider_error_code(db, tenant_ctx):
    """The frontend maps the code to a sentence; the raw JSON is support
    evidence, not something to print under a bubble."""
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(
        db,
        tenant_ctx,
        conv,
        error=(
            'whatsapp send failed: 400 {"error": {"message": "(#131030) something", '
            '"code": 131030, "error_subcode": 0}}'
        ),
    )

    result = await list_messages(
        ctx=await ctx_for(db, tenant_ctx, "owner"), conversation_id=conv.id
    )
    [presented] = [item for item in result["items"] if item["id"] == str(msg.id)]
    assert presented["error_code"] == 131030


async def test_list_messages_serializes_no_error_code_for_a_server_written_reason(
    db, tenant_ctx
):
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv, error="blocked by messaging policy: window")

    result = await list_messages(
        ctx=await ctx_for(db, tenant_ctx, "owner"), conversation_id=conv.id
    )
    [presented] = [item for item in result["items"] if item["id"] == str(msg.id)]
    assert presented["error_code"] is None


async def test_list_messages_serializes_no_error_for_a_healthy_message(db, tenant_ctx):
    conv = await _conversation(db, tenant_ctx)
    msg = await _outbound(db, tenant_ctx, conv, status="delivered", error=None)

    result = await list_messages(
        ctx=await ctx_for(db, tenant_ctx, "owner"), conversation_id=conv.id
    )
    [presented] = [item for item in result["items"] if item["id"] == str(msg.id)]
    assert presented["error"] is None


# ---- true concurrency: two sessions racing the same failed row ------------

@pytest.fixture
async def race_shop(db_url, admin_url):
    """A committed tenant (separate connections, real commits) for the race:
    the per-test transactional session cannot race itself."""
    from sqlalchemy.ext.asyncio import create_async_engine

    from tests._pos_helpers import in_tx, make_tenant, purge_test_tenant

    engine, factory, tenant_id, user_id = await make_tenant(db_url, "retry-race")

    async def _setup(s):
        customer = Customer(tenant_id=tenant_id, name="Race test")
        s.add(customer)
        await s.flush()
        conv = Conversation(
            tenant_id=tenant_id,
            customer_id=customer.id,
            channel="whatsapp",
            status="open",
        )
        s.add(conv)
        await s.flush()
        msg = Message(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            channel="whatsapp",
            direction="outbound",
            sender_type="agent",
            body="العرض لسه موجود",
            status="failed",
            error="Meta refused: 131047",
        )
        s.add(msg)
        await s.flush()
        return conv.id, msg.id

    conv_id, msg_id = await in_tx(factory, tenant_id, _setup)
    try:
        yield factory, tenant_id, user_id, conv_id, msg_id
    finally:
        # purge_test_tenant does not know conversations/messages/outbox, so
        # delete those first (conversations cascade to messages).
        admin_engine = create_async_engine(
            admin_url, connect_args={"statement_cache_size": 0}
        )
        try:
            async with admin_engine.begin() as conn:
                # Outbox rows carry no tenant column; the staged row is keyed
                # by the retried message's id.
                await conn.execute(
                    sa.text("DELETE FROM outbox_events WHERE aggregate_id = :m"),
                    {"m": msg_id},
                )
                await conn.execute(
                    sa.text("DELETE FROM conversations WHERE tenant_id = :t"),
                    {"t": tenant_id},
                )
                await conn.execute(
                    sa.text("DELETE FROM customers WHERE tenant_id = :t"),
                    {"t": tenant_id},
                )
        finally:
            await admin_engine.dispose()
        await engine.dispose()
        await purge_test_tenant(admin_url, tenant_id, user_id)


async def test_two_concurrent_retries_send_exactly_once(race_shop):
    """The sequential second-retry test proves the row flips; this one proves
    the claim under a real race: two sessions, one winner, one ConflictError,
    exactly one staged outbox event — never a double-send."""
    import asyncio
    from types import SimpleNamespace

    factory, tenant_id, user_id, conv_id, msg_id = race_shop

    async def _attempt(s):
        ctx = await ctx_for(
            s,
            SimpleNamespace(user=SimpleNamespace(id=user_id), tenant_id=tenant_id),
            "owner",
        )
        return await retry_message(conv_id, msg_id, ctx=ctx)

    from tests._pos_helpers import in_tx

    first, second = await asyncio.gather(
        in_tx(factory, tenant_id, _attempt),
        in_tx(factory, tenant_id, _attempt),
    )
    outcomes = [first, second]
    winners = [o for o in outcomes if isinstance(o, dict)]
    losers = [o for o in outcomes if isinstance(o, ConflictError)]
    assert len(winners) == 1, f"exactly one retry must win, got {outcomes!r}"
    assert len(losers) == 1, f"exactly one retry must lose, got {outcomes!r}"

    async with factory() as s:
        from app.core.db import bind_tenant

        await bind_tenant(s, tenant_id)
        row = (await s.execute(sa.select(Message).where(Message.id == msg_id))).scalar_one()
        assert row.status == "queued"
        staged = await _outbox_for(s, msg_id)
        assert len(staged) == 1, "the loser's outbox event must never be staged"
