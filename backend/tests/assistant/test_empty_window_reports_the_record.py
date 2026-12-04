"""F-08 — a window with nothing in it must never be reported as a shop with nothing in it.

Measured live on production (2 Dec): «أعلى يوم مبيعات عندي» و«متوسط الأوردر» اتردوا من نافذة
30 يوم بـ«مفيش»، والقاعدة فيها يوم 2026-09-17 بـ1,112.98 ومتوسط أوردر 370.99. السبب إن الأداة
بترجّع أرقام النافذة وبس، فالنموذج ماعندوش أي حاجة يقولها غير «مفيش» — وهو صادق عن النافذة
وكاذب عن المحل. القاعدة اللي الأداة نفسها بتعلنها («المصدر الفاضي معناه مفيش تسجيل مش صفر»)
اتنقضت هنا، فالإصلاح بيرجّع نطاق السجل الحقيقي مع أي نافذة فاضية.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.customers.service import CustomerService
from app.modules.orders.models import Order

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


async def _walk_in(db, tid):
    """Every order belongs to a customer (orders.customer_id is NOT NULL).

    A walk-in sale is a real customer row, exactly as the POS resolver creates
    one, so the fixture makes one instead of leaving the column empty.
    """
    return await CustomerService.get_or_create_by_identity(
        db, tid, "walkin", f"walkin-{uuid.uuid4().hex[:10]}", name="Walk-in"
    )


def _order(tid, *, customer_id, number, days_ago, total, status="delivered"):
    return Order(
        tenant_id=tid,
        customer_id=customer_id,
        number=number,
        status=status,
        grand_total=Decimal(total),
        channel="pos",
        placed_at=NOW - timedelta(days=days_ago),
    )


@pytest.mark.asyncio
async def test_an_empty_window_reports_the_record_range(db, tenant_ctx):
    """The shop sold on 17 September only; a 30-day question must say so, not «مفيش»."""
    tid = tenant_ctx.tenant_id
    customer = await _walk_in(db, tid)
    # 76 days before 2 Dec 2026 is 17 Sep 2026 — the real day the production shop sold 1,112.98.
    db.add(_order(tid, customer_id=customer.id, number="SEP-1", days_ago=76, total="1112.98"))
    await db.flush()

    with asking_with({"orders:read"}):
        result = await si_tools._si_get_metric(db, tid, metric_name="delivered_revenue", days=30)

    outside = result.get("outside_the_window")
    assert outside, "an empty 30-day window was returned with no record range at all"
    assert outside["orders_outside_the_window"] == 1
    assert outside["record_first_day"] == "2026-09-17"
    assert outside["record_last_day"] == "2026-09-17"
    # The note is what the model reads, so it has to carry both facts and the instruction.
    assert "no orders at all in the last 30 day(s)" in outside["note"]
    assert "2026-09-17" in outside["note"]
    assert "never report an empty window as an empty shop" in outside["note"]
    assert any("2026-09-17" in line for line in result["limitations"])


@pytest.mark.asyncio
async def test_a_window_with_sales_carries_no_such_note(db, tenant_ctx):
    """A normal question must not grow an extra block or an extra limitation."""
    tid = tenant_ctx.tenant_id
    customer = await _walk_in(db, tid)
    db.add(_order(tid, customer_id=customer.id, number="TODAY-1", days_ago=1, total="500.00"))
    await db.flush()

    with asking_with({"orders:read"}):
        result = await si_tools._si_get_metric(db, tid, metric_name="delivered_revenue", days=30)

    assert "outside_the_window" not in result
    assert not any("no orders at all" in line for line in result.get("limitations") or [])


@pytest.mark.asyncio
async def test_a_shop_with_no_orders_at_all_stays_quiet(db, tenant_ctx):
    """An empty shop is genuinely empty: there is no range to report, so no note is invented."""
    with asking_with({"orders:read"}):
        result = await si_tools._si_get_metric(
            db, tenant_ctx.tenant_id, metric_name="delivered_revenue", days=30
        )

    assert "outside_the_window" not in result


@pytest.mark.asyncio
async def test_a_comparison_of_two_empty_windows_reports_the_record_range(db, tenant_ctx):
    """«قارنه بالشهر اللي فات» على نافذتين فاضيتين كان بيرد «الاتنين صفر» كأن المحل فاضي."""
    tid = tenant_ctx.tenant_id
    customer = await _walk_in(db, tid)
    db.add(_order(tid, customer_id=customer.id, number="SEP-2", days_ago=76, total="1112.98"))
    await db.flush()

    with asking_with({"orders:read"}):
        result = await si_tools._si_compare_periods(
            db, tid, metric_name="delivered_revenue", days=30
        )

    outside = result.get("outside_the_window")
    assert outside, "a comparison of two empty windows reported no record range"
    assert outside["record_last_day"] == "2026-09-17"
    assert any("2026-09-17" in line for line in result["limitations"])


@pytest.mark.asyncio
async def test_the_orders_table_refuses_an_order_with_no_customer(db, tenant_ctx):
    """Why the fixture above makes a customer instead of leaving the column empty.

    ``orders.customer_id`` has been NOT NULL since the first schema
    (``0b79f7470c1a_stage1_full_schema_63_tables``), and both writers
    (``OrderService.create_order`` and the POS, which resolves a shared walk-in
    customer) take a customer id. So the side that was wrong in F-B-208 was the
    fixture, not the column: this pins the invariant, so a future reader cannot
    "fix" the red test by making the column nullable again.
    """
    from sqlalchemy.exc import IntegrityError

    tid = tenant_ctx.tenant_id
    db.add(_order(tid, customer_id=None, number="NOCUST-1", days_ago=1, total="10.00"))
    with pytest.raises(IntegrityError, match="customer_id"):
        await db.flush()
    await db.rollback()
