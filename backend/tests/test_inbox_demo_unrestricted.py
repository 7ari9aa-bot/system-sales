"""HAMED 2026-12-25: ALL restrictions lifted on his test shop only.

The seeded demo conversations (marker ``demo_seed=fihrist-demo-2026-12-25``
in message payloads) send/react/retry locally: stored as sent, no outbox
event, no provider delivery, no messaging-window policy, closed threads
included. A conversation without the marker keeps every restriction.
"""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.core.errors import ConflictError
from app.modules.conversations.models import Conversation, Message
from app.modules.conversations.routers._deps import ReactionRequest, SendMessageRequest
from app.modules.conversations.routers.inbox import react_to_message, retry_message, send_message
from app.modules.conversations.service import DEMO_SEED_MARKER
from app.modules.customers.models import Customer
from app.modules.platform.models import OutboxEvent
from tests._pos_helpers import ctx_for


async def _conversation(db, tenant_ctx, *, demo: bool, status="closed", channel="whatsapp"):
    customer = Customer(
        tenant_id=tenant_ctx.tenant_id,
        name="[تجريبي] ملك أحمد" if demo else "عميل حقيقي",
    )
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
    inbound = Message(
        tenant_id=tenant_ctx.tenant_id,
        conversation_id=conv.id,
        channel=channel,
        direction="inbound",
        sender_type="customer",
        body="السلام عليكم",
        status="received",
        channel_message_id=f"demo-2026-12-25:{channel}:1:1" if demo else f"wamid.{uuid.uuid4()}",
        payload={"demo_seed": DEMO_SEED_MARKER} if demo else {},
    )
    db.add(inbound)
    await db.flush()
    return conv, inbound


async def _outbox_count(db, message_id):
    rows = (
        (await db.execute(sa.select(OutboxEvent).where(OutboxEvent.aggregate_id == message_id)))
        .scalars()
        .all()
    )
    return len(rows)


async def test_demo_conversation_sends_locally_even_when_closed(db, tenant_ctx):
    conv, _ = await _conversation(db, tenant_ctx, demo=True)
    ctx = await ctx_for(db, tenant_ctx, "owner")
    result = await send_message(conv.id, SendMessageRequest(body="أهلًا بيكي"), ctx=ctx)
    assert result["status"] == "sent"
    row = (
        await db.execute(sa.select(Message).where(Message.id == uuid.UUID(result["id"])))
    ).scalar_one()
    assert row.status == "sent"
    assert row.payload["demo_seed"] == DEMO_SEED_MARKER
    assert await _outbox_count(db, row.id) == 0


async def test_demo_conversation_reacts_and_retries_locally(db, tenant_ctx):
    conv, inbound = await _conversation(db, tenant_ctx, demo=True, channel="telegram")
    ctx = await ctx_for(db, tenant_ctx, "owner")
    result = await react_to_message(conv.id, inbound.id, ReactionRequest(emoji="❤️"), ctx=ctx)
    reaction = (
        await db.execute(sa.select(Message).where(Message.id == uuid.UUID(result["id"])))
    ).scalar_one()
    assert reaction.status == "sent"
    assert await _outbox_count(db, reaction.id) == 0

    retried = await retry_message(conv.id, reaction.id, ctx=ctx)
    assert retried["status"] == "sent"
    assert await _outbox_count(db, reaction.id) == 0


async def test_real_conversation_keeps_every_restriction(db, tenant_ctx):
    conv, _ = await _conversation(db, tenant_ctx, demo=False)
    ctx = await ctx_for(db, tenant_ctx, "owner")
    with pytest.raises(ConflictError):
        await send_message(conv.id, SendMessageRequest(body="أهلًا"), ctx=ctx)
