"""A3: creating an order directly from an inbox conversation.

``POST /orders`` already accepted ``conversation_id``, but the service
only checked the conversation belonged to the shop — an order could be
attributed to another customer's chat, or booked on the wrong customer.
The router also never exposed ``fulfillment_type``/``pickup_warehouse_id``/
``note``, so a chat order recorded fulfillment as NULL. These tests pin
the closed gaps: conversation customer must match the order customer
(merge redirects resolved), delivery needs an address, and the created
order sits in the work queue linked to its conversation.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError
from app.modules.catalog.service import CatalogService
from app.modules.conversations.models import Conversation
from app.modules.customers.service import CustomerService
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.service import OrderService

PRICE = Decimal("450.00")


async def _stocked_variant(db: AsyncSession, tenant_id: uuid.UUID):
    product = await CatalogService.create_product(
        db, tenant_id, title="Dress", slug=f"d-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price=str(PRICE))
    warehouse = (
        await db.execute(
            select(Warehouse).where(Warehouse.tenant_id == tenant_id, Warehouse.code == "A3-WH")
        )
    ).scalar_one_or_none()
    if warehouse is None:
        warehouse = Warehouse(tenant_id=tenant_id, name="A3 WH", code="A3-WH")
        db.add(warehouse)
        await db.flush()
    await InventoryService.move(
        db,
        tenant_id,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=10,
        reason="purchase",
    )
    return variant, warehouse


async def _customer(db: AsyncSession, tenant_id: uuid.UUID):
    return await CustomerService.get_or_create_by_identity(
        db, tenant_id, "whatsapp", f"wa-{uuid.uuid4().hex[:10]}", name="Chatter"
    )


async def _conversation(db: AsyncSession, tenant_id: uuid.UUID, customer_id: uuid.UUID):
    conversation = Conversation(
        tenant_id=tenant_id, customer_id=customer_id, channel="whatsapp", status="open"
    )
    db.add(conversation)
    await db.flush()
    return conversation


async def test_order_from_conversation_lands_in_queue_linked(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant, warehouse = await _stocked_variant(db, tenant_id)
    customer = await _customer(db, tenant_id)
    conversation = await _conversation(db, tenant_id, customer.id)

    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="whatsapp",
        conversation_id=conversation.id,
        fulfillment_type="pickup",
        pickup_warehouse_id=warehouse.id,
        note="agreed in chat",
    )
    assert order.status == "pending"
    assert order.channel == "whatsapp"
    assert order.conversation_id == conversation.id
    assert order.fulfillment_type == "pickup"

    queue = await OrderService.list_orders(
        db,
        tenant_id,
        statuses=["pending", "confirmed", "processing"],
        exclude_channels=["pos"],
        limit=50,
    )
    assert order.id in {row.id for row in queue}

    # The duplicate-warning read: orders already booked from this chat.
    linked = await OrderService.list_orders(db, tenant_id, conversation_id=conversation.id)
    assert [row.id for row in linked] == [order.id]


async def test_conversation_of_another_customer_is_refused(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant, _warehouse = await _stocked_variant(db, tenant_id)
    chatter = await _customer(db, tenant_id)
    other = await _customer(db, tenant_id)
    conversation = await _conversation(db, tenant_id, chatter.id)

    with pytest.raises(ValidationError, match="different customer"):
        await OrderService.create_order(
            db,
            tenant_id,
            other.id,
            [{"variant_id": variant.id, "quantity": 1}],
            channel="whatsapp",
            conversation_id=conversation.id,
        )


async def test_conversation_of_another_tenant_is_refused(db: AsyncSession, tenant_ctx, make_tenant):
    tenant_id = tenant_ctx.tenant_id
    variant, _warehouse = await _stocked_variant(db, tenant_id)
    customer = await _customer(db, tenant_id)
    foreign = await make_tenant()
    from app.core.db import bind_tenant

    await bind_tenant(db, foreign.id)
    foreign_customer = await _customer(db, foreign.id)
    foreign_conversation = await _conversation(db, foreign.id, foreign_customer.id)
    await bind_tenant(db, tenant_id)

    with pytest.raises(ValidationError, match="not a conversation of this shop"):
        await OrderService.create_order(
            db,
            tenant_id,
            customer.id,
            [{"variant_id": variant.id, "quantity": 1}],
            channel="whatsapp",
            conversation_id=foreign_conversation.id,
        )


async def test_delivery_without_address_is_refused(db: AsyncSession, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    variant, _warehouse = await _stocked_variant(db, tenant_id)
    customer = await _customer(db, tenant_id)
    conversation = await _conversation(db, tenant_id, customer.id)

    with pytest.raises(ValidationError, match="needs an address"):
        await OrderService.create_order(
            db,
            tenant_id,
            customer.id,
            [{"variant_id": variant.id, "quantity": 1}],
            channel="whatsapp",
            conversation_id=conversation.id,
            fulfillment_type="delivery",
            shipping_address={"city": "Cairo"},
        )

    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="whatsapp",
        conversation_id=conversation.id,
        fulfillment_type="delivery",
        shipping_address={"address": "12 Tahrir St", "city": "Cairo"},
        shipping_total=Decimal("60.00"),
    )
    assert order.fulfillment_type == "delivery"
    assert order.shipping_total == Decimal("60.00")
