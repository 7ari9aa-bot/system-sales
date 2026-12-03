"""«أكتر صنف اتباع» is answered from the till, which is where the shop sells.

Seen live: the owner's shop had 72 receipts and the assistant answered «صفر / مفيش مبيعات», because
the read took the order lines alone and a cashier sale's truth lives in the POS report. The read now
asks the same report the owner's «أفضل المنتجات» screen shows (net of returns, invoice discount
shared over the lines) and only adds orders that never reached the till, so the answer and the
screen cannot disagree and nothing is counted twice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.modules.ai.agents.sales_intelligence.tools import _si_top_products
from app.modules.orders.models import Order, OrderItem
from tests._pos_sell import sell as pos_sell
from tests.test_pos_exchange import _customer, _register, _sellable_variant

pytestmark = pytest.mark.usefixtures("db")


async def _till(db, tenant_ctx):
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    return PosService, pos_session, await _customer(db, tenant_ctx)


async def _sell(db, tenant_ctx, PosService, pos_session, customer, variant, qty, price):
    return await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": qty}],
        tenders=[{"method": "cash", "amount": str(Decimal(price) * qty)}],
    )


def _entry(result, sku):
    return next(e for e in result["summary"]["entries"] if e["sku"] == sku)


async def test_a_till_sale_is_what_sold(db, tenant_ctx):
    """The sale is rung at the counter, so the answer carries its units and its money."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    await _sell(db, tenant_ctx, PosService, pos_session, customer, variant, 3, "100.00")

    result = await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5)

    entry = _entry(result, variant.sku)
    assert entry["units"] == 3
    assert entry["revenue"] == "300.00"
    # and the figure the model is allowed to quote is the same number
    money = [
        f
        for f in result["facts"]
        if f["metric"] == "revenue" and f["filters"].get("sku") == variant.sku
    ]
    assert [f["value"] for f in money] == ["300.00"]


async def test_what_came_back_is_taken_off(db, tenant_ctx):
    """Units sold stay what was sold; the money is NET of the return, like the owner's screen."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    sold = await _sell(db, tenant_ctx, PosService, pos_session, customer, variant, 3, "100.00")
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 2}],
        restock=True,
    )

    entry = _entry(await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5), variant.sku)

    assert (entry["units"], entry["returned_units"], entry["net_units"]) == (3, 2, 1)
    assert entry["revenue"] == "100.00"


async def test_an_order_that_never_reached_the_till_still_counts(db, tenant_ctx):
    """An online order is a sale too, and it is added without touching the till's own rows."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    online = await _sellable_variant(db, tenant_ctx, price="80.00", stock=10)
    order = Order(
        tenant_id=tenant_ctx.tenant_id,
        customer_id=customer.id,
        number=f"WEB-{uuid.uuid4().hex[:6]}",
        status="confirmed",
        grand_total=Decimal("160.00"),
        placed_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            tenant_id=tenant_ctx.tenant_id,
            order_id=order.id,
            variant_id=online.id,
            title=online.title,
            sku=online.sku,
            quantity=2,
            unit_price=Decimal("80.00"),
            total=Decimal("160.00"),
        )
    )
    await db.flush()

    entry = _entry(await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5), online.sku)

    assert entry["units"] == 2
    assert entry["revenue"] == "160.00"


async def test_a_till_sale_is_not_counted_twice(db, tenant_ctx):
    """The till's sale has order lines of its own; adding them again would double the shop's day."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="50.00", stock=50)
    await _sell(db, tenant_ctx, PosService, pos_session, customer, variant, 2, "50.00")

    entry = _entry(await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5), variant.sku)

    assert entry["units"] == 2
    assert entry["revenue"] == "100.00"


async def test_a_season_answer_only_counts_that_collection(db, tenant_ctx):
    """«كيف باعت مجموعة الصيف» is about the products the shop labelled with that season."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    summer = await _sellable_variant(db, tenant_ctx, price="60.00", stock=20)
    winter = await _sellable_variant(db, tenant_ctx, price="60.00", stock=20)
    await _sell(db, tenant_ctx, PosService, pos_session, customer, summer, 4, "60.00")
    await _sell(db, tenant_ctx, PosService, pos_session, customer, winter, 6, "60.00")
    from sqlalchemy import update

    from app.modules.catalog.models import Product

    await db.execute(update(Product).where(Product.id == summer.product_id).values(season="SS26"))

    result = await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5, season="SS26")

    assert [e["sku"] for e in result["summary"]["entries"]] == [summer.sku]
    assert result["summary"]["entries"][0]["units"] == 4


async def test_a_till_sale_is_named_by_the_product_not_the_size_axis(db, tenant_ctx):
    """Seen live on fihrist.world: the answer called the best seller «مقاس واحد» (the size axis)
    while the owner's own screen called it TSHIRT-M, so the number was right and the name was
    wrong. The product's title is the name; the line's title is only the variant."""
    PosService, pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    await _sell(db, tenant_ctx, PosService, pos_session, customer, variant, 2, "100.00")

    entry = _entry(await _si_top_products(db, tenant_ctx.tenant_id, days=3, limit=5), variant.sku)

    assert entry["title"] == "صنف"  # the product, not «وحدة» (the variant's title)
    assert entry["variant_title"] == "وحدة"
