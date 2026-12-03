"""A cancelled order is not an order the shop sold.

Seen live: the shop's till had 63 receipts after the day's 9 voids, and the assistant answered
«آخر 3 أيام: 72 فاتورة» because the count took every order row — a voided sale keeps its order for
the audit trail. The shift close and the day report have always read a void that way; the count now
agrees with them, so one question gets one number.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.analytics.compiler import compute_fact
from app.modules.customers.models import Customer
from app.modules.orders.models import Order

pytestmark = pytest.mark.usefixtures("db")

NOW = datetime.now(UTC)


async def _order(db, tenant_id, customer, status="confirmed", age_hours=1):
    order = Order(
        tenant_id=tenant_id,
        number=f"T-{uuid.uuid4().hex[:8]}",
        customer_id=customer.id,
        status=status,
        grand_total=100,
        placed_at=NOW - timedelta(hours=age_hours),
    )
    db.add(order)
    await db.flush()
    return order


async def test_a_cancelled_order_is_not_counted(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer = Customer(tenant_id=tenant_id, name="Counter Customer")
    db.add(customer)
    await db.flush()

    await _order(db, tenant_id, customer)
    await _order(db, tenant_id, customer)
    await _order(db, tenant_id, customer, status="cancelled")

    fact = await compute_fact(
        db,
        tenant_id,
        "orders_placed",
        _period(NOW - timedelta(days=3), NOW),
        fact_id="F1",
    )

    assert fact.value == 2


def _period(start, end):
    from app.modules.analytics.contracts import (
        AnalysisPeriod,
        MaturityPolicy,
        MaturityStatus,
    )

    return AnalysisPeriod(
        start=start,
        end=end,
        timezone="Africa/Cairo",
        attribution_basis="placed_at",
        maturity_policy=MaturityPolicy(kind="immediate"),
        maturity_status=MaturityStatus.MATURE,
        data_as_of=NOW,
    )
