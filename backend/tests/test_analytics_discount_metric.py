"""«الخصومات كام؟» has an answer: the discount the shop gave, from the order itself.

A clothing shop discounts all the time (season clearance, second piece, a friend-of-the-owner
price), and `orders.discount_total` has carried that number all along while nothing in the
assistant layer read it — `grep discount app/modules/analytics` returned nothing, so the
question a shop owner asks weekly had no metric behind it.

The first two tests need no database: they prove the metric is registered as money and that its
statement reads the discount column under the same tenant and window rules as every other
orders metric. The third proves the arithmetic on the real schema.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.modules.analytics.compiler import compile_metric, computable_metric_names, compute_fact
from app.modules.analytics.contracts import AnalysisPeriod, MaturityPolicy, MaturityStatus
from app.modules.analytics.semantic import all_metrics
from app.modules.customers.models import Customer
from app.modules.orders.models import Order

NOW = datetime.now(UTC)


def _period() -> AnalysisPeriod:
    return AnalysisPeriod(
        start=NOW - timedelta(days=30),
        end=NOW,
        timezone="Africa/Cairo",
        attribution_basis="placed_at",
        maturity_policy=MaturityPolicy(kind="immediate"),
        maturity_status=MaturityStatus.MATURE,
        data_as_of=NOW,
    )


def test_the_discount_metric_exists_and_is_money():
    metric = all_metrics()["discount_amount"]
    assert metric.semantic_type == "money"
    assert metric.source == "orders"
    assert "discount_amount" in computable_metric_names()


def test_the_discount_statement_reads_the_discount_column_under_tenant_and_window():
    sql, params = compile_metric("discount_amount", uuid.uuid4(), _period())
    assert "SUM(o.discount_total)" in sql
    assert "o.tenant_id = :tenant_id" in sql
    assert "o.deleted_at IS NULL" in sql
    assert ">= :start" in sql and "< :end" in sql
    assert params["tenant_id"] and params["start"] and params["end"]


async def test_discount_amount_sums_only_this_tenants_live_orders_in_the_window(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = Customer(tenant_id=tenant_id, name="زبون الخصم")
    db.add(customer)
    await db.flush()

    def _order(*, discount: float, days: int, deleted: bool = False):
        order = Order(
            tenant_id=tenant_id,
            number=f"O-{uuid.uuid4().hex[:8]}",
            customer_id=customer.id,
            status="fulfilled",
            grand_total=100.0,
            discount_total=discount,
            channel="retail",
            placed_at=NOW - timedelta(days=days),
            deleted_at=NOW if deleted else None,
        )
        db.add(order)
        return order

    _order(discount=15.0, days=1)
    _order(discount=25.5, days=2)
    _order(discount=90.0, days=1, deleted=True)  # soft-deleted: never counted
    _order(discount=70.0, days=45)  # outside the window: never counted
    await db.flush()

    fact = await compute_fact(db, tenant_id, "discount_amount", _period(), fact_id="F1")
    assert fact.value == Decimal("40.5")
    assert fact.unit == "money"

    other = await compute_fact(db, uuid.uuid4(), "discount_amount", _period(), fact_id="F2")
    assert other.value == 0


async def test_net_sales_envelope_carries_discounts_memo(db, tenant_ctx):
    """The overview breakdown row (خصومات) reads net_sales.discounts: the
    same tenant/window/deleted rules as the sale-order basis, summed per
    order (never across the item join)."""
    from app.modules.analytics.metric_service import sales_summary

    tenant_id = tenant_ctx.tenant_id
    customer = Customer(tenant_id=tenant_id, name="زبون الخصم")
    db.add(customer)
    await db.flush()
    for discount, days, deleted in [(15.0, 1, False), (25.5, 2, False), (90.0, 1, True)]:
        db.add(
            Order(
                tenant_id=tenant_id,
                number=f"O-{uuid.uuid4().hex[:8]}",
                customer_id=customer.id,
                status="fulfilled",
                grand_total=100.0,
                discount_total=discount,
                channel="pos",
                placed_at=NOW - timedelta(days=days),
                deleted_at=NOW if deleted else None,
            )
        )
    await db.flush()
    summary = await sales_summary(
        db, tenant_id, since=NOW - timedelta(days=30), until=NOW + timedelta(days=1)
    )
    assert summary["net_sales"]["discounts"] == "40.50"
