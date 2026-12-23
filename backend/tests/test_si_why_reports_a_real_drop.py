"""A-02: the exact -1400 drop the scenario round measured, through the si_why router."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.ai.agents.sales_intelligence.tools import _si_why
from app.modules.customers.models import Customer
from app.modules.orders.models import Order, Shipment

NOW = datetime.now(UTC)


async def _orders(db, tenant_id, *, count, days_ago, total, tag):
    customer = Customer(tenant_id=tenant_id, name=f"c-{tag}")
    db.add(customer)
    await db.flush()
    for i in range(count):
        placed = NOW - timedelta(days=days_ago, hours=i)
        order = Order(
            tenant_id=tenant_id,
            number=f"{tag}-{i}",
            customer_id=customer.id,
            status="delivered",
            grand_total=Decimal(total),
            channel="web",
            placed_at=placed,
        )
        db.add(order)
        await db.flush()
        db.add(
            Shipment(
                tenant_id=tenant_id,
                order_id=order.id,
                status="delivered",
                shipped_at=placed,
                delivered_at=placed,
            )
        )
    await db.flush()


async def test_a02_the_1400_drop_is_reported(db, tenant_ctx):
    # Same order count both windows: 2 orders of 250 now, 2 of 950 before.
    await _orders(db, tenant_ctx.tenant_id, count=2, days_ago=5, total="250.00", tag="now")
    await _orders(db, tenant_ctx.tenant_id, count=2, days_ago=40, total="950.00", tag="before")

    # drivers decomposes revenue: the asker holds finance:read
    with asking_with({"finance:read"}):
        out = await _si_why(db, tenant_ctx.tenant_id, focus="drivers", days=30)

    print("SUMMARY:", out["summary"])
    print("DRIVERS:", out["drivers"])
    row = out["drivers"][0]
    assert Decimal(row["total_delta"]) == Decimal("-1400.00"), row
    assert Decimal(row["orders_contribution"]) == Decimal("0.00"), row
    assert Decimal(row["aov_contribution"]) == Decimal("-1400.00"), row
