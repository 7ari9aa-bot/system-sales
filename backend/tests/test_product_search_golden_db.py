"""Golden-set cases against the REAL services on Postgres.

Seeds tenant A from the golden file plus tenant B as the isolation canary
(same title/SKU/barcode shapes + a unique canary product), then drives
CatalogService.search_products, StockViewService.list_stock,
PostgresSearch (global search) and CatalogService.resolve_identifier.
Requires the DB fixtures; under REQUIRE_DB=1 a skip here is a failure
(conftest guard), so this file is never silently green.
"""

from __future__ import annotations

import uuid

import pytest

from tests.golden.product_search_harness import load_golden

GOLDEN = load_golden()


async def _seed(db, tenant_id, tenant_key: str) -> dict[str, uuid.UUID]:
    from app.modules.catalog.models import ProductIdentifier
    from app.modules.catalog.service import CatalogService

    product_ids: dict[str, uuid.UUID] = {}
    for product in GOLDEN["seed"]["products"]:
        if product["tenant"] != tenant_key:
            continue
        row = await CatalogService.create_product(
            db,
            tenant_id,
            title=product["title"],
            slug=f"{product['slug']}-{uuid.uuid4().hex[:8]}",
            description=product.get("description"),
            season=product.get("season"),
            material=product.get("material"),
        )
        if product["status"] != "draft":
            row = await CatalogService.update_product(
                db, tenant_id, row.id, status=product["status"]
            )
        product_ids[product["key"]] = row.id
        for variant in product["variants"]:
            v = await CatalogService.add_variant(
                db,
                tenant_id,
                row.id,
                sku=variant["sku"],
                title=variant.get("title"),
                option_values=variant.get("option_values") or None,
                price=str(variant["price"]),
            )
            product_ids[variant["key"]] = v.id
            if variant.get("barcode"):
                db.add(
                    ProductIdentifier(
                        tenant_id=tenant_id,
                        variant_id=v.id,
                        type="barcode",
                        value=variant["barcode"],
                    )
                )
    await db.flush()
    return product_ids


def _keys(ids: dict[str, uuid.UUID], found_ids) -> set[str]:
    reverse = {str(v): k for k, v in ids.items()}
    return {reverse[str(i)] for i in found_ids if str(i) in reverse}


@pytest.mark.asyncio
async def test_golden_catalog_and_global_search(db, tenant_ctx, make_tenant):
    from app.core.search import get_search
    from app.modules.catalog.service import CatalogService

    ids_a = await _seed(db, tenant_ctx.tenant_id, "a")
    tenant_b = await make_tenant(slug=f"canary-{uuid.uuid4().hex[:8]}", name="Canary")
    await _seed(db, tenant_b.id, "b")

    # matched-variant: beige M exists, grey L must not cross variants.
    rows, _ = await CatalogService.search_products(db, tenant_ctx.tenant_id, q="بيج M")
    assert _keys(ids_a, [r.id for r in rows]) == {"shirt-linen", "hoodie"}
    # Arabic fold + broken plural through the real regex SQL.
    rows, _ = await CatalogService.search_products(db, tenant_ctx.tenant_id, q="قمصان")
    assert _keys(ids_a, [r.id for r in rows]) == {"shirt-linen"}
    # Tenant canary: B's unique product/SKU never surfaces for A.
    rows, _ = await CatalogService.search_products(db, tenant_ctx.tenant_id, q="كناري")
    assert rows == []
    rows, _ = await CatalogService.search_products(db, tenant_ctx.tenant_id, q="CANARY-B-001")
    assert rows == []
    # Season/material filters are exact-label.
    rows, _ = await CatalogService.search_products(db, tenant_ctx.tenant_id, season=" ss26 ")
    assert _keys(ids_a, [r.id for r in rows]) == {
        "shirt-linen", "pants-jeans", "tshirt", "skirt",
    }
    # Global search is active-only and tenant-scoped.
    hits = await get_search().search(
        db, tenant_ctx.tenant_id, "قميص", entity_types=["product"]
    )
    assert _keys(ids_a, [h.entity_id for h in hits]) == {"shirt-linen"}


@pytest.mark.asyncio
async def test_golden_stock_and_scan(db, tenant_ctx, make_tenant):
    from app.modules.catalog.service import CatalogService
    from app.modules.pos.stock_view import StockViewService

    ids_a = await _seed(db, tenant_ctx.tenant_id, "a")
    tenant_b = await make_tenant(slug=f"canary-{uuid.uuid4().hex[:8]}", name="Canary")
    await _seed(db, tenant_b.id, "b")

    rows = await StockViewService.list_stock(
        db, tenant_ctx.tenant_id, color="بيج", size="M"
    )
    assert _keys(ids_a, [r["variant_id"] for r in rows]) == {
        "shirt-beige-m", "hoodie-beige-m",
    }
    rows = await StockViewService.list_stock(
        db, tenant_ctx.tenant_id, color="رمادي", size="L"
    )
    assert rows == []
    # Exact identifier resolve: A's barcode resolves, B's canary does not.
    variant = await CatalogService.resolve_identifier(
        db, tenant_ctx.tenant_id, "barcode", "6221001000017"
    )
    assert variant is not None and variant.id == ids_a["shirt-beige-m"]
    assert (
        await CatalogService.resolve_identifier(
            db, tenant_ctx.tenant_id, "barcode", "6229999999999"
        )
        is None
    )
