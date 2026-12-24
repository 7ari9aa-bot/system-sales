"""Inbox completion: saved replies, greeting/away, consent, product card, report.

Pure tests pin the decision rules (business hours incl. midnight wrap,
greeting 14-day rule, away cooldown, agent double-send suppression, card
text in both languages); DB tests prove the services end to end on a real
tenant, including that another tenant's rows are invisible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.catalog.models import Product, ProductImage, ProductVariant
from app.modules.conversations.inbox_tools import (
    ConversationConsentService,
    InboxAutomationService,
    InboxReportService,
    ProductCardService,
    SavedReplyService,
    build_product_card_text,
    decide_auto_reply,
    is_open_at,
    render_variables,
    validate_business_hours,
)
from app.modules.conversations.models import Conversation, Message
from app.modules.conversations.service import ConversationService
from app.modules.customers.models import Customer
from app.modules.inventory.models import InventoryBalance, Warehouse

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)  # a Thursday


def _decide(**overrides):
    base = dict(
        greeting_enabled=True,
        away_enabled=True,
        channel="whatsapp",
        channels=[],
        open_now=True,
        is_first_inbound=True,
        days_since_previous_inbound=None,
        last_greeting_at=None,
        last_away_at=None,
        agent_enabled=False,
        send_when_agent_enabled=False,
        now=NOW,
    )
    base.update(overrides)
    return decide_auto_reply(**base)


# ------------------------------------------------------------------- pure --


def test_business_hours_open_closed_and_midnight_wrap():
    hours = validate_business_hours({"thu": [["10:00", "22:00"]], "fri": []})
    # 12:00 UTC = 14:00 Cairo (UTC+2 in winter): inside Thursday hours.
    assert is_open_at(hours, "Africa/Cairo", NOW) is True
    # 21:30 UTC = 23:30 Cairo: closed.
    assert is_open_at(hours, "Africa/Cairo", NOW.replace(hour=21, minute=30)) is False
    # Friday is a closed day.
    assert is_open_at(hours, "Africa/Cairo", NOW + timedelta(days=1)) is False
    # No schedule configured reads as always open (away never fires).
    assert is_open_at({}, "Africa/Cairo", NOW) is True
    # A shop open 12:00-02:00 is still open at 01:00 local next day.
    late = validate_business_hours({"thu": [["12:00", "02:00"]]})
    assert is_open_at(late, "Africa/Cairo", datetime(2026, 12, 24, 23, 0, tzinfo=UTC)) is True


def test_business_hours_validation_refuses_nonsense():
    with pytest.raises(ValidationError):
        validate_business_hours({"funday": [["10:00", "22:00"]]})
    with pytest.raises(ValidationError):
        validate_business_hours({"mon": [["10:00", "10:00"]]})
    with pytest.raises(ValidationError):
        validate_business_hours({"mon": [["25:00", "26:00"]]})


def test_greeting_first_message_and_fourteen_day_rule():
    assert _decide() == "greeting"
    assert _decide(is_first_inbound=False, days_since_previous_inbound=3) is None
    assert _decide(is_first_inbound=False, days_since_previous_inbound=15) == "greeting"
    assert (
        _decide(
            is_first_inbound=False,
            days_since_previous_inbound=15,
            last_greeting_at=NOW - timedelta(days=2),
        )
        is None
    )


def test_away_wins_outside_hours_and_cools_down():
    assert _decide(open_now=False) == "away"
    assert _decide(open_now=False, last_away_at=NOW - timedelta(hours=2)) is None
    assert _decide(open_now=False, last_away_at=NOW - timedelta(hours=13)) == "away"
    assert _decide(open_now=False, away_enabled=False) is None


def test_auto_reply_never_doubles_the_customer_agent_unless_asked():
    assert _decide(agent_enabled=True) is None
    assert _decide(agent_enabled=True, send_when_agent_enabled=True) == "greeting"
    assert _decide(channels=["instagram"]) is None
    assert _decide(channels=["whatsapp", "instagram"]) == "greeting"


def test_render_variables_and_card_text_both_languages():
    assert render_variables("أهلاً {name} في {shop}", customer_name="سارة", shop_name="النور") == (
        "أهلاً سارة في النور"
    )
    card = {
        "title": "قميص كتان",
        "variant_label": "أبيض / L",
        "price": "450",
        "compare_at_price": "600",
        "stock": 3,
        "available_options": ["أبيض / L", "أبيض / XL"],
        "note": None,
    }
    ar = build_product_card_text(card, lang="ar", currency="EGP")
    assert "قميص كتان" in ar and "450 EGP" in ar and "متاح" in ar and "XL" in ar
    en = build_product_card_text({**card, "stock": 0}, lang="en", currency="EGP")
    assert "out of stock" in en and "was 600 EGP" in en


# --------------------------------------------------------------------- DB --


async def _conversation(db, tenant_id, *, channel="whatsapp", name="سارة"):
    customer = Customer(id=uuid.uuid4(), tenant_id=tenant_id, name=name)
    db.add(customer)
    await db.flush()
    conversation = Conversation(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_id=customer.id,
        channel=channel,
        # Inside the 24h customer-service window, like a live chat.
        last_customer_message_at=datetime.now(UTC),
    )
    db.add(conversation)
    await db.flush()
    return customer, conversation


async def test_saved_replies_crud_shortcut_conflict_and_use(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    created = await SavedReplyService.create(
        db,
        tid,
        actor_user_id=actor,
        title="الشحن",
        shortcut="/shipping",
        body="أهلاً {name}، الشحن داخل القاهرة ٥٠ جنيه",
        channels=["whatsapp"],
    )
    assert created["shortcut"] == "shipping"
    with pytest.raises(ConflictError):
        await SavedReplyService.create(
            db,
            tid,
            actor_user_id=actor,
            title="نسخة",
            shortcut="shipping",
            body="x",
            channels=[],
        )
    assert [r["id"] for r in await SavedReplyService.list(db, tid, channel="instagram")] == []
    assert len(await SavedReplyService.list(db, tid, channel="whatsapp")) == 1
    used = await SavedReplyService.use(db, tid, uuid.UUID(created["id"]), customer_name="سارة")
    assert used["body"].startswith("أهلاً سارة")
    assert used["usage_count"] == 1
    # Another tenant cannot see or use it.
    with pytest.raises(NotFoundError):
        await SavedReplyService.use(db, uuid.uuid4(), uuid.UUID(created["id"]))
    await SavedReplyService.delete(db, tid, uuid.UUID(created["id"]), actor_user_id=actor)
    assert await SavedReplyService.list(db, tid) == []


async def test_automation_defaults_off_and_greeting_sends_once(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    assert (await InboxAutomationService.get(db, tid))["greeting_enabled"] is False
    with pytest.raises(ValidationError):
        await InboxAutomationService.put(
            db,
            tid,
            actor_user_id=actor,
            payload={"greeting_enabled": True, "greeting_text": "  "},
        )
    await InboxAutomationService.put(
        db,
        tid,
        actor_user_id=actor,
        payload={
            "greeting_enabled": True,
            "greeting_text": "أهلاً {name}، نورتي {shop}",
            "away_enabled": False,
            "away_text": "",
            "business_hours": {},
            "channels": [],
            # The customer agent defaults ON; the owner explicitly wants both here.
            "send_when_agent_enabled": True,
        },
    )
    _customer, conversation = await _conversation(db, tid)
    inbound = await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="عندكم قميص أبيض؟",
    )
    sent = await InboxAutomationService.maybe_send(
        db, tid, conversation=conversation, customer_name="سارة", inbound_message_id=inbound.id
    )
    assert sent is not None and sent.sender_type == "system"
    assert sent.provider_metadata["auto_reply"] == "greeting"
    # A second inbound minutes later does not greet again.
    inbound2 = await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="مقاس L",
    )
    assert (
        await InboxAutomationService.maybe_send(
            db,
            tid,
            conversation=conversation,
            customer_name="سارة",
            inbound_message_id=inbound2.id,
        )
        is None
    )


async def test_automation_silent_while_agent_answers_by_default(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    await InboxAutomationService.put(
        db,
        tid,
        actor_user_id=actor,
        payload={
            "greeting_enabled": True,
            "greeting_text": "أهلاً",
            "send_when_agent_enabled": False,
        },
    )
    _customer, conversation = await _conversation(db, tid)
    inbound = await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="سلام",
    )
    # customer_agent.enabled defaults ON in the registry: no double message.
    assert (
        await InboxAutomationService.maybe_send(
            db,
            tid,
            conversation=conversation,
            customer_name="سارة",
            inbound_message_id=inbound.id,
        )
        is None
    )


async def test_consent_record_and_revoke_on_the_ledger(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    _customer, conversation = await _conversation(db, tid)
    state = await ConversationConsentService.state(db, tid, conversation)
    assert state["granted"] is False and state["status"] is None
    with pytest.raises(ValidationError):
        await ConversationConsentService.record(
            db, tid, conversation, actor_user_id=actor, granted=True, method="guessed"
        )
    state = await ConversationConsentService.record(
        db, tid, conversation, actor_user_id=actor, granted=True, method="in_chat"
    )
    assert state["granted"] is True and state["method"] == "in_chat"
    state = await ConversationConsentService.record(
        db, tid, conversation, actor_user_id=actor, granted=False, method="in_chat"
    )
    assert state["granted"] is False and state["status"] == "revoked"


async def test_product_card_rebuilt_from_catalog_and_sent(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    _customer, conversation = await _conversation(db, tid)
    product = Product(
        id=uuid.uuid4(), tenant_id=tid, title="قميص كتان", slug="linen-shirt", status="active"
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        id=uuid.uuid4(),
        tenant_id=tid,
        product_id=product.id,
        option_values={"color": "أبيض", "size": "L"},
        price=Decimal("450"),
        compare_at_price=Decimal("600"),
        is_active=True,
    )
    warehouse = Warehouse(id=uuid.uuid4(), tenant_id=tid, name="المخزن", code="MAIN")
    db.add_all([variant, warehouse])
    await db.flush()
    db.add_all(
        [
            ProductImage(
                id=uuid.uuid4(),
                tenant_id=tid,
                product_id=product.id,
                variant_id=variant.id,
                url="https://cdn.example.com/shirt.jpg",
                position=0,
            ),
            # 5 on hand, 2 quarantined, 1 reserved: 2 truly available.
            InventoryBalance(
                id=uuid.uuid4(),
                tenant_id=tid,
                warehouse_id=warehouse.id,
                variant_id=variant.id,
                on_hand=5,
                quarantined=2,
                reserved=1,
            ),
        ]
    )
    await db.flush()
    result = await ProductCardService.send(
        db, tid, conversation, actor_user_id=actor, variant_id=variant.id, lang="ar"
    )
    assert result["card"]["stock"] == 2
    message = (
        await db.execute(sa.select(Message).where(Message.id == uuid.UUID(result["id"])))
    ).scalar_one()
    assert "قميص كتان" in message.body and "450" in message.body
    assert message.media_url == "https://cdn.example.com/shirt.jpg"
    assert message.provider_metadata["product_card"]["variant_id"] == str(variant.id)
    with pytest.raises(NotFoundError):
        await ProductCardService.card(db, uuid.uuid4(), variant.id)


async def test_report_counts_first_response_and_agents(db, tenant_ctx):
    tid, actor = tenant_ctx.tenant_id, tenant_ctx.user.id
    _customer, conversation = await _conversation(db, tid)
    await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="inbound",
        sender_type="customer",
        body="عندكم؟",
    )
    await ConversationService.add_message(
        db,
        tid,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        body="أيوه موجود",
        sender_user_id=actor,
    )
    report = await InboxReportService.report(db, tid, days=30)
    assert report["summary"]["inbound_messages"] >= 1
    assert report["summary"]["replies"] >= 1
    assert report["first_response"]["answered"] >= 1
    assert report["first_response"]["median_seconds"] is not None
    assert any(row["channel"] == "whatsapp" for row in report["by_channel"])
    assert any(row["user_id"] == str(actor) for row in report["by_agent"])
    with pytest.raises(ValidationError):
        await InboxReportService.report(db, tid, days=14)
