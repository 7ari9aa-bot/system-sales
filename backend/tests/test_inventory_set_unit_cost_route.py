"""A shop that already has the product must be able to say what it paid for it.

The product form only states a cost while the product is being created, so a shop whose
product arrived by intake or opening balance sat with ``avg_cost = NULL`` for ever: its
stock was valued as free and its sales fell out of the margin. This route records the one
cost the owner states, and refuses to pass it off as a change when the books already
computed a different one.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.modules.purchasing.models  # noqa: F401
from app.modules.catalog.service import CatalogService
from app.modules.identity.deps import TenantContext
from app.modules.inventory.models import InventoryBalance, Warehouse
from app.modules.inventory.router import SetUnitCostRequest, set_unit_cost
from app.modules.inventory.service import ValuationService
from app.modules.purchasing.models import VariantCost
from app.modules.purchasing.service import CostService


def _ctx(db, tenant_ctx) -> TenantContext:
    return TenantContext(
        session=db,
        user=tenant_ctx.user,
        tenant_id=tenant_ctx.tenant_id,
        role_code="owner",
        permission_codes={"inventory:read", "inventory:write"},
    )


async def _stocked(db: AsyncSession, tenant_id: uuid.UUID, *, qty: int, cost: str | None):
    wh = Warehouse(
        tenant_id=tenant_id, name="Cost WH", code=f"CST-{uuid.uuid4().hex[:6].upper()}"
    )
    db.add(wh)
    await db.flush()
    prod = await CatalogService.create_product(
        db, tenant_id, title="Typed Cost", slug=f"tc-{uuid.uuid4().hex[:8]}"
    )
    var = await CatalogService.add_variant(db, tenant_id, prod.id, price="100.00")
    db.add(
        InventoryBalance(tenant_id=tenant_id, warehouse_id=wh.id, variant_id=var.id, on_hand=qty)
    )
    if cost is not None:
        db.add(
            VariantCost(tenant_id=tenant_id, variant_id=var.id, avg_cost=Decimal(cost))
        )
    await db.flush()
    return var


@pytest.mark.asyncio
async def test_a_typed_cost_prices_stock_that_had_none(db: AsyncSession, tenant_ctx):
    """Three units with no cost: 0.00 and «3 unpriced» before, 120.00 and nothing
    unpriced after the owner says he paid 40.00 each."""
    tid = tenant_ctx.tenant_id
    var = await _stocked(db, tid, qty=3, cost=None)
    ctx = _ctx(db, tenant_ctx)

    before = await ValuationService.calculate_valuation(db, tid, variant_id=var.id)
    assert before["unpriced_quantity"] == 3
    assert before["total_valuation"] == Decimal("0.0000")

    req = SetUnitCostRequest(variant_id=var.id, unit_cost=Decimal("40.00"))
    out = await set_unit_cost(req, ctx)

    assert out["changed"] is True
    assert Decimal(out["unit_cost"]) == Decimal("40.00")

    after = await ValuationService.calculate_valuation(db, tid, variant_id=var.id)
    assert after["unpriced_quantity"] == 0
    assert after["total_valuation"] == Decimal("120.0000")


@pytest.mark.asyncio
async def test_a_cost_the_books_computed_is_never_overwritten(db: AsyncSession, tenant_ctx):
    """A variant the receipts already price at 55.00 keeps 55.00, and the answer says
    55.00 instead of echoing back the 40.00 that was asked for."""
    tid = tenant_ctx.tenant_id
    var = await _stocked(db, tid, qty=2, cost="55.00")
    ctx = _ctx(db, tenant_ctx)

    req = SetUnitCostRequest(variant_id=var.id, unit_cost=Decimal("40.00"))
    out = await set_unit_cost(req, ctx)

    assert out["changed"] is False
    assert Decimal(out["unit_cost"]) == Decimal("55.00")
    assert await CostService.get(db, tid, var.id) == Decimal("55.00")
