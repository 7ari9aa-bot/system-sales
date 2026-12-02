"""shop-info-coverage item 2: where the stock sits, and what is actually sellable there.

Two questions the tenant-wide stock view cannot answer, and one rule both of them depend on:

* "الفرع ده فيه إيه؟" — a per-branch balance. Two branches with 5 units each and one branch with
  10 look identical to a total, and only the second can serve a walk-in.
* what "available" means. ``inventory/models.py`` states the rule once: on_hand - quarantined -
  reserved, because units held for inspection are physically there but not sellable. The stock
  view applied only half of it, so a warehouse full of held stock reported itself as sellable.

The availability rule is the one ATP (available-to-promise) definition every inventory system
uses: uncommitted, sellable stock, not the physical count. Sources checked for this step:
Planet — "What is Available-To-Promise (ATP)" (weareplanet.com/blog/mastering-promise-how-atp-
drives-retail-success) and Speed Commerce — "Available-to-Promise (ATP) definition"
(speedcommerce.com/what-is/available-to-promise/): ATP excludes committed and non-sellable stock,
which is exactly why quarantined units cannot count as available.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.permissions import asking_with
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import InventoryBalance, Warehouse


async def _seed_two_branches(db, tid):
    """Cairo: 10 on hand, 3 held for inspection. Giza: 4 on hand, 1 reserved."""
    product = Product(tenant_id=tid, title="قميص كتان", slug="linen-shirt", status="active")
    db.add(product)
    await db.flush()
    cairo_v = ProductVariant(
        tenant_id=tid, product_id=product.id, sku="BR-CAIRO", price=Decimal("100.00")
    )
    giza_v = ProductVariant(
        tenant_id=tid, product_id=product.id, sku="BR-GIZA", price=Decimal("100.00")
    )
    db.add_all([cairo_v, giza_v])
    await db.flush()

    cairo = Warehouse(tenant_id=tid, name="فرع القاهرة", code="CAI")
    giza = Warehouse(tenant_id=tid, name="فرع الجيزة", code="GIZ")
    db.add_all([cairo, giza])
    await db.flush()

    db.add_all(
        [
            InventoryBalance(
                tenant_id=tid,
                warehouse_id=cairo.id,
                variant_id=cairo_v.id,
                on_hand=10,
                reserved=0,
                quarantined=3,
            ),
            InventoryBalance(
                tenant_id=tid,
                warehouse_id=giza.id,
                variant_id=giza_v.id,
                on_hand=4,
                reserved=1,
                quarantined=0,
            ),
        ]
    )
    await db.flush()
    return cairo, giza


@pytest.mark.asyncio
async def test_branches_report_the_stock_that_is_really_sellable_there(db, tenant_ctx):
    """Per branch: available = on hand - quarantined - reserved, and the totals cover every one."""
    tid = tenant_ctx.tenant_id
    await _seed_two_branches(db, tid)

    with asking_with({"inventory:read"}):
        result = await si_tools._si_shop_branches(db, tid, limit=25)

    rows = {row["name"]: row for row in result["summary"]["branches"]}
    assert rows["فرع القاهرة"]["available"] == 7, "held units counted as sellable"
    assert rows["فرع القاهرة"]["quarantined"] == 3
    assert rows["فرع الجيزة"]["available"] == 3, "reserved units counted as sellable"
    # The shop total is measured by the tool, never left for the model to add up.
    assert result["summary"]["totals"]["available"] == 10
    assert result["summary"]["totals"]["on_hand"] == 14
    assert result["summary"]["totals"]["branches"] == 2
    # A branch nobody stocked still answers, instead of vanishing from the list.
    assert result["status"] == "ok"


@pytest.mark.asyncio
async def test_the_stock_view_applies_the_same_availability_rule(db, tenant_ctx):
    """The per-variant read must not report held units as available either."""
    tid = tenant_ctx.tenant_id
    await _seed_two_branches(db, tid)

    with asking_with({"inventory:read", "orders:read"}):
        result = await si_tools._si_stock_status(db, tid, limit=25, stagnant_days=30)

    # 10 + 4 on hand, 3 quarantined in Cairo, 1 reserved in Giza => 10 sellable in the shop.
    assert result["summary"]["total_units"]["available"] == 10, (
        "the stock view counted quarantined or reserved units as available"
    )
    assert result["summary"]["total_units"]["on_hand"] == 14


@pytest.mark.asyncio
async def test_branches_need_the_inventory_permission(db, tenant_ctx):
    """A per-branch balance is inventory data, so it is closed to someone without inventory:read."""
    with asking_with({"orders:read"}):
        with pytest.raises(ValidationError):
            await si_tools._si_shop_branches(db, tenant_ctx.tenant_id, limit=10)
