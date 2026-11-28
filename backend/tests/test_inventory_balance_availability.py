"""A balance row must answer "what can I sell", not "what is on the shelf".

The model defines availability as `on_hand - quarantined - reserved` and says so
explicitly: "Every reader of availability must subtract `quarantined`." The route
returned on_hand and reserved only, so a client that trusted the payload counted
units held for inspection as sellable stock. This pins the arithmetic to the
response instead of to each caller's memory.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.catalog.service import CatalogService
from app.applications.apparel.modules.inventory.models import InventoryBalance, Warehouse
from tests.test_inventory_gates import _app_for

pytestmark = pytest.mark.asyncio


async def test_balances_report_the_sellable_quantity(db: AsyncSession, tenant_ctx) -> None:
    warehouse = Warehouse(
        tenant_id=tenant_ctx.tenant_id,
        name="Shelf WH",
        code=f"SW-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="Shelf Product", slug=f"s-{uuid.uuid4().hex[:10]}"
    )
    variant = await CatalogService.add_variant(db, tenant_ctx.tenant_id, product.id, price="10.00")

    db.add(
        InventoryBalance(
            tenant_id=tenant_ctx.tenant_id,
            variant_id=variant.id,
            warehouse_id=warehouse.id,
            on_hand=10,
            reserved=2,
            quarantined=3,
        )
    )
    await db.commit()

    app = _app_for(db, tenant_ctx.tenant_id, permissions={"inventory:read"})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/inventory/balances")

    assert response.status_code == 200
    row = next(r for r in response.json() if r["variant_id"] == str(variant.id))
    assert row["on_hand"] == 10
    assert row["reserved"] == 2
    assert row["quarantined"] == 3
    assert row["sellable"] == 7
    assert row["available"] == 5
