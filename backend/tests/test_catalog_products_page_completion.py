"""Products-page completion (HAMED model 2026-12-24): bulk edits with preview,
duplicate to draft, filtered export, taxonomy rename/merge/guarded delete.

The page is definition-only: none of these paths may create stock, and the
export carries no quantities.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.modules.catalog.service import CatalogService
from app.modules.catalog.services.products_page import bulk_price
from app.modules.errors import ValidationError
from tests._pos_helpers import ctx_for, entitle_retail_core
from tests.test_catalog_product_intake import _call

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def test_bulk_price_rules_are_pure_and_bounded():
    assert bulk_price(Decimal("450"), "percent", Decimal("10")) == Decimal("495.00")
    assert bulk_price(Decimal("450"), "percent", Decimal("-10")) == Decimal("405.00")
    assert bulk_price(Decimal("450"), "fixed", Decimal("300")) == Decimal("300.00")
    assert bulk_price(Decimal("452"), "round", None) == Decimal("450.00")
    assert bulk_price(Decimal("453"), "round", None) == Decimal("455.00")
    assert bulk_price(Decimal("2"), "round", None) == Decimal("5.00")
    with pytest.raises(ValidationError):
        bulk_price(Decimal("450"), "percent", Decimal("-100"))
    with pytest.raises(ValidationError):
        bulk_price(Decimal("450"), "fixed", Decimal("0"))


async def _product(db, tenant_ctx, title, price="450.00", **fields):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title=title, slug=f"p-{uuid.uuid4().hex[:10]}", **fields
    )
    await CatalogService.update_product(db, tenant_ctx.tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db,
        tenant_ctx.tenant_id,
        product.id,
        sku=f"SKU-{uuid.uuid4().hex[:6].upper()}-0101",
        price=Decimal(price),
        option_values={"color": "أسود", "size": "M"},
    )
    return product, variant


async def test_bulk_price_preview_then_apply_with_one_audit_row(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    one, v1 = await _product(db, tenant_ctx, "هودي", "450.00")
    two, v2 = await _product(db, tenant_ctx, "تيشيرت", "200.00")

    preview = await _call(
        owner,
        "POST",
        "/api/v1/products/bulk-price/preview",
        {"product_ids": [str(one.id), str(two.id)], "operation": "percent", "value": "10"},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["changed_variants"] == 2
    by_title = {p["title"]: p for p in body["products"]}
    assert by_title["هودي"]["before_min"] == "450.00"
    assert by_title["هودي"]["after_min"] == "495.00"

    applied = await _call(
        owner,
        "POST",
        "/api/v1/products/bulk",
        {
            "product_ids": [str(one.id), str(two.id)],
            "action": "price",
            "operation": "percent",
            "value": "10",
        },
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["changed"] == 2
    await db.refresh(v1)
    await db.refresh(v2)
    assert Decimal(str(v1.price)) == Decimal("495.00")
    assert Decimal(str(v2.price)) == Decimal("220.00")

    audits = (
        await db.execute(
            sa.text(
                "SELECT count(*) FROM audit_logs WHERE tenant_id = :t "
                "AND action = 'catalog.products_bulk'"
            ),
            {"t": str(tenant_ctx.tenant_id)},
        )
    ).scalar_one()
    assert audits == 1  # one entry for the batch, never one per product


async def test_bulk_refuses_a_foreign_id_for_the_whole_batch(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    one, _ = await _product(db, tenant_ctx, "هودي")
    res = await _call(
        owner,
        "POST",
        "/api/v1/products/bulk",
        {"product_ids": [str(one.id), str(uuid.uuid4())], "action": "archive"},
    )
    assert res.status_code == 404, res.text
    await db.refresh(one)
    assert one.status == "active"  # nothing half-applied


async def test_bulk_category_season_archive_and_restore(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    category = await CatalogService.create_category(db, tenant_ctx.tenant_id, name="رجالي")
    one, _ = await _product(db, tenant_ctx, "هودي")
    ids = [str(one.id)]

    for body in (
        {"product_ids": ids, "action": "category", "category_id": str(category.id)},
        {"product_ids": ids, "action": "season", "season": "شتاء 26"},
        {"product_ids": ids, "action": "archive"},
    ):
        res = await _call(owner, "POST", "/api/v1/products/bulk", body)
        assert res.status_code == 200, res.text
    await db.refresh(one)
    assert one.category_id == category.id
    assert one.season == "شتاء 26"
    assert one.status == "archived"

    res = await _call(
        owner, "POST", "/api/v1/products/bulk", {"product_ids": ids, "action": "restore"}
    )
    assert res.status_code == 200, res.text
    await db.refresh(one)
    assert one.status == "active"


async def test_duplicate_makes_a_draft_with_fresh_codes_and_no_stock(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    source, variant = await _product(db, tenant_ctx, "هودي قطن", "450.00", season="شتاء 26")
    await CatalogService.add_identifier(
        db, tenant_ctx.tenant_id, variant.id, "barcode", "6221000000000"
    )

    res = await _call(owner, "POST", f"/api/v1/products/{source.id}/duplicate", {})
    assert res.status_code == 201, res.text
    copy_id = uuid.UUID(res.json()["id"])
    assert res.json()["status"] == "draft"

    copy = await CatalogService.get_product(db, tenant_ctx.tenant_id, copy_id)
    assert copy.season == "شتاء 26"
    copies = await CatalogService.list_variants(db, tenant_ctx.tenant_id, copy_id)
    assert len(copies) == 1
    assert copies[0].sku != variant.sku
    assert Decimal(str(copies[0].price)) == Decimal("450.00")
    codes = await CatalogService.list_identifiers(db, tenant_ctx.tenant_id, copies[0].id)
    assert codes and all(c.value != "6221000000000" for c in codes)
    stock = (
        await db.execute(
            sa.text(
                "SELECT count(*) FROM inventory_balances WHERE tenant_id = :t AND variant_id = :v"
            ),
            {"t": str(tenant_ctx.tenant_id), "v": str(copies[0].id)},
        )
    ).scalar_one()
    assert stock == 0


async def test_export_matches_filters_and_carries_no_quantities(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    await _product(db, tenant_ctx, "هودي قطن", "450.00")
    await _product(db, tenant_ctx, "فستان سواريه", "1450.00")

    res = await _call(owner, "GET", "/api/v1/products/export?format=csv&scope=variant&q=هودي")
    assert res.status_code == 200, res.text
    text = res.content.decode("utf-8-sig")
    assert "هودي قطن" in text
    assert "فستان" not in text
    assert "كمية" not in text and "رصيد" not in text

    price_list = await _call(owner, "GET", "/api/v1/products/export?format=price_list")
    assert price_list.status_code == 200, price_list.text
    assert "قائمة الأسعار" in price_list.text
    assert "هودي قطن" in price_list.text and "فستان سواريه" in price_list.text


async def test_taxonomy_rename_merge_and_guarded_delete(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    typo = await CatalogService.create_category(db, tenant_ctx.tenant_id, name="ملابس رجالى")
    right = await CatalogService.create_category(db, tenant_ctx.tenant_id, name="ملابس رجالي")
    empty = await CatalogService.create_brand(db, tenant_ctx.tenant_id, name="علامة فاضية")
    product, _ = await _product(db, tenant_ctx, "هودي")
    await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, category_id=typo.id, season="شتاء 26"
    )

    overview = await _call(owner, "GET", "/api/v1/taxonomy/overview")
    assert overview.status_code == 200, overview.text
    cats = {c["name"]: c for c in overview.json()["categories"]}
    assert cats["ملابس رجالى"]["products"] == 1

    refused = await _call(owner, "DELETE", f"/api/v1/categories/{typo.id}")
    assert refused.status_code == 409, refused.text

    merged = await _call(
        owner, "POST", f"/api/v1/categories/{typo.id}/merge", {"target_id": str(right.id)}
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["products_moved"] == 1
    await db.refresh(product)
    assert product.category_id == right.id

    renamed = await _call(
        owner, "PATCH", f"/api/v1/categories/{right.id}", {"name": "رجالي — شتاء"}
    )
    assert renamed.status_code == 200, renamed.text

    deleted = await _call(owner, "DELETE", f"/api/v1/brands/{empty.id}")
    assert deleted.status_code == 200, deleted.text


async def test_season_rename_refiles_products(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    created = await _call(owner, "POST", "/api/v1/apparel/seasons", {"name": "شتاء 26"})
    assert created.status_code == 201, created.text
    season_id = created.json()["id"]
    product, _ = await _product(db, tenant_ctx, "هودي")
    await CatalogService.update_product(db, tenant_ctx.tenant_id, product.id, season="شتاء 26")

    renamed = await _call(owner, "PATCH", f"/api/v1/seasons/{season_id}", {"name": "شتاء 2026"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["products_moved"] == 1
    await db.refresh(product)
    assert product.season == "شتاء 2026"

    refused = await _call(owner, "DELETE", f"/api/v1/seasons/{season_id}")
    assert refused.status_code == 409, refused.text


async def test_price_sort_orders_by_cheapest_variant(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    await _product(db, tenant_ctx, "غالي", "900.00")
    await _product(db, tenant_ctx, "رخيص", "100.00")
    res = await _call(owner, "GET", "/api/v1/products/page?sort=price&status=active")
    assert res.status_code == 200, res.text
    titles = [item["title"] for item in res.json()["items"]]
    assert titles.index("رخيص") < titles.index("غالي")


async def test_write_paths_refuse_a_member_without_products_write(db, tenant_ctx):
    staff = await ctx_for(db, tenant_ctx, "staff")
    product, _ = await _product(db, tenant_ctx, "هودي")
    for method, path, body in (
        ("POST", "/api/v1/products/bulk", {"product_ids": [str(product.id)], "action": "archive"}),
        ("POST", f"/api/v1/products/{product.id}/duplicate", {}),
        ("GET", "/api/v1/products/export", None),
        ("DELETE", f"/api/v1/categories/{uuid.uuid4()}", None),
    ):
        res = await _call(staff, method, path, body)
        assert res.status_code == 403, (method, path, res.text)


async def test_loose_season_merges_into_a_managed_one(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    created = await _call(owner, "POST", "/api/v1/apparel/seasons", {"name": "صيف 26"})
    assert created.status_code == 201, created.text
    product, _ = await _product(db, tenant_ctx, "تيشيرت")
    await CatalogService.update_product(db, tenant_ctx.tenant_id, product.id, season="summer26")

    res = await _call(
        owner,
        "POST",
        "/api/v1/seasons/merge-name",
        {"source_name": "summer26", "target_id": created.json()["id"]},
    )
    assert res.status_code == 200, res.text
    assert res.json()["products_moved"] == 1
    await db.refresh(product)
    assert product.season == "صيف 26"


async def test_category_cannot_merge_into_its_own_subcategory(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    parent = await CatalogService.create_category(db, tenant_ctx.tenant_id, name="ملابس")
    child = await CatalogService.create_category(
        db, tenant_ctx.tenant_id, name="رجالي", parent_id=parent.id
    )
    res = await _call(
        owner, "POST", f"/api/v1/categories/{parent.id}/merge", {"target_id": str(child.id)}
    )
    assert res.status_code in (400, 422), res.text
