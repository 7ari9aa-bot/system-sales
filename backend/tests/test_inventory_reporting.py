"""Tests for Inventory Reporting Centre and Analytics (§4 Phase 6, 6.3)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import (
    InventoryReportingService,
    InventoryService,
    ReplenishmentService,
)
from app.modules.inventory.stock_view import StockLevelService


async def _warehouse(db: AsyncSession, tenant_id: uuid.UUID) -> Warehouse:
    wh = Warehouse(
        tenant_id=tenant_id,
        name="Report WH",
        code=f"RPT-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(wh)
    await db.flush()
    return wh


# ═══════════════════════════════════════════════════════════════════════════
# 6.6 Stock Summary Across Positions & Valuation
# ═══════════════════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════════════════
# 6.7 Low Stock Alerts and Dead Stock Detection
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_low_stock_reports(db: AsyncSession, tenant_ctx):
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)

    prod = await CatalogService.create_product(
        db, tid, title="Alert Prod", slug=f"ap-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tid, prod.id, price="15.00")

    # One per-branch truth (axis A, superseding settings map D22): the
    # branch policy's min_stock IS this branch's reorder level, so the
    # alert, the stock screen and the replenishment suggestion all read
    # it; the variant level and shop default only fill in where no policy
    # exists. max_stock still sizes the suggested reorder quantity.
    await ReplenishmentService.set_policy(
        db, tid, variant_id=var.id, warehouse_id=wh.id, min_stock=15, max_stock=30
    )

    # Stock only 8 units — above the shop default of 2, below the branch
    # level of 15: the branch policy raises the alert on its own.
    await InventoryService.move(
        db, tid, var.id, wh.id, direction="in", quantity=8, reason="purchase"
    )
    alerts = await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)
    assert len(alerts) == 1
    assert alerts[0]["threshold_source"] == "branch_policy"

    # A variant level set afterwards does not override the branch policy.
    await StockLevelService.set_reorder_level(db, tid, var.id, 15)
    alerts = await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)
    assert len(alerts) == 1
    assert alerts[0]["variant_id"] == str(var.id)
    assert alerts[0]["available"] == 8
    assert alerts[0]["min_stock"] == 15
    assert alerts[0]["reorder_level"] == 15
    assert alerts[0]["threshold_source"] == "branch_policy"
    assert alerts[0]["deficit"] == 7
    assert alerts[0]["reorder_quantity"] == 22  # target_stock 30 - available 8

    # A stored variant 0 does not silence a branch whose policy speaks:
    # the branch level is the truth here. Quiet in this branch is a policy
    # min_stock of 0 — the owner decided not to hear about it here.
    await StockLevelService.set_reorder_level(db, tid, var.id, 0)
    assert len(await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)) == 1
    await ReplenishmentService.set_policy(
        db, tid, variant_id=var.id, warehouse_id=wh.id, min_stock=0, max_stock=30
    )
    assert (await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)) == []


@pytest.mark.asyncio
async def test_low_stock_alert_falls_back_to_the_shop_setting(db: AsyncSession, tenant_ctx):
    """No stored level: the alert reads inventory.low_stock_threshold (D22, phase 6)."""
    from app.modules.settings.service import SettingsService

    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)

    prod = await CatalogService.create_product(
        db, tid, title="Default Prod", slug=f"dp-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tid, prod.id, price="15.00")
    await InventoryService.move(
        db, tid, var.id, wh.id, direction="in", quantity=8, reason="purchase"
    )

    # The shop default is 2, so 8 units is healthy.
    assert (await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)) == []

    # The owner raises the shop default to 10: the same 8 units are now low.
    await SettingsService(db, tid).set("inventory.low_stock_threshold", 10)
    alerts = await InventoryReportingService.low_stock_alerts(db, tid, warehouse_id=wh.id)
    assert len(alerts) == 1
    assert alerts[0]["min_stock"] == 10
    assert alerts[0]["reorder_level"] == 10
    assert alerts[0]["threshold_source"] == "shop_default"
    assert alerts[0]["deficit"] == 2
    # No replenishment policy exists, so the suggestion is just "reach the level".
    assert alerts[0]["reorder_quantity"] == 2


# ═══════════════════════════════════════════════════════════════════════════
# 6.8 Apparel Insights: Velocity, Stockout Risk & Branch Rebalancing
# ═══════════════════════════════════════════════════════════════════════════
