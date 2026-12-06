"""Stored media-URL allowlist (audit F22).

A stored ``media_url`` is sender-controlled and the inbox renders it as
``<img>``/``<video>``/``<a>``. The ingestion choke point
``ConversationService.add_message`` must therefore drop anything that is not
an https: URL (provider media, the app's own signed URLs) or an internal
s3: URL (outbound staff media, resolved by the send worker). Dropping, not
refusing: a webhook carrying a hostile URL must not fail the whole ingest.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.conversations.media import is_safe_media_url
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://cdn.example.com/m/1.jpg", True),
        ("https://supabase.example.co/storage/v1/object/sign/x?token=1", True),
        ("s3://bucket/key.jpg", True),
        ("S3://bucket/key.jpg", True),
        ("javascript:alert(1)", False),
        ("JaVaScRiPt:alert(1)", False),
        ("data:text/html,<script>alert(1)</script>", False),
        ("data:image/svg+xml,<svg onload=alert(1)>", False),
        ("http://cdn.example.com/m/1.jpg", False),
        ("https:evil", False),
        ("vbscript:msgbox(1)", False),
        ("ftp://example.com/x.jpg", False),
        ("/m/1.jpg", False),
        ("m/1.jpg", False),
        ("", False),
        (None, False),
    ],
)
def test_is_safe_media_url(url, expected):
    assert is_safe_media_url(url) is expected


async def _conversation(db: AsyncSession, tenant_id):
    customer = Customer(tenant_id=tenant_id, name="Media Customer")
    db.add(customer)
    await db.flush()
    return await ConversationService.get_or_create(
        db, tenant_id, customer_id=customer.id, channel="webchat"
    )


async def test_add_message_keeps_https_media_url(tenant_ctx):
    db = tenant_ctx.session
    conversation = await _conversation(db, tenant_ctx.tenant_id)
    message = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="photo",
        media_url="https://cdn.example.com/m/1.jpg",
        media_type="image",
    )
    assert message.media_url == "https://cdn.example.com/m/1.jpg"


async def test_add_message_keeps_internal_s3_media_url(tenant_ctx):
    db = tenant_ctx.session
    conversation = await _conversation(db, tenant_ctx.tenant_id)
    message = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="staff",
        body="photo",
        media_url="s3://bucket/key.jpg",
        media_type="image",
    )
    assert message.media_url == "s3://bucket/key.jpg"


async def test_add_message_drops_javascript_media_url_but_keeps_the_message(tenant_ctx):
    db = tenant_ctx.session
    conversation = await _conversation(db, tenant_ctx.tenant_id)
    message = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="photo",
        media_url="javascript:alert(1)",
        media_type="image",
    )
    assert message.media_url is None


async def test_add_message_with_only_a_hostile_media_url_is_refused(tenant_ctx):
    db = tenant_ctx.session
    conversation = await _conversation(db, tenant_ctx.tenant_id)
    with pytest.raises(ValidationError, match="message needs body, media or a template"):
        await ConversationService.add_message(
            db,
            tenant_ctx.tenant_id,
            conversation_id=conversation.id,
            direction="inbound",
            sender_type="customer",
            media_url="data:text/html,1",
            media_type="image",
        )


async def test_add_message_drops_data_media_url(tenant_ctx):
    db = tenant_ctx.session
    conversation = await _conversation(db, tenant_ctx.tenant_id)
    message = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="photo",
        media_url="data:image/svg+xml,<svg onload=alert(1)>",
        media_type="image",
    )
    assert message.media_url is None


async def test_imported_message_drops_javascript_media_url_but_keeps_the_message(
    tenant_ctx,
):
    # H2: _store_imported_message bypasses add_message (no 24h policy, real
    # historical timestamps), so it must apply the same allowlist itself.
    from app.modules.conversations.gateway.ingest import IngestService
    from app.modules.conversations.models import Message

    db = tenant_ctx.session
    stored = await IngestService._store_imported_message(
        db,
        tenant_ctx.tenant_id,
        "webchat",
        {
            "channel_message_id": "imported-hostile-1",
            "customer_ref": "imported-customer-1",
            "body": "photo",
            "media_url": "javascript:alert(1)",
            "media_type": "image",
            "content_type": "image",
        },
        direction="inbound",
        sender_type="customer",
        source="history",
        status="read",
    )
    assert stored == 1
    message = (
        await db.execute(
            select(Message).where(
                Message.tenant_id == tenant_ctx.tenant_id,
                Message.channel_message_id == "imported-hostile-1",
            )
        )
    ).scalar_one()
    assert message.body == "photo"
    assert message.media_url is None


async def test_imported_message_keeps_https_media_url(tenant_ctx):
    from app.modules.conversations.gateway.ingest import IngestService
    from app.modules.conversations.models import Message

    db = tenant_ctx.session
    stored = await IngestService._store_imported_message(
        db,
        tenant_ctx.tenant_id,
        "webchat",
        {
            "channel_message_id": "imported-safe-1",
            "customer_ref": "imported-customer-2",
            "body": "photo",
            "media_url": "https://cdn.example.com/m/1.jpg",
            "media_type": "image",
            "content_type": "image",
        },
        direction="inbound",
        sender_type="customer",
        source="history",
        status="read",
    )
    assert stored == 1
    message = (
        await db.execute(
            select(Message).where(
                Message.tenant_id == tenant_ctx.tenant_id,
                Message.channel_message_id == "imported-safe-1",
            )
        )
    ).scalar_one()
    assert message.media_url == "https://cdn.example.com/m/1.jpg"
