"""Returns basis (deep audit E-01/E-02/E-03/E-08): a returned piece must
not cut profit by refund + cost, web refunds/pieces must reach the channel
and returns metrics (not till-only), and dead-stock totals must cover every
balance, not the displayed slice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import metric_service


async def _seed_web_sale_with_return(db: AsyncSession, tid: uuid.UUID) -> None:
    """2 units at 100 (cost 60 each) on WhatsApp; 1 comes back web-side:
    a 100 refund and a restock movement, no till receipt anywhere."""
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.models import InventoryBalance, InventoryMovement, Warehouse
    from app.modules.orders.models import Order, OrderItem, OrderPayment, Refund
    from app.modules.purchasing.models import VariantCost

    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name="Returns Buyer"
    )
    product = Product(tenant_id=tid, title="جاكيت", slug=f"j-{uuid.uuid4().hex[:8]}")
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        title="M أسود",
        option_values={"size": "M", "colour": "أسود"},
        price=Decimal("100"),
    )
    warehouse = Warehouse(tenant_id=tid, name="الفرع الرئيسي", code=f"W{uuid.uuid4().hex[:6]}")
    db.add_all([variant, warehouse])
    await db.flush()
    placed = datetime.now(UTC) - timedelta(days=1)
    order = Order(
        tenant_id=tid,
        customer_id=customer.id,
        number=f"SO-{uuid.uuid4().hex[:10].upper()}",
        status="completed",
        channel="whatsapp",
        grand_total=Decimal("200.00"),
        placed_at=placed,
    )
    db.add(order)
    await db.flush()
    payment = OrderPayment(
        tenant_id=tid,
        order_id=order.id,
        method="card",
        status="captured",
        amount=Decimal("200.00"),
        paid_at=placed,
    )
    db.add_all(
        [
            OrderItem(
                tenant_id=tid,
                order_id=order.id,
                variant_id=variant.id,
                title="جاكيت",
                quantity=2,
                unit_price=Decimal("100"),
                total=Decimal("200.00"),
            ),
            payment,
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="out",
                quantity=2,
                reason="sale",
                reference_type="order",
                reference_id=order.id,
                balance_after=8,
                cost_value=Decimal("120.00"),
            ),
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="in",
                quantity=1,
                reason="return",
                reference_type="order",
                reference_id=order.id,
                balance_after=9,
            ),
            InventoryBalance(
                tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=9
            ),
            VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("60")),
        ]
    )
    await db.flush()
    db.add(
        Refund(
            tenant_id=tid,
            payment_id=payment.id,
            amount=Decimal("100.00"),
            status="processed",
            processed_at=datetime.now(UTC) - timedelta(hours=1),
        )
    )
    await db.flush()


async def test_web_return_credits_cost_and_reaches_channel_and_returns(
    db: AsyncSession, tenant_ctx
) -> None:
    tid = tenant_ctx.tenant_id
    await _seed_web_sale_with_return(db, tid)
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC) + timedelta(hours=1)

    margin = await metric_service.gross_margin(db, tid, since=since, until=until)
    # Revenue 200 - 100 refund = 100; cost 120 - 60 restocked = 60.
    assert margin["gross_profit"] == "40.00", margin
    assert margin["value"] == "40.0", margin

    channels = await metric_service.channel_sales(db, tid, since=since, until=until)
    whatsapp = [r for r in channels["rows"] if r["channel"] == "whatsapp"]
    assert whatsapp and whatsapp[0]["net_item_revenue"] == "100.00", channels
    assert whatsapp[0]["refunded"] == "100.00"

    returns = await metric_service.return_analysis(db, tid, since=since, until=until)
    assert returns["returned_units"] == 1, returns
    assert returns["returned_units_web"] == 1
    assert returns["returned_units_pos"] == 0
    assert returns["by_reason"][0]["units"] == 1
    assert returns["by_reason"][0]["refund"] == "100.00"
    assert returns["rows"][0]["returned_units"] == 1


async def test_dead_stock_totals_cover_every_balance(db: AsyncSession, tenant_ctx) -> None:
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.inventory.models import InventoryBalance, Warehouse
    from app.modules.purchasing.models import VariantCost

    tid = tenant_ctx.tenant_id
    product = Product(tenant_id=tid, title="راكد", slug=f"d-{uuid.uuid4().hex[:8]}")
    warehouse = Warehouse(tenant_id=tid, name="مخزن", code=f"W{uuid.uuid4().hex[:6]}")
    db.add_all([product, warehouse])
    await db.flush()
    for i in range(60):
        variant = ProductVariant(
            tenant_id=tid,
            product_id=product.id,
            title=f"V{i}",
            option_values={"size": "M"},
            price=Decimal("20"),
        )
        db.add(variant)
        await db.flush()
        db.add_all(
            [
                InventoryBalance(
                    tenant_id=tid,
                    warehouse_id=warehouse.id,
                    variant_id=variant.id,
                    on_hand=1,
                    # Stocked long ago: ageing starts at first stocked, so a
                    # balance created today is new stock, not dead (review2).
                    created_at=datetime.now(UTC) - timedelta(days=100),
                ),
                VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("10")),
            ]
        )
    await db.flush()

    dead = await metric_service.dead_stock(db, tid)
    assert dead["n"] == 60, dead
    assert dead["value"] == "600.00"
    assert dead["total_balances"] == 60
    assert dead["rows_returned"] == 50
    assert dead["truncated"] is True
    never = [b for b in dead["ageing_bands"] if b["band"] == "never_sold"][0]
    assert never["units"] == 60
