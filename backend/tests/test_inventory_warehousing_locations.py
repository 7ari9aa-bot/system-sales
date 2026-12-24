"""Tests for Warehouse Locations and Relocation (D4, §4 Phase 3 — Warehousing).

Exit criterion:
  Quarantined stock is excluded from availability, excluded from the sale path,
  and visible as its own figure.
  Location balances track physical bins/shelves without altering warehouse on_hand.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.errors import ConflictError
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import (
    WarehouseLocationService,
)
from app.modules.settings.service import SettingsService


async def _warehouse(db: AsyncSession, tenant_id: uuid.UUID) -> Warehouse:
    wh = Warehouse(
        tenant_id=tenant_id,
        name="Main Fulfillment Hub",
        code=f"MFH-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(wh)
    await db.flush()
    # Location tracking is a setting now: create_location refuses to run until the
    # tenant has turned it on, so the fixture turns it on like an owner would.
    await SettingsService(db, tenant_id).set("inventory.track_locations", True, scope="tenant")
    await db.flush()
    return wh


# ═══════════════════════════════════════════════════════════════════════════
# 3.1 Location Hierarchy and Functional Kinds
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_location_hierarchy_and_functional_kinds(db: AsyncSession, tenant_ctx):
    """Create a hierarchy: Zone -> Rack -> Shelf -> Bin, plus functional areas."""
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)

    # 1. Zone
    zone_a = await WarehouseLocationService.create_location(
        db, tid, warehouse_id=wh.id, code="ZONE-A", name="Apparel Zone", kind="zone"
    )
    assert zone_a.code == "ZONE-A"
    assert zone_a.parent_id is None

    # 2. Rack under Zone
    rack_01 = await WarehouseLocationService.create_location(
        db,
        tid,
        warehouse_id=wh.id,
        code="RACK-01",
        name="Rack 1",
        kind="rack",
        parent_id=zone_a.id,
    )
    assert rack_01.parent_id == zone_a.id

    # 3. Shelf under Rack
    shelf_01 = await WarehouseLocationService.create_location(
        db,
        tid,
        warehouse_id=wh.id,
        code="SHELF-01",
        name="Shelf 1",
        kind="shelf",
        parent_id=rack_01.id,
    )

    # 4. Bin under Shelf with capacity
    bin_a1 = await WarehouseLocationService.create_location(
        db,
        tid,
        warehouse_id=wh.id,
        code="BIN-A01-01",
        name="Bin A-01-01",
        kind="bin",
        parent_id=shelf_01.id,
        capacity=50,
    )
    assert bin_a1.capacity == 50

    # 5. Functional areas
    qc_area = await WarehouseLocationService.create_location(
        db, tid, warehouse_id=wh.id, code="AREA-QC", name="Quality Control", kind="qc"
    )
    assert qc_area.kind == "qc"

    # Duplicate code in same warehouse rejected
    with pytest.raises(ConflictError, match="already exists"):
        await WarehouseLocationService.create_location(
            db, tid, warehouse_id=wh.id, code="ZONE-A", name="Duplicate Zone", kind="zone"
        )


# ═══════════════════════════════════════════════════════════════════════════
# 3.2 Putaway and Relocation (D4)
# ═══════════════════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════════════════
# 3.3 Limits and Invariant Enforcement
# ═══════════════════════════════════════════════════════════════════════════
