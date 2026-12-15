"""Apparel resilience: the failure points a real shop hits, pinned.

* Idempotency covers goods receipts / suppliers / inventory writes, not only
  purchase orders and payments (a reload-and-resubmit must replay).
* A zero typed cost is "unknown", never a free price that poisons the
  moving average; a reorder suggestion never fabricates a 0.00 cost.
* Opening-stock warehouse distribution is atomic inside product intake:
  allocations that do not sum to the stock are refused before any write.
* The purchasing list pages read in a fixed number of queries (batched),
  with figures identical to the per-row reads they replaced.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select, text
from sqlalchemy.engine import Engine

from app.core.idempotency import IDEMPOTENT_PATHS, IdempotencyMiddleware, should_guard
from app.core.middleware import RateLimitMiddleware
from app.main import create_app
from app.modules.catalog.service import CatalogService
from app.modules.errors import ValidationError
from app.modules.identity.deps import get_db, get_tenant_ctx
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.purchasing.service import (
    CostCoverage,
    CostService,
    PurchaseService,
    SupplierService,
)
from tests._pos_helpers import _warehouse, ctx_for, entitle_retail_core

D = Decimal
pytestmark = pytest.mark.asyncio


async def test_money_and_stock_writes_are_idempotency_guarded() -> None:
    for prefix in (
        "/api/v1/purchase-orders",
        "/api/v1/supplier-payments",
        "/api/v1/supplier-returns",
        "/api/v1/goods-receipts",
        "/api/v1/suppliers",
        "/api/v1/inventory",
    ):
        assert prefix in IDEMPOTENT_PATHS
    # Posting a partial receipt and moving stock replay under a key; reads never guard.
    assert should_guard("POST", "/api/v1/goods-receipts/abc/post")
    assert should_guard("POST", "/api/v1/inventory/movements")
    assert should_guard("POST", "/api/v1/suppliers")
    assert not should_guard("GET", "/api/v1/goods-receipts/abc")


async def _variant(db, tenant_ctx, price="200.00"):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="تيشيرت", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return product, await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, price=price
    )


async def test_typed_zero_cost_is_unknown_not_free(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, var = await _variant(db, tenant_ctx)
    assert await CostService.set_opening(db, t, var.id, unit_cost=D("0")) is None
    assert await CostService.get(db, t, var.id) is None  # unknown, not 0.0000
    # The real cost typed afterwards still lands (the zero did not lock it).
    assert await CostService.set_opening(db, t, var.id, unit_cost=D("80.00")) == D("80.00")
    assert await CostService.get(db, t, var.id) == D("80.0000")


async def test_cost_coverage_never_prices_from_a_zero_sibling(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    product, var = await _variant(db, tenant_ctx)
    sibling = await CatalogService.add_variant(db, t, product.id, price="200.00")
    wh = await InventoryService.get_default_warehouse(db, t)
    await InventoryService.move(
        db, t, var.id, wh.id, direction="in", quantity=3, reason="opening_stock"
    )
    # Sibling priced at a known zero (free delivery): not evidence for this one.
    await db.execute(
        text(
            "INSERT INTO variant_costs (id, tenant_id, variant_id, avg_cost) "
            "VALUES (:id, :tid, :vid, 0)"
        ),
        {"id": uuid.uuid4(), "tid": t, "vid": sibling.id},
    )
    await db.flush()
    result = await CostCoverage.cover(db, t, apply=False)
    unknown_ids = {str(u["variant_id"]) for u in result["unknown"]}
    assert str(var.id) in unknown_ids


async def test_reorder_suggestion_never_fabricates_a_zero_cost(db, tenant_ctx) -> None:
    from app.modules.inventory.service import ReplenishmentService

    t = tenant_ctx.tenant_id
    supplier = await SupplierService.create(db, t, name=f"مورد {uuid.uuid4().hex[:6]}")
    _product, var = await _variant(db, tenant_ctx)
    wh = await InventoryService.get_default_warehouse(db, t)
    await ReplenishmentService.set_policy(
        db,
        t,
        variant_id=var.id,
        warehouse_id=wh.id,
        min_stock=10,
        max_stock=20,
        preferred_supplier_id=supplier.id,
    )
    suggestions = await ReplenishmentService.generate_suggestions(db, t, warehouse_id=wh.id)
    assert len(suggestions) == 1
    # No cost anywhere in the books: refuse instead of a free 0.00 order.
    with pytest.raises(ValidationError, match="no unit cost"):
        await PurchaseService.create_from_reorder_suggestion(db, t, suggestions[0].id)


async def test_batched_purchasing_reads_match_per_row_and_stay_bounded(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    _product, var = await _variant(db, tenant_ctx)
    suppliers, orders = [], []
    for s in range(6):
        sup = await SupplierService.create(db, t, name=f"مورد {s}-{uuid.uuid4().hex[:4]}")
        suppliers.append(sup)
        for _ in range(2):
            orders.append(
                await PurchaseService.create(
                    db,
                    t,
                    supplier_id=sup.id,
                    receive_now=True,
                    lines=[{"variant_id": str(var.id), "quantity": 2, "unit_cost": "50.00"}],
                )
            )
    await db.flush()

    counter = {"n": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        counter["n"] += 1

    event.listen(Engine, "before_cursor_execute", _count)
    try:
        statements = await SupplierService.statements_for(db, t, [s.id for s in suppliers])
        supplier_queries = counter["n"]
        counter["n"] = 0
        enrichment = await PurchaseService.enrichment_for(db, t, orders)
        order_queries = counter["n"]
    finally:
        event.remove(Engine, "before_cursor_execute", _count)

    # Fixed query counts, independent of page size (was ~11/supplier, ~5/order).
    assert supplier_queries <= 8, supplier_queries
    assert order_queries <= 5, order_queries
    for sup in suppliers:
        single = await SupplierService.statement(db, t, sup.id)
        assert statements[sup.id] == single
    for order in orders:
        assert enrichment[order.id]["received_value"] == D("100.00")
        assert enrichment[order.id]["paid"] == D("0.00")
        assert len(enrichment[order.id]["lines"]) == 1


# ---------------------------------------------------------- atomic intake ----


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    await entitle_retail_core(db, tenant_ctx.tenant_id)


def _app(ctx):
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


async def _intake(ctx, body):
    async with AsyncClient(transport=ASGITransport(app=_app(ctx)), base_url="http://t") as c:
        return await c.post("/api/v1/products/intake", json=body)


async def test_intake_distribution_is_atomic_across_warehouses(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    owner = await ctx_for(db, tenant_ctx, "owner")
    shop = await _warehouse(db, tenant_ctx)
    store = Warehouse(tenant_id=t, name="المخزن", code=f"WH-{uuid.uuid4().hex[:6]}", is_active=True)
    db.add(store)
    await db.flush()
    body = {
        "title": "قميص",
        "slug": f"s-{uuid.uuid4().hex[:10]}",
        "warehouse_id": str(shop.id),
        "variants": [
            {
                "sku": f"A-{uuid.uuid4().hex[:8]}",
                "price": "300.00",
                "option_values": {"color": "أبيض", "size": "M"},
                "stock": 40,
                "unit_cost": "0",
                "stock_allocations": [
                    {"warehouse_id": str(shop.id), "quantity": 10},
                    {"warehouse_id": str(store.id), "quantity": 30},
                ],
            }
        ],
    }
    r = await _intake(owner, body)
    assert r.status_code == 201, r.text
    variant_id = uuid.UUID(r.json()["variants"][0]["id"])
    balances = dict(
        (
            await db.execute(
                text(
                    "SELECT warehouse_id, on_hand FROM inventory_balances "
                    "WHERE tenant_id = :tid AND variant_id = :vid"
                ),
                {"tid": t, "vid": variant_id},
            )
        ).all()
    )
    assert balances[shop.id] == 10 and balances[store.id] == 30
    # Typed zero cost stayed unknown instead of pricing the variant as free.
    assert await CostService.get(db, t, variant_id) is None


async def test_intake_distribution_that_does_not_add_up_writes_nothing(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    owner = await ctx_for(db, tenant_ctx, "owner")
    shop = await _warehouse(db, tenant_ctx)
    slug = f"s-{uuid.uuid4().hex[:10]}"
    body = {
        "title": "قميص",
        "slug": slug,
        "warehouse_id": str(shop.id),
        "variants": [
            {
                "sku": f"A-{uuid.uuid4().hex[:8]}",
                "price": "300.00",
                "option_values": {"color": "أبيض", "size": "M"},
                "stock": 40,
                "stock_allocations": [{"warehouse_id": str(shop.id), "quantity": 60}],
            }
        ],
    }
    r = await _intake(owner, body)
    assert r.status_code == 400, r.text
    from app.modules.catalog.models import Product

    found = (
        await db.execute(select(Product.id).where(Product.tenant_id == t, Product.slug == slug))
    ).first()
    assert found is None  # refused before any write: no half-created product
