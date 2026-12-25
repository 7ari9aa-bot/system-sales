"""Cashier sales stay out of the orders «يحتاج إجراء» work queue.

A counter sale is an order (``channel="pos"``) that ends ``confirmed``
in the same transaction that hands the goods over and takes the stock
off the shelf. By status alone it reads as "prepare this" forever —
two such sales sat in the live queue from 08/12 still asking for
preparation. The queue therefore excludes the ``pos`` channel in the
list query itself (a browser-side filter over a fetched page would let
a page of counter sales hide the online order behind them), while the
unfiltered list — the «الكل» tab, customer history — keeps them, and
the cashier's own sales log is untouched.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.service import OrderService

PRICE = Decimal("110.00")
QUEUE_STATUSES = ["pending", "confirmed", "processing", "shipped", "delivered", "completed"]


async def _stocked_variant(db: AsyncSession, tenant_id: uuid.UUID):
    product = await CatalogService.create_product(
        db, tenant_id, title="F", slug=f"f-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price=str(PRICE))
    warehouse = (
        await db.execute(
            select(Warehouse).where(Warehouse.tenant_id == tenant_id, Warehouse.code == "Q-WH")
        )
    ).scalar_one_or_none()
    if warehouse is None:
        warehouse = Warehouse(tenant_id=tenant_id, name="Queue WH", code="Q-WH")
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
    return variant


async def _customer(db: AsyncSession, tenant_id: uuid.UUID):
    return await CustomerService.get_or_create_by_identity(
        db, tenant_id, "whatsapp", f"wa-{uuid.uuid4().hex[:10]}", name="Buyer"
    )


async def _counter_sale(db: AsyncSession, tenant_id: uuid.UUID, variant_id, customer_id):
    """A completed walk-in sale, the way the till records it."""
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer_id,
        [{"variant_id": variant_id, "quantity": 1}],
        channel="pos",
    )
    await OrderService.confirm_sale(db, tenant_id, order.id, force_stock_deduction=True)
    assert order.status == "confirmed"
    return order


async def test_counter_sale_excluded_from_action_queue_online_order_stays(
    db: AsyncSession, tenant_ctx
):
    tenant_id = tenant_ctx.tenant_id
    variant = await _stocked_variant(db, tenant_id)
    customer = await _customer(db, tenant_id)

    counter = await _counter_sale(db, tenant_id, variant.id, customer.id)

    online = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="website",
        shipping_address={"address": "12 شارع فيصل", "city": "الجيزة"},
    )
    await OrderService.change_status(db, tenant_id, online.id, "confirmed")

    # A legacy row with no channel recorded: unknown origin is not a
    # counter sale, so the queue must keep asking for its preparation.
    legacy = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        shipping_address={"address": "12 شارع فيصل", "city": "الجيزة"},
    )
    await OrderService.change_status(db, tenant_id, legacy.id, "confirmed")

    queue = await OrderService.list_orders(
        db,
        tenant_id,
        statuses=QUEUE_STATUSES,
        exclude_channels=["pos"],
        sort="oldest",
        limit=50,
    )
    queue_ids = {row.id for row in queue}
    assert counter.id not in queue_ids
    assert online.id in queue_ids
    assert legacy.id in queue_ids

    # Without the exclusion nothing is hidden: the «الكل» tab and every
    # other reader still see the counter sale.
    everything = await OrderService.list_orders(
        db, tenant_id, statuses=QUEUE_STATUSES, sort="oldest", limit=50
    )
    assert {counter.id, online.id, legacy.id} <= {row.id for row in everything}


async def test_orders_endpoint_exclude_channel_param_and_channel_field(
    db: AsyncSession, tenant_ctx
):
    """The HTTP door the queue page uses: `exclude_channel=pos` narrows
    the page server-side, and each row names its channel so the page can
    label a counter sale instead of asking staff to prepare it."""
    from app.modules.orders.routers.orders import list_orders

    tenant_id = tenant_ctx.tenant_id
    variant = await _stocked_variant(db, tenant_id)
    customer = await _customer(db, tenant_id)
    counter = await _counter_sale(db, tenant_id, variant.id, customer.id)
    online = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        channel="draft_cart",
    )

    ctx = SimpleNamespace(session=db, tenant_id=tenant_id)
    page = await list_orders(
        ctx,
        status=",".join(QUEUE_STATUSES),
        exclude_channel="pos",
        sort="oldest",
        limit=50,
    )
    by_id = {item["id"]: item for item in page["items"]}
    assert str(counter.id) not in by_id
    assert by_id[str(online.id)]["channel"] == "draft_cart"

    unfiltered = await list_orders(ctx, status=",".join(QUEUE_STATUSES), sort="oldest", limit=50)
    channels = {item["id"]: item["channel"] for item in unfiltered["items"]}
    assert channels[str(counter.id)] == "pos"
