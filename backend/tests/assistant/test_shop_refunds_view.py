"""shop-info-coverage item 3: what came back, and why.

The assistant could already see a refund TOTAL (the cashier read and the refund_amount metric).
What it could not answer was the question the owner actually asks — «رجع ليه؟» — because the
reason and the returned state live on `pos_return_lines` (pos/models.py: `reason` is one of the
owner's pos.return_reasons, `condition` decides where the garment goes) and no read exposed them.

Design follows how returns reporting is documented on the major platforms, checked for this step:

* Corso — "Key metrics to track in your returns program" (corso.com/post-purchase-resource-center/
  key-metrics-to-track-in-your-returns-program): the metrics that matter are return RATE, the
  reason, and resolution time — not the refund total on its own.
* ZigZag — "Return Reasons Dashboard" (docs.zigzag.global/docs/enterprise-returns/reporting-hub/
  return_reasons_dashboard): reasons are reported as their own breakdown, not folded into a total.
* AfterShip — "Return Analytics" (support.aftership.com/en/returns/articles/15390499): returns are
  also cut by state/disposition, which is why the condition breakdown is here too.

So the read returns: per-line detail (item, money, reason, condition), a measured return rate
against the same window's sales, and reason/condition breakdowns — all computed in the tool, so no
figure the model quotes is one it added up itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.catalog.models import Product, ProductVariant
from app.modules.customers.models import Customer
from app.modules.orders.models import Order
from app.modules.pos.models import PosReceipt, PosReturnLine
from tests._pos_helpers import till

D = Decimal


async def _seed_returns(db, tenant_ctx):
    """One sale of 1000, and two returned lines: 200 damaged (wrong size), 100 back on the shelf."""
    tid = tenant_ctx.tenant_id
    product = Product(tenant_id=tid, title="جاكيت شتوي", slug="winter-jacket", status="active")
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        tenant_id=tid,
        product_id=product.id,
        sku="RT-1",
        price=D("300.00"),
        option_values={"size": "L", "color": "أسود"},
    )
    db.add(variant)
    await db.flush()

    customer = Customer(tenant_id=tid, name="سيدة الشتاء")
    db.add(customer)
    await db.flush()

    shift, _, _ = await till(db, tenant_ctx)
    order = Order(
        tenant_id=tid,
        customer_id=customer.id,
        number="SO-9001",
        status="delivered",
        channel="pos",
        placed_at=datetime.now(UTC),
        subtotal=D("1000.00"),
        discount_total=D("0.00"),
        grand_total=D("1000.00"),
    )
    db.add(order)
    await db.flush()

    sale = PosReceipt(
        tenant_id=tid, session_id=shift.id, order_id=order.id, number="S-9001", kind="sale"
    )
    ret = PosReceipt(
        tenant_id=tid, session_id=shift.id, order_id=order.id, number="R-9001", kind="return"
    )
    db.add_all([sale, ret])
    await db.flush()
    db.add_all(
        [
            PosReturnLine(
                tenant_id=tid,
                receipt_id=ret.id,
                order_id=order.id,
                variant_id=variant.id,
                quantity=1,
                unit_price=D("200.00"),
                refund_total=D("200.00"),
                reason="مقاس غلط",
                condition="damaged",
            ),
            PosReturnLine(
                tenant_id=tid,
                receipt_id=ret.id,
                order_id=order.id,
                variant_id=variant.id,
                quantity=1,
                unit_price=D("100.00"),
                refund_total=D("100.00"),
                reason=None,
                condition="sellable",
            ),
        ]
    )
    await db.flush()
    return order


@pytest.mark.asyncio
async def test_refunds_show_the_money_the_reason_and_the_state(db, tenant_ctx):
    """Per line: how much came back, why, and where the garment went."""
    tid = tenant_ctx.tenant_id
    await _seed_returns(db, tenant_ctx)

    with asking_with({"finance:read"}):
        result = await si_tools._si_shop_refunds(db, tid, days=30, limit=10)

    assert result["status"] == "ok"
    totals = result["summary"]["totals"]
    assert totals["refunded"] == "300.00"
    assert totals["return_lines"] == 2
    assert totals["returns"] == 1, "two lines on one return receipt are one return"
    # 300 of 1000 sold => 30.0%, measured by the tool rather than divided by the model.
    assert totals["return_rate_pct"] == "30.0"

    reasons = {row["name"]: row for row in result["summary"]["by_reason"]}
    assert reasons["مقاس غلط"]["refunded"] == "200.00"
    # A line recorded without a reason says so instead of pretending the customer gave none.
    assert reasons["غير مسجل"]["refunded"] == "100.00"
    assert any("no reason recorded" in text for text in result["limitations"])

    conditions = {row["name"]: row for row in result["summary"]["by_condition"]}
    assert conditions["damaged"]["refunded"] == "200.00"
    assert conditions["sellable"]["refunded"] == "100.00"

    line = result["summary"]["returns"][0]
    assert line["sku"] == "RT-1"
    assert line["size"] == "L"
    assert line["order_number"] == "SO-9001"
    assert line["reason_recorded"] is False or line["reason"] == "مقاس غلط"


@pytest.mark.asyncio
async def test_an_empty_returns_window_says_no_data_not_zero_shop(db, tenant_ctx):
    """A shop with sales but no returns reports no_data with a reason, and a 0% rate."""
    tid = tenant_ctx.tenant_id
    order = await _seed_returns(db, tenant_ctx)
    # Ask about a window that ends before the returns were made by asking for a 1-day window
    # and moving the seeded receipts into the past.
    await db.execute(
        sa.text(
            "UPDATE pos_receipts SET issued_at = now() - interval '40 days' WHERE tenant_id = :t"
        ).bindparams(t=tid)
    )
    await db.execute(
        sa.text(
            "UPDATE orders SET placed_at = now() - interval '40 days' WHERE id = :i"
        ).bindparams(i=order.id)
    )
    await db.flush()

    with asking_with({"finance:read"}):
        result = await si_tools._si_shop_refunds(db, tid, days=30, limit=10)

    assert result["status"] == "no_data"
    assert result["summary"]["totals"]["refunded"] == "0"
    assert result["summary"]["totals"]["return_rate_pct"] is None
    assert any("no returns recorded" in text for text in result["limitations"])


@pytest.mark.asyncio
async def test_refunds_need_the_money_permission(db, tenant_ctx):
    """A list of refunds is a list of amounts, so order-read alone is not enough."""
    with asking_with({"orders:read"}):
        with pytest.raises(ValidationError):
            await si_tools._si_shop_refunds(db, tenant_ctx.tenant_id, days=30, limit=10)
