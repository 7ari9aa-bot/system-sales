"""Axis analytics re-review (review2): reconciliation defects.

Numbers must reconcile across cards (gross - refunded = net, channel and
margin on the ex-VAT basis they claim), totals must cover the full set
(not the displayed LIMIT slice), new arrivals are not dead stock, and a
return-only variant must not vanish from product/margin.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import metric_service, registry
from app.modules.analytics.services._common import _money, net_of


def test_money_rounding_is_half_up_everywhere() -> None:
    # Summary (_common) and cards (metric_service) must agree to the piastre.
    assert _money(Decimal("2.345")) == Decimal("2.35")
    assert metric_service._money(Decimal("2.345")) == "2.35"
    assert _money(Decimal("-2.345")) == Decimal("-2.35")


def test_net_bridge_sums_when_refunds_exceed_gross() -> None:
    net, excess = net_of(Decimal("450"), Decimal("560"))
    assert net == Decimal("-110.00")
    assert excess == Decimal("110.00")


def test_registry_v5_states_the_new_bases() -> None:
    assert registry.REGISTRY_VERSION == "5"
    assert "stockout_episodes" in registry.get_spec("stockout").formula
    assert "first stocked" in registry.get_spec("dead_stock").formula
    assert "ex-VAT" in registry.get_spec("gross_margin").formula
    assert "till only" in registry.get_spec("busy_hours").formula


async def _seed_product(db: AsyncSession, tid: uuid.UUID, title: str):
    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.inventory.models import Warehouse

    product = Product(tenant_id=tid, title=title, slug=f"r2-{uuid.uuid4().hex[:8]}")
    warehouse = Warehouse(tenant_id=tid, name="فرع", code=f"W{uuid.uuid4().hex[:6]}")
    db.add_all([product, warehouse])
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        title="M",
        option_values={"size": "M"},
        price=Decimal("115"),
    )
    db.add(variant)
    await db.flush()
    return product, variant, warehouse


async def test_vat_extracted_and_return_only_variant_counts(db: AsyncSession, tenant_ctx) -> None:
    """Sale last month (115 incl. 15 VAT, cost 60), returned this window:
    margin/channel must show the ex-VAT return, not drop it."""
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.models import InventoryMovement
    from app.modules.orders.models import Order, OrderItem, OrderPayment, Refund
    from app.modules.purchasing.models import VariantCost

    tid = tenant_ctx.tenant_id
    _product, variant, warehouse = await _seed_product(db, tid, "بنطلون")
    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name="Buyer"
    )
    placed = datetime.now(UTC) - timedelta(days=40)
    order = Order(
        tenant_id=tid,
        customer_id=customer.id,
        number=f"SO-{uuid.uuid4().hex[:10].upper()}",
        status="completed",
        channel="whatsapp",
        grand_total=Decimal("115.00"),
        tax_included=Decimal("15.00"),
        placed_at=placed,
    )
    db.add(order)
    await db.flush()
    payment = OrderPayment(
        tenant_id=tid,
        order_id=order.id,
        method="card",
        status="captured",
        amount=Decimal("115.00"),
        paid_at=placed,
    )
    db.add_all(
        [
            OrderItem(
                tenant_id=tid,
                order_id=order.id,
                variant_id=variant.id,
                title="بنطلون",
                quantity=1,
                unit_price=Decimal("115"),
                total=Decimal("115.00"),
                tax_included=Decimal("15.00"),
            ),
            payment,
            InventoryMovement(
                tenant_id=tid,
                variant_id=variant.id,
                warehouse_id=warehouse.id,
                direction="in",
                quantity=1,
                reason="return",
                reference_type="order",
                reference_id=order.id,
                balance_after=1,
            ),
            VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("60")),
        ]
    )
    await db.flush()
    db.add(
        Refund(
            tenant_id=tid,
            payment_id=payment.id,
            amount=Decimal("115.00"),
            status="processed",
            processed_at=datetime.now(UTC) - timedelta(hours=2),
        )
    )
    await db.flush()

    since, until = datetime.now(UTC) - timedelta(days=7), datetime.now(UTC) + timedelta(hours=1)
    margin = await metric_service.gross_margin(db, tid, since=since, until=until)
    # No sale in window, one ex-VAT return of 100: revenue is -100 (the
    # variant is present, not dropped) and the margin % is refused.
    assert margin["net_revenue"] == "-100.00", margin
    assert margin["value"] is None
    assert margin["rows"] and margin["rows"][0]["net_revenue"] == "-100.00"

    channels = await metric_service.channel_sales(db, tid, since=since, until=until)
    whatsapp = [r for r in channels["rows"] if r["channel"] == "whatsapp"]
    assert whatsapp and whatsapp[0]["net_item_revenue"] == "-100.00", channels
    assert whatsapp[0]["share_pct"] is None  # no share of a negative total

    top = await metric_service.top_products(db, tid, since=since, until=until)
    assert top["best_sellers"]["rows"] == []  # nothing sold in window
    assert top["most_profitable"]["rows"] == []


async def test_new_arrival_is_not_dead_stock(db: AsyncSession, tenant_ctx) -> None:
    from app.modules.inventory.models import InventoryBalance
    from app.modules.purchasing.models import VariantCost

    tid = tenant_ctx.tenant_id
    _product, variant, warehouse = await _seed_product(db, tid, "جديد")
    db.add_all(
        [
            InventoryBalance(
                tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=5
            ),
            VariantCost(tenant_id=tid, variant_id=variant.id, avg_cost=Decimal("50")),
        ]
    )
    await db.flush()
    dead = await metric_service.dead_stock(db, tid)
    assert dead["n"] == 0, dead
    assert dead["value"] == "0.00"
    weeks = await metric_service.weeks_of_supply(db, tid)
    assert weeks["rows"][0]["state"] == "new_stock", weeks


async def test_sell_through_totals_cover_beyond_the_row_limit(db: AsyncSession, tenant_ctx) -> None:
    from app.modules.catalog.models import ProductVariant
    from app.modules.inventory.models import InventoryBalance

    tid = tenant_ctx.tenant_id
    product, variant, warehouse = await _seed_product(db, tid, "تشكيلة")
    db.add(
        InventoryBalance(tenant_id=tid, warehouse_id=warehouse.id, variant_id=variant.id, on_hand=3)
    )
    for i in range(4):
        v = ProductVariant(
            tenant_id=tid,
            product_id=product.id,
            title=f"V{i}",
            option_values={"size": "L"},
            price=Decimal("10"),
        )
        db.add(v)
        await db.flush()
        db.add(
            InventoryBalance(tenant_id=tid, warehouse_id=warehouse.id, variant_id=v.id, on_hand=2)
        )
    await db.flush()
    since, until = datetime.now(UTC) - timedelta(days=30), datetime.now(UTC)
    perf = await metric_service.variant_performance(db, tid, since=since, until=until, limit=2)
    sell = perf["sell_through"]
    assert sell["rows_returned"] == 2
    assert sell["total_variants"] == 5, sell
    assert sell["truncated"] is True
    assert sell["units_on_hand"] == 11  # 3 + 4x2, not the 2-row slice
    sizes = {r["label"]: r for r in perf["size_curve"]["by_size"]}
    assert sizes["L"]["on_hand"] == 8
    assert sizes["M"]["on_hand"] == 3


async def test_cancelled_payment_and_deleted_order_do_not_count(
    db: AsyncSession, tenant_ctx
) -> None:
    from app.modules.analytics.services.revenue import orders_count, revenue
    from app.modules.customers.service import CustomerService
    from app.modules.orders.models import Order, OrderPayment

    tid = tenant_ctx.tenant_id
    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:12]}", name="Buyer"
    )
    now = datetime.now(UTC)
    for status, deleted in (("cancelled", None), ("completed", now)):
        order = Order(
            tenant_id=tid,
            customer_id=customer.id,
            number=f"SO-{uuid.uuid4().hex[:10].upper()}",
            status=status,
            channel="whatsapp",
            grand_total=Decimal("200.00"),
            placed_at=now - timedelta(days=1),
            deleted_at=deleted,
        )
        db.add(order)
        await db.flush()
        db.add(
            OrderPayment(
                tenant_id=tid,
                order_id=order.id,
                method="card",
                status="captured",
                amount=Decimal("200.00"),
                paid_at=now - timedelta(days=1),
            )
        )
    await db.flush()
    since, until = now - timedelta(days=7), now + timedelta(hours=1)
    assert await revenue(db, tid, since=since, until=until) == Decimal("0.00")
    assert await orders_count(db, tid, since=since, until=until) == 0
