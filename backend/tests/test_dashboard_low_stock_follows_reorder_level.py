"""The reorder level the owner types on the phone is what the dashboard counts.

The snapshot on the dashboard ("مقاسات قاربت على النفاد") links straight to the inventory screen,
so the number there and the badges behind that link have to be the same number. They were not:
the metric counted `inventory_balances` rows against one fixed threshold, which meant
  * a variant was counted once PER WAREHOUSE (two warehouses holding one piece each read as two
    low sizes for one size run), and
  * the level saved with the product was ignored entirely (a size with 8 left and a level of 10
    is low on the screen and "healthy" on the dashboard).

These tests pin the dashboard to the screen's own aggregate, and pin the intake path that writes
the level in the first place: a product entered on the phone with a threshold of 2 and one piece
left must move the dashboard's low count by one.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.idempotency import IdempotencyMiddleware
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.analytics.services.metrics import stock_health
from app.modules.catalog.service import CatalogService
from app.modules.identity.deps import get_db, get_tenant_ctx
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.inventory.stock_view import StockLevelService
from app.modules.pos.stock_view import StockViewService
from tests._pos_helpers import ctx_for, entitle_retail_core
from tests.test_pos_returns import _warehouse

pytestmark = pytest.mark.asyncio


async def _variant_with(db, tenant_ctx, *, stock, level, warehouse=None):
    warehouse = warehouse or await _warehouse(db, tenant_ctx)
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="قميص", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, sku=f"S-{uuid.uuid4().hex[:8]}", price="100.00"
    )
    if stock:
        await InventoryService.move(
            db, tenant_ctx.tenant_id, variant.id, warehouse.id,
            direction="in", quantity=stock, reason="purchase",
        )  # fmt: skip
    if level is not None:
        await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, level)
    return product, variant, warehouse


async def test_the_products_own_level_drives_the_dashboard(db, tenant_ctx):
    """Eight pieces left with a level of ten is low — the fixed threshold of two said healthy."""
    await _variant_with(db, tenant_ctx, stock=8, level=10)

    health = await stock_health(db, tenant_ctx.tenant_id)
    assert health["low_stock_count"] == 1
    assert health["out_of_stock_count"] == 0


async def test_a_level_of_zero_is_a_decision_to_stay_quiet(db, tenant_ctx):
    """An explicit 0 means "do not alert me", even with one piece on the shelf."""
    await _variant_with(db, tenant_ctx, stock=1, level=0)

    health = await stock_health(db, tenant_ctx.tenant_id)
    assert health["low_stock_count"] == 0


async def test_a_variant_nobody_configured_falls_back_to_the_shop_default(db, tenant_ctx):
    """No stored level is not the same as a stored 0: it takes the default and still alerts."""
    await _variant_with(db, tenant_ctx, stock=2, level=None)

    health = await stock_health(db, tenant_ctx.tenant_id, low_stock_threshold=2)
    assert health["low_stock_count"] == 1
    assert health["low_stock_threshold"] == 2


async def test_two_warehouses_are_one_size_not_two(db, tenant_ctx):
    """The dashboard used to count balance rows; one size run in two warehouses read as two."""
    first = await _warehouse(db, tenant_ctx)
    second = Warehouse(
        tenant_id=tenant_ctx.tenant_id, name="مخزن ٢", code=f"W{uuid.uuid4().hex[:5]}"
    )
    db.add(second)
    await db.flush()

    _p, variant, _w = await _variant_with(db, tenant_ctx, stock=1, level=0, warehouse=first)
    await InventoryService.move(
        db, tenant_ctx.tenant_id, variant.id, second.id,
        direction="in", quantity=1, reason="purchase",
    )  # fmt: skip
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 5)

    health = await stock_health(db, tenant_ctx.tenant_id)
    assert health["low_stock_count"] == 1


async def test_the_dashboard_number_is_the_screens_number(db, tenant_ctx):
    """No drift: same shop, same pieces, the two reads must agree on every band."""
    await _variant_with(db, tenant_ctx, stock=0, level=5)  # out
    await _variant_with(db, tenant_ctx, stock=1, level=2)  # low by its own level
    await _variant_with(db, tenant_ctx, stock=9, level=10)  # low by its own level
    await _variant_with(db, tenant_ctx, stock=40, level=2)  # healthy
    await _variant_with(db, tenant_ctx, stock=3, level=0)  # quiet on purpose

    health = await stock_health(db, tenant_ctx.tenant_id, low_stock_threshold=2)
    summary = await StockViewService.summary(db, tenant_ctx.tenant_id, default_reorder_level=2)
    assert health["out_of_stock_count"] == summary["out"] == 1
    assert health["low_stock_count"] == summary["low"] == 2
    assert health["healthy_count"] == summary["variants"] - summary["low"] - summary["out"] == 2


def _app(ctx):
    """The real router with the test's session and tenant, minus the request-level middleware."""
    app = create_app()
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session():
        yield ctx.session

    app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    app.dependency_overrides[get_db] = _session
    return app


async def test_the_phone_intake_moves_the_dashboard_count(db, tenant_ctx):
    """The whole path the owner walks: type a threshold on the phone, save, read the dashboard."""
    owner = await ctx_for(db, tenant_ctx, "owner")
    await entitle_retail_core(db, tenant_ctx.tenant_id)
    warehouse = await _warehouse(db, tenant_ctx)
    body = {
        "title": "قميص كتان",
        "slug": f"intake-{uuid.uuid4().hex[:10]}",
        "warehouse_id": str(warehouse.id),
        "variants": [
            {
                "sku": f"IN-{uuid.uuid4().hex[:6]}",
                "price": "450.00",
                "stock": 1,
                "reorder_level": 2,
                "auto_barcode": True,
                "option_values": {"color": "أسود", "size": "M"},
            }
        ],
    }
    async with AsyncClient(transport=ASGITransport(app=_app(owner)), base_url="http://t") as c:
        response = await c.post("/api/v1/products/intake", json=body)
    assert response.status_code == 201, response.text

    health = await stock_health(db, tenant_ctx.tenant_id)
    assert health["low_stock_count"] >= 1, (
        "a product entered on the phone with a threshold of 2 and one piece left must be low"
    )
