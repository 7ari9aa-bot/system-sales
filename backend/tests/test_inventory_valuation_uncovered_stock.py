"""Stock that never produced a FIFO layer still has to carry its value.

A purchase writes an ``InventoryCostLayer`` row, so layer-only valuation worked for
purchased goods. Stock that arrived any other way — an intake, an opening balance, a
manual adjustment — has a real quantity and no layer at all, so the report used to
value it at nothing: a shop holding 205,205.67 of goods was told it held 12,044.

The quantity the layers do not cover is now valued at the variant's moving average
(``variant_costs.avg_cost``), which is the number the inventory screen shows.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.purchasing.models  # noqa: F401
from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.inventory.service import ValuationService
from app.modules.purchasing.models import VariantCost


async def _warehouse(db: AsyncSession, tenant_id: uuid.UUID) -> Warehouse:
    wh = Warehouse(
        tenant_id=tenant_id,
        name="Uncovered WH",
        code=f"UNC-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(wh)
    await db.flush()
    return wh


@pytest.mark.asyncio
async def test_stock_without_a_cost_layer_is_valued_at_the_moving_average(
    db: AsyncSession, tenant_ctx
):
    """Five units on the shelf, no purchase behind them: 5 x 40.00 = 200.00."""
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)
    prod = await CatalogService.create_product(
        db, tid, title="Intake Only", slug=f"io-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tid, prod.id, price="100.00")

    db.add(
        InventoryBalance(
            tenant_id=tid,
            warehouse_id=wh.id,
            variant_id=var.id,
            on_hand=5,
        )
    )
    db.add(VariantCost(tenant_id=tid, variant_id=var.id, avg_cost=Decimal("40.00")))
    await db.flush()

    val = await ValuationService.calculate_valuation(db, tid, variant_id=var.id)

    assert val["total_quantity"] == 5
    assert val["total_valuation"] == Decimal("200.0000")
    assert val["average_unit_cost"] == Decimal("40.0000")
    # Priced by the moving average, so nothing is left unpriced and the FIFO
    # ledger itself is empty for this variant.
    assert val["unpriced_quantity"] == 0
    assert val["fifo_valuation"] == Decimal("0.0000")
    assert val["layer_count"] == 0


@pytest.mark.asyncio
async def test_stock_with_no_moving_average_is_reported_not_valued_at_zero(
    db: AsyncSession, tenant_ctx
):
    """An unknown cost is named in the report instead of quietly adding nothing."""
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)
    prod = await CatalogService.create_product(
        db, tid, title="No Cost", slug=f"nc-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tid, prod.id, price="90.00")

    db.add(
        InventoryBalance(
            tenant_id=tid,
            warehouse_id=wh.id,
            variant_id=var.id,
            on_hand=3,
        )
    )
    await db.flush()

    val = await ValuationService.calculate_valuation(db, tid, variant_id=var.id)

    assert val["total_quantity"] == 3
    assert val["total_valuation"] == Decimal("0.0000")
    assert val["unpriced_quantity"] == 3
    assert val["fifo_valuation"] == Decimal("0.0000")


@pytest.mark.asyncio
async def test_the_report_follows_the_shop_basis_when_layers_disagree(
    db: AsyncSession, tenant_ctx
):
    """Eight units bought at 20 with a moving average of 15: the shop's inventory
    screen says 120, so the report must say 120 too — the FIFO figure (160) stays
    visible as its own number instead of being the headline."""
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)
    prod = await CatalogService.create_product(
        db, tid, title="Basis Item", slug=f"bi-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tid, prod.id, price="50.00")

    db.add(
        InventoryBalance(
            tenant_id=tid,
            warehouse_id=wh.id,
            variant_id=var.id,
            on_hand=8,
        )
    )
    db.add(VariantCost(tenant_id=tid, variant_id=var.id, avg_cost=Decimal("15.00")))
    await db.flush()
    await ValuationService.create_cost_layer(
        db, tid, variant_id=var.id, warehouse_id=wh.id, quantity=8, unit_cost="20.00"
    )

    val = await ValuationService.calculate_valuation(db, tid, variant_id=var.id)

    assert val["total_quantity"] == 8
    assert val["total_valuation"] == Decimal("120.0000")
    assert val["fifo_valuation"] == Decimal("160.0000")
    assert val["fifo_quantity"] == 8
    assert val["unpriced_quantity"] == 0
