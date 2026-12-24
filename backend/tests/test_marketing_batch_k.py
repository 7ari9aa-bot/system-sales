"""Batch K — marketing remainder.

Journeys: condition honours its expression (was always-true), creation
route + step validation. Segments: consent/channel/category/size/colour
fields + audience preview. Broadcast fatigue: frequency cap, quiet
hours, per-campaign cost cap — defaults on, approval-bound. Template
variables validated at preview and actually sent. Variant-level
price/stock facts from one variant. Budget Decimal.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.errors import ValidationError
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.conversations.models import Conversation, Message, MessageTemplate
from app.modules.customers.models import Customer, CustomerIdentity
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.marketing.campaign import CampaignExecutionService
from app.modules.marketing.fact_provider import fetch_snapshot
from app.modules.marketing.journey import Journey, JourneyExecutionService, JourneyRun
from app.modules.marketing.service import MarketingService
from app.modules.orders.models import Order, OrderItem
from app.modules.privacy.models import Consent
from app.modules.segments.service import Segment, SegmentService, validate_dsl

NOON_CAIRO = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)  # 12:00 Africa/Cairo
NIGHT_CAIRO = datetime(2026, 12, 24, 21, 30, tzinfo=UTC)  # 23:30 Africa/Cairo


async def _customer(db, tenant_id, name="عميلة", *, consent=True, channel="whatsapp"):
    customer = Customer(
        tenant_id=tenant_id, name=name, phone=f"+2010{uuid.uuid4().int % 10**8:08d}"
    )
    db.add(customer)
    await db.flush()
    db.add(
        CustomerIdentity(
            tenant_id=tenant_id,
            customer_id=customer.id,
            channel=channel,
            external_id=f"ext-{uuid.uuid4().hex[:10]}",
        )
    )
    if consent:
        db.add(
            Consent(
                tenant_id=tenant_id,
                customer_id=customer.id,
                channel="whatsapp",
                purpose="marketing",
                status="granted",
                source="test",
            )
        )
    await db.flush()
    return customer


async def _segment(db, tenant_id, definition=None, name="الكل"):
    segment = Segment(
        tenant_id=tenant_id,
        name=name,
        definition=definition or {"field": "is_blocked", "op": "eq", "value": False},
        is_active=True,
    )
    db.add(segment)
    await db.flush()
    return segment


async def _campaign(db, tenant_id, **kwargs):
    return await MarketingService.create_campaign(
        db, tenant_id, name="Batch K", provider="manual", **kwargs
    )


def _config(**overrides):
    config = {"body": "عرض جديد", "channel": "whatsapp", "quiet_hours": None}
    config.update(overrides)
    return config


# --- segments ---------------------------------------------------------------


def test_segment_dsl_rejects_bad_exists_leaves():
    with pytest.raises(ValidationError):
        validate_dsl({"field": "purchased_size", "op": "gt", "value": "L"})
    with pytest.raises(ValidationError):
        validate_dsl({"field": "marketing_consent", "op": "eq", "value": "carrier_pigeon"})
    with pytest.raises(ValidationError):
        validate_dsl({"field": "channel", "op": "contains", "value": "whats"})
    validate_dsl({"field": "purchased_colour", "op": "in", "value": ["أسود", "pink"]})


async def test_segment_apparel_and_consent_fields(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    buyer = await _customer(db, tenant_id, "اشترت")
    other = await _customer(db, tenant_id, "لسه", consent=False, channel="instagram")
    category = Category(tenant_id=tenant_id, name="فساتين")
    db.add(category)
    await db.flush()
    product = Product(
        tenant_id=tenant_id,
        title="فستان سهرة",
        slug=f"dress-{uuid.uuid4().hex[:8]}",
        category_id=category.id,
        status="active",
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        title="لارج أسود",
        option_values={"المقاس": "لارج", "اللون": "أسود"},
        price=Decimal("450"),
        is_active=True,
    )
    db.add(variant)
    await db.flush()
    order = Order(
        tenant_id=tenant_id,
        number=f"K-{uuid.uuid4().hex[:8]}",
        customer_id=buyer.id,
        status="completed",
        placed_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tenant_id,
            order_id=order.id,
            variant_id=variant.id,
            title="فستان سهرة",
            quantity=1,
            unit_price=Decimal("450"),
            total=Decimal("450"),
        )
    )
    await db.flush()

    async def matched(definition):
        preview = await SegmentService.preview_audience(db, tenant_id, definition, sample_limit=50)
        return preview, set(preview["sample"])

    # Size/colour in English match Arabic-stored option values.
    preview, ids = await matched({"field": "purchased_size", "op": "eq", "value": "L"})
    assert str(buyer.id) in ids and str(other.id) not in ids
    assert preview["marketing_consented_by_channel"].get("whatsapp") == 1
    _, ids = await matched({"field": "purchased_colour", "op": "eq", "value": "black"})
    assert str(buyer.id) in ids
    _, ids = await matched({"field": "purchased_category", "op": "contains", "value": "فسا"})
    assert str(buyer.id) in ids
    _, ids = await matched({"field": "purchased_size", "op": "neq", "value": "L"})
    assert str(other.id) in ids and str(buyer.id) not in ids
    _, ids = await matched({"field": "marketing_consent", "op": "eq", "value": "whatsapp"})
    assert str(buyer.id) in ids and str(other.id) not in ids
    _, ids = await matched({"field": "channel", "op": "eq", "value": "instagram"})
    assert str(other.id) in ids and str(buyer.id) not in ids


# --- journeys ---------------------------------------------------------------


async def test_journey_creation_validates_steps(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    journey = await JourneyExecutionService.create_journey(
        db,
        tenant_id,
        name="ترحيب",
        steps=[
            {
                "type": "condition",
                "config": {
                    "expression": {"field": "orders_count", "op": "gt", "value": 0},
                    "true_step_index": 1,
                    "false_step_index": 2,
                },
            },
            {"type": "message", "config": {"body": "أهلًا {customer_name}"}},
            {"type": "end", "config": {}},
        ],
        status="active",
    )
    assert journey.steps[0]["type"] == "condition"
    with pytest.raises(ValidationError, match="webhook"):
        await JourneyExecutionService.create_journey(
            db, tenant_id, name="x", steps=[{"type": "webhook", "config": {}}]
        )
    with pytest.raises(ValidationError, match="true_step_index"):
        await JourneyExecutionService.create_journey(
            db,
            tenant_id,
            name="x",
            steps=[
                {
                    "type": "condition",
                    "config": {"expression": "true", "true_step_index": 9},
                }
            ],
        )
    with pytest.raises(ValidationError, match="does not exist"):
        await JourneyExecutionService.create_journey(
            db,
            tenant_id,
            name="x",
            steps=[{"type": "message", "config": {"template": "nope_template"}}],
        )


async def test_journey_condition_branches_on_expression(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    journey = await JourneyExecutionService.create_journey(
        db,
        tenant_id,
        name="شرط",
        steps=[
            {
                "type": "condition",
                "config": {
                    "expression": {"field": "orders_count", "op": "gt", "value": 0},
                    "true_step_index": 1,
                    "false_step_index": 2,
                },
            },
            {"type": "ai_action", "config": {"action": "tag", "tag": "buyer"}},
            {"type": "end", "config": {}},
        ],
        status="active",
    )
    run = await JourneyExecutionService.start_journey(
        db, tenant_id, journey_id=journey.id, customer_id=customer.id
    )
    run = await JourneyExecutionService.process_step(db, tenant_id, run.id)
    # No orders: the FALSE branch (step 2), never the old always-true.
    assert run.current_step == 2
    assert run.context["condition_results"] == [{"step": 0, "matched": False}]
    run = await JourneyExecutionService.process_step(db, tenant_id, run.id)
    assert run.status == "completed"


async def test_journey_condition_literal_false_and_bad_expression(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id)
    journey = Journey(
        tenant_id=tenant_id,
        name="قديمة",
        trigger={},
        steps=[
            {
                "type": "condition",
                "config": {"expression": "false", "true_step_index": 1, "false_step_index": 2},
            },
            {"type": "end", "config": {}},
            {"type": "end", "config": {}},
        ],
        status="active",
    )
    db.add(journey)
    await db.flush()
    run = await JourneyExecutionService.start_journey(
        db, tenant_id, journey_id=journey.id, customer_id=customer.id
    )
    run = await JourneyExecutionService.process_step(db, tenant_id, run.id)
    assert run.current_step == 2

    bad = JourneyRun(
        tenant_id=tenant_id, journey_id=journey.id, customer_id=customer.id, status="running"
    )
    journey.steps = [
        {"type": "condition", "config": {"expression": "orders > 0", "true_step_index": 1}}
    ]
    db.add(bad)
    await db.flush()
    with pytest.raises(ValidationError, match="unsupported journey condition"):
        await JourneyExecutionService.process_step(db, tenant_id, bad.id)


# --- broadcast fatigue + template variables + cost cap -----------------------


async def _marketing_message(db, tenant_id, customer_id, *, days_ago=0, source="campaign"):
    conversation = (
        await db.execute(
            select(Conversation).where(
                Conversation.tenant_id == tenant_id,
                Conversation.customer_id == customer_id,
                Conversation.channel == "whatsapp",
            )
        )
    ).scalar_one_or_none()
    if conversation is None:
        conversation = Conversation(
            tenant_id=tenant_id, customer_id=customer_id, channel="whatsapp"
        )
        db.add(conversation)
        await db.flush()
    message = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        channel="whatsapp",
        direction="outbound",
        sender_type="system",
        body="سابق",
        payload={"source": source, "correlation_id": f"{source}:old"},
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    db.add(message)
    await db.flush()
    return message


async def test_frequency_cap_excludes_capped_customers(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    capped = await _customer(db, tenant_id, "مُنهكة")
    fresh = await _customer(db, tenant_id, "جديدة")
    for _ in range(3):
        await _marketing_message(db, tenant_id, capped.id)
    campaign = await _campaign(db, tenant_id)
    segment = await _segment(db, tenant_id)
    preview = await CampaignExecutionService.preview_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=_config(),
        now=NOON_CAIRO,
    )
    assert preview["frequency_cap"] == {"max_messages": 3, "window_days": 7}
    assert preview["frequency_blocked_count"] >= 1
    assert str(fresh.id) in {str(c) for c in preview["_consented_ids"]}
    assert str(capped.id) not in {str(c) for c in preview["_consented_ids"]}
    # Explicitly disabling is allowed — and bound in the hash (different).
    disabled = await CampaignExecutionService.preview_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=_config(frequency_cap=None),
        now=NOON_CAIRO,
    )
    assert disabled["frequency_blocked_count"] == 0
    assert disabled["approval_hash"] != preview["approval_hash"]


async def test_quiet_hours_preview_reports_start_refuses(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _customer(db, tenant_id)
    campaign = await _campaign(db, tenant_id)
    segment = await _segment(db, tenant_id)
    config = {"body": "عرض", "channel": "whatsapp"}  # defaults: quiet on
    preview = await CampaignExecutionService.preview_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        now=NIGHT_CAIRO,
    )
    assert preview["quiet_hours"]["active_now"] is True
    assert preview["quiet_hours"]["timezone"] == "Africa/Cairo"
    with pytest.raises(ValidationError, match="quiet hours"):
        await CampaignExecutionService.start_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=config,
            approval_hash=preview["approval_hash"],
            approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
            idempotency_key="batch-k-quiet",
            now=NIGHT_CAIRO + timedelta(minutes=1),
        )


async def test_process_batch_pauses_in_quiet_hours(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _customer(db, tenant_id)
    campaign = await _campaign(db, tenant_id)
    segment = await _segment(db, tenant_id)
    config = {"body": "عرض", "channel": "whatsapp"}
    preview = await CampaignExecutionService.preview_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        now=NOON_CAIRO,
    )
    run = await CampaignExecutionService.start_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        approval_hash=preview["approval_hash"],
        approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
        idempotency_key="batch-k-pause",
        now=NOON_CAIRO,
    )
    paused = await CampaignExecutionService.process_batch(
        db, tenant_id, run.id, batch_size=10, now=NIGHT_CAIRO
    )
    assert paused.status == "paused"
    assert paused.sent_count == 0
    assert "quiet_hours" in (paused.last_error or "")


async def test_per_campaign_cost_cap(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _customer(db, tenant_id)
    await _customer(db, tenant_id, "تانية")
    campaign = await _campaign(db, tenant_id)
    segment = await _segment(db, tenant_id)
    with pytest.raises(ValidationError, match="cost cap"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=_config(cost_per_message="10", max_cost="5"),
            now=NOON_CAIRO,
        )
    with pytest.raises(ValidationError, match="cost_per_message"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config=_config(max_cost="5"),
            now=NOON_CAIRO,
        )


async def _template(db, tenant_id, **overrides):
    template = MessageTemplate(
        tenant_id=tenant_id,
        name=overrides.pop("name", f"promo_{uuid.uuid4().hex[:8]}"),
        status="approved",
        language="ar",
        body_text="أهلًا {{1}}، خصم {{2}} النهاردة",
        variables=["name", "offer"],
        provider="whatsapp",
        category="MARKETING",
        **overrides,
    )
    db.add(template)
    await db.flush()
    return template


async def test_template_variables_validated_at_preview_and_sent(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_id, "سارة")
    template = await _template(db, tenant_id)
    campaign = await _campaign(db, tenant_id)
    segment = await _segment(db, tenant_id)
    base = {"template": template.name, "channel": "whatsapp", "quiet_hours": None}
    with pytest.raises(ValidationError, match="variables mismatch"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config={**base, "template_variables": {"name": "{customer_name}"}},
            now=NOON_CAIRO,
        )
    with pytest.raises(ValidationError, match="variables mismatch"):
        await CampaignExecutionService.preview_campaign(
            db,
            tenant_id,
            campaign_id=campaign.id,
            segment_id=segment.id,
            config={
                **base,
                "template_variables": {"name": "x", "offer": "y", "extra": "z"},
            },
            now=NOON_CAIRO,
        )
    config = {
        **base,
        "template_variables": {"name": "{customer_name}", "offer": "٢٠٪"},
    }
    preview = await CampaignExecutionService.preview_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        now=NOON_CAIRO,
    )
    assert preview["template"]["variables"] == ["name", "offer"]
    run = await CampaignExecutionService.start_campaign(
        db,
        tenant_id,
        campaign_id=campaign.id,
        segment_id=segment.id,
        config=config,
        approval_hash=preview["approval_hash"],
        approval_expires_at=datetime.fromisoformat(preview["approval_expires_at"]),
        idempotency_key="batch-k-template",
        now=NOON_CAIRO,
    )
    run = await CampaignExecutionService.process_batch(
        db, tenant_id, run.id, batch_size=10, now=NOON_CAIRO
    )
    assert run.sent_count >= 1
    messages = (
        (
            await db.execute(
                select(Message).where(
                    Message.tenant_id == tenant_id,
                    Message.template_name == template.name,
                )
            )
        )
        .scalars()
        .all()
    )
    assert messages
    assert any((m.template_vars or {}).get("body_params") == ["سارة", "٢٠٪"] for m in messages), [
        m.template_vars for m in messages
    ]
    assert customer.id  # recipient existed


# --- variant facts + budget ---------------------------------------------------


async def test_variant_facts_price_and_stock_same_variant(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    product = Product(
        tenant_id=tenant_id,
        title="عباية",
        slug=f"abaya-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add(product)
    await db.flush()
    cheap_oos = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        title="سمول أسود",
        option_values={"size": "S", "color": "black"},
        price=Decimal("300"),
        is_active=True,
    )
    stocked = ProductVariant(
        tenant_id=tenant_id,
        product_id=product.id,
        title="لارج أبيض",
        option_values={"size": "L", "color": "white"},
        price=Decimal("450"),
        compare_at_price=Decimal("600"),
        is_active=True,
    )
    db.add_all([cheap_oos, stocked])
    await db.flush()
    warehouse = Warehouse(tenant_id=tenant_id, name="مخزن", code=f"WH-{uuid.uuid4().hex[:6]}")
    db.add(warehouse)
    await db.flush()
    db.add(
        InventoryBalance(
            tenant_id=tenant_id,
            warehouse_id=warehouse.id,
            variant_id=stocked.id,
            on_hand=4,
            reserved=1,
            quarantined=0,
        )
    )
    await db.flush()
    snapshot = await fetch_snapshot(
        db,
        tenant_id=tenant_id,
        product_id=str(product.id),
        fact_keys=(
            "price",
            "compare_at_price",
            "stock_count",
            "availability",
            "variant_title",
            "variant_size",
            "variant_colour",
        ),
    )
    values = {k: v.value for k, v in snapshot.values.items()}
    # The 300 variant is sold out: price/stock must describe the stocked
    # 450 variant, not 300 + somebody else's stock.
    assert values["price"] == Decimal("450")
    assert values["stock_count"] == 3
    assert values["availability"] == "low_stock"
    assert values["variant_title"] == "لارج أبيض"
    assert values["variant_size"] == "L"
    assert values["variant_colour"] == "white"


async def test_budget_is_decimal_and_negative_refused(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    campaign = await _campaign(db, tenant_id, budget=Decimal("100.50"))
    assert campaign.budget == Decimal("100.50")
    with pytest.raises(ValidationError, match="negative"):
        await _campaign(db, tenant_id, budget=Decimal("-1"))
