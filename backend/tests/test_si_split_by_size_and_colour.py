"""A-04: a clothing shop's first question — which size and which colour actually sold.

The gap: `si_metric(mode=split)` could only divide by channel, product, governorate and carrier.
Size and colour live on the variant (`product_variants.option_values`), and nothing in the sales
path read them, so "which size sells most" had no answer at all — in a shop whose whole inventory
is organised by size and colour.

Measured on the real database: two delivered orders, four lines across two sizes and two colours,
and the split has to return the exact units and money per option.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.analytics.compiler import UnsupportedFilter, compute_breakdown
from app.modules.analytics.contracts import AnalysisPeriod, MaturityPolicy, MaturityStatus
from app.modules.catalog.models import Product, ProductVariant
from app.modules.customers.models import Customer
from app.modules.orders.models import Order, OrderItem, Shipment

REFERENCE = datetime.now(UTC)


async def _seed_garments(db, tenant_id: uuid.UUID) -> None:
    """Two delivered orders: M/black x3, L/black x1, M/white x2, and one variant with no option."""
    customer = Customer(tenant_id=tenant_id, name="Size Customer")
    db.add(customer)
    await db.flush()
    product = Product(tenant_id=tenant_id, title="قميص كتان", slug=f"shirt-{uuid.uuid4().hex[:8]}")
    db.add(product)
    await db.flush()

    def variant(options: dict, price: float) -> ProductVariant:
        return ProductVariant(
            tenant_id=tenant_id,
            product_id=product.id,
            sku=f"SKU-{uuid.uuid4().hex[:8]}",
            option_values=options,
            price=price,
        )

    black_m = variant({"size": "M", "color": "أسود"}, 300.0)
    black_l = variant({"size": "L", "color": "أسود"}, 320.0)
    white_m = variant({"size": "M", "color": "أبيض"}, 280.0)
    unlabelled = variant({}, 100.0)
    db.add_all([black_m, black_l, white_m, unlabelled])
    await db.flush()

    lines = [
        (black_m, 3, 900.0),
        (black_l, 1, 320.0),
        (white_m, 2, 560.0),
        (unlabelled, 1, 100.0),
    ]
    for days_ago, chunk in ((2, lines[:2]), (6, lines[2:])):
        order = Order(
            tenant_id=tenant_id,
            number=f"O-{uuid.uuid4().hex[:10]}",
            customer_id=customer.id,
            status="fulfilled",
            grand_total=sum(total for _variant, _qty, total in chunk),
            channel="web",
            placed_at=REFERENCE - timedelta(days=days_ago),
        )
        db.add(order)
        await db.flush()
        db.add(
            Shipment(
                tenant_id=tenant_id,
                order_id=order.id,
                carrier="Bosta",
                status="delivered",
                shipped_at=REFERENCE - timedelta(days=days_ago),
                delivered_at=REFERENCE - timedelta(days=days_ago),
            )
        )
        for v, quantity, total in chunk:
            db.add(
                OrderItem(
                    tenant_id=tenant_id,
                    order_id=order.id,
                    variant_id=v.id,
                    title=product.title,
                    sku=v.sku,
                    quantity=quantity,
                    unit_price=total / quantity,
                    total=total,
                )
            )
    await db.flush()


def _period() -> AnalysisPeriod:
    return AnalysisPeriod(
        start=REFERENCE - timedelta(days=30),
        end=REFERENCE,
        timezone="Africa/Cairo",
        attribution_basis="delivered_at",
        maturity_policy=MaturityPolicy(kind="carrier_curve", settle_days=7),
        maturity_status=MaturityStatus.MATURE,
        data_as_of=REFERENCE,
    )


async def test_the_sizes_that_sold_are_returned_with_units_and_money(db, tenant_ctx):
    await _seed_garments(db, tenant_ctx.tenant_id)

    rows = await compute_breakdown(
        db, tenant_ctx.tenant_id, "delivered_revenue", _period(), dimension="size"
    )
    by_size = {key: (value, count) for key, value, count in rows}

    assert by_size["M"][1] == 5, "size M sold three black and two white"
    assert by_size["L"][1] == 1
    assert by_size["M"][0] == 1460, "the money is the line net, so 900 + 560"
    assert by_size["L"][0] == 320
    # A variant with no option recorded is accounted for, not silently dropped: the buckets must
    # add up to every line or the shop is told a smaller total than it sold.
    assert by_size["unspecified"][1] == 1


async def test_the_colours_that_sold_are_returned(db, tenant_ctx):
    await _seed_garments(db, tenant_ctx.tenant_id)

    rows = await compute_breakdown(
        db, tenant_ctx.tenant_id, "delivered_revenue", _period(), dimension="color"
    )
    by_colour = {key: count for key, _value, count in rows}

    assert by_colour == {"أسود": 4, "أبيض": 2, "unspecified": 1}


async def test_a_metric_that_cannot_be_split_by_size_still_refuses_loudly(db, tenant_ctx):
    """`orders_placed` counts orders, and one order carries several sizes: a size split there
    would divide one order across buckets and double-count it. The registry keeps it out."""
    with pytest.raises(UnsupportedFilter):
        await compute_breakdown(
            db, tenant_ctx.tenant_id, "orders_placed", _period(), dimension="size"
        )
