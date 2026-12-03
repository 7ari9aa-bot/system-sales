"""Every stocked variant must carry a cost it can defend.

Stock that arrived by intake, opening balance or adjustment never went through a receipt,
so it had no moving average and the profit report treated it as free — a 93% margin that
never happened. The coverage path prices each variant from the strongest evidence in the
books and names whatever it cannot price instead of valuing it at zero.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.purchasing.models  # noqa: F401
from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.purchasing.models import VariantCost
from app.modules.purchasing.service import CostCoverage, CostService


async def _warehouse(db: AsyncSession, tenant_id: uuid.UUID) -> Warehouse:
    wh = Warehouse(
        tenant_id=tenant_id, name="Coverage WH", code=f"COV-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(wh)
    await db.flush()
    return wh


async def _product(db: AsyncSession, tenant_id: uuid.UUID, title: str = "Coverage Tee"):
    prod = await CatalogService.create_product(
        db, tenant_id, title=title, slug=f"cov-{uuid.uuid4().hex[:8]}"
    )
    return prod


async def _stocked_variant(db, tenant_id, wh, prod, qty: int, price: str = "100.00"):
    var = await CatalogService.add_variant(db, tenant_id, prod.id, price=price)
    db.add(
        InventoryBalance(
            tenant_id=tenant_id, warehouse_id=wh.id, variant_id=var.id, on_hand=qty
        )
    )
    await db.flush()
    return var


async def _bare_variant(db, tenant_id, prod, price: str = "100.00"):
    """A variant with no stock of its own: the purchase below is what puts units on the shelf."""
    var = await CatalogService.add_variant(db, tenant_id, prod.id, price=price)
    await db.flush()
    return var


async def _received_line(db, tenant_id, var, *, qty: int, unit_cost: str) -> None:
    """A purchase that really arrived at that price, with the cost row removed.

    The price lives on the purchase line; the moving average lives in ``variant_costs``,
    which did not exist for stock received before the table did. Deleting the cost row
    reproduces exactly that legacy state: the books know the price, the cost table does
    not.
    """
    from app.modules.purchasing.service import PurchaseService, SupplierService

    supplier = await SupplierService.create(
        db, tenant_id, name=f"مورد {uuid.uuid4().hex[:6]}"
    )
    await PurchaseService.create(
        db,
        tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": qty, "unit_cost": unit_cost}],
        receive_now=True,
    )
    await db.execute(
        text("DELETE FROM variant_costs WHERE tenant_id = :tid AND variant_id = :vid"),
        {"tid": str(tenant_id), "vid": str(var.id)},
    )
    await db.flush()


@pytest.mark.asyncio
async def test_a_variant_without_a_cost_is_priced_from_the_price_it_was_bought_at(
    db: AsyncSession, tenant_ctx
):
    tid = tenant_ctx.tenant_id
    prod = await _product(db, tid)
    var = await _bare_variant(db, tid, prod)
    await _received_line(db, tid, var, qty=12, unit_cost="42.50")

    report = await CostCoverage.cover(db, tid)

    assert report["variants_priced"] == 1
    assert report["units_priced"] == 12
    assert report["priced"][0]["source"] == "last_purchase"
    assert await CostService.get(db, tid, var.id) == Decimal("42.50")
    assert report["units_unknown"] == 0


@pytest.mark.asyncio
async def test_a_size_with_no_purchase_of_its_own_takes_its_siblings_cost(
    db: AsyncSession, tenant_ctx
):
    """A shop prices a product, not a size: the other sizes say what this one costs."""
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)
    prod = await _product(db, tid)
    known = await _stocked_variant(db, tid, wh, prod, 5)
    db.add(VariantCost(tenant_id=tid, variant_id=known.id, avg_cost=Decimal("30.00")))
    await db.flush()
    unknown = await _stocked_variant(db, tid, wh, prod, 7)

    report = await CostCoverage.cover(db, tid)

    assert report["variants_priced"] == 1
    assert report["priced"][0]["variant_id"] == unknown.id
    assert report["priced"][0]["source"] == "sibling_variant"
    assert await CostService.get(db, tid, unknown.id) == Decimal("30.00")


@pytest.mark.asyncio
async def test_a_variant_with_no_evidence_is_named_not_valued_at_zero(
    db: AsyncSession, tenant_ctx
):
    tid = tenant_ctx.tenant_id
    wh = await _warehouse(db, tid)
    prod = await _product(db, tid)
    var = await _stocked_variant(db, tid, wh, prod, 9)

    report = await CostCoverage.cover(db, tid)

    assert report["variants_priced"] == 0
    assert report["units_unknown"] == 9
    assert report["unknown"][0]["variant_id"] == var.id
    assert await CostService.get(db, tid, var.id) is None


@pytest.mark.asyncio
async def test_coverage_never_overwrites_a_cost_the_shop_already_has(
    db: AsyncSession, tenant_ctx
):
    tid = tenant_ctx.tenant_id
    prod = await _product(db, tid)
    var = await _bare_variant(db, tid, prod)
    await _received_line(db, tid, var, qty=4, unit_cost="99.00")
    db.add(VariantCost(tenant_id=tid, variant_id=var.id, avg_cost=Decimal("11.00")))
    await db.flush()

    report = await CostCoverage.cover(db, tid)

    assert report["variants_priced"] == 0
    assert await CostService.get(db, tid, var.id) == Decimal("11.00")


@pytest.mark.asyncio
async def test_a_dry_run_reports_without_writing(db: AsyncSession, tenant_ctx):
    tid = tenant_ctx.tenant_id
    prod = await _product(db, tid)
    var = await _bare_variant(db, tid, prod)
    await _received_line(db, tid, var, qty=3, unit_cost="20.00")

    report = await CostCoverage.cover(db, tid, apply=False)

    assert report["variants_priced"] == 1
    assert report["applied"] is False
    assert await CostService.get(db, tid, var.id) is None
