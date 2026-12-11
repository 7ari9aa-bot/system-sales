"""صفحة المنتجات: البحث والفلترة والترتيب والعدّ على السيرفر، مش على أول 500 في المتصفح."""

from __future__ import annotations

import uuid

import pytest

from app.modules.catalog.service import CatalogService
from tests._pos_helpers import ctx_for, entitle_retail_core
from tests.test_catalog_product_intake import _call

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    """Every case here hits a real router, and the router is gated on the subscription."""
    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def _seed(db, tenant_ctx, count=12):
    t = tenant_ctx.tenant_id
    made = []
    for i in range(count):
        product = await CatalogService.create_product(
            db, t, title=f"تيشيرت {i:02d}", slug=f"tee-{uuid.uuid4().hex[:8]}"
        )
        await CatalogService.update_product(db, t, product.id, status="active")
        variant = await CatalogService.add_variant(
            db, t, product.id, sku=f"PAGE-{uuid.uuid4().hex[:6]}", price=100 + i
        )
        made.append((product, variant))
    return made


async def test_a_page_carries_its_rows_and_the_total(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    await _seed(db, tenant_ctx, 12)

    first = await _call(owner, "GET", "/api/v1/products/page?limit=5&offset=0")
    assert first.status_code == 200, first.text
    body = first.json()
    assert len(body["items"]) == 5
    assert body["total"] == 12
    assert body["has_more"] is True

    last = await _call(owner, "GET", "/api/v1/products/page?limit=5&offset=10")
    body = last.json()
    assert len(body["items"]) == 2
    assert body["has_more"] is False


async def test_the_search_reaches_past_the_first_page(db, tenant_ctx):
    """المنتج رقم 11 مش في أول صفحة، وبحثه لازم يلاقيه: ده بالظبط اللي كان مستحيل."""
    owner = await ctx_for(db, tenant_ctx, "owner")
    made = await _seed(db, tenant_ctx, 12)
    target, variant = made[0]
    await CatalogService.update_product(
        db, tenant_ctx.tenant_id, target.id, title="تيشيرت ZZQ مميز"
    )

    # الكتالوج أكبر من الصفحة اللي الشاشة بتحمّلها، والبحث لازم يلاقي المنتج بره الصفحة دي
    first = (await _call(owner, "GET", "/api/v1/products/page?limit=5")).json()
    assert len(first["items"]) == 5 and first["total"] == 12

    found = await _call(owner, "GET", "/api/v1/products/page?q=ZZQ&limit=5")
    assert [item["id"] for item in found.json()["items"]] == [str(target.id)]

    by_sku = await _call(owner, "GET", f"/api/v1/products/page?q={variant.sku}&limit=5")
    assert [item["id"] for item in by_sku.json()["items"]] == [str(target.id)]


async def test_the_status_filter_and_the_count_agree(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    made = await _seed(db, tenant_ctx, 6)
    archived = made[0][0]
    await CatalogService.update_product(db, tenant_ctx.tenant_id, archived.id, status="archived")

    active = (await _call(owner, "GET", "/api/v1/products/page?status=active&limit=50")).json()
    assert active["total"] == 5
    assert all(item["status"] == "active" for item in active["items"])

    only_archived = (await _call(owner, "GET", "/api/v1/products/page?status=archived")).json()
    assert only_archived["total"] == 1
    assert only_archived["items"][0]["id"] == str(archived.id)


async def test_the_sort_is_applied_on_the_server(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    await _seed(db, tenant_ctx, 4)

    by_name = (await _call(owner, "GET", "/api/v1/products/page?sort=name&limit=50")).json()
    titles = [item["title"] for item in by_name["items"]]
    assert titles == sorted(titles)

    by_name_desc = (
        await _call(owner, "GET", "/api/v1/products/page?sort=name_desc&limit=50")
    ).json()
    assert [item["title"] for item in by_name_desc["items"]] == sorted(titles, reverse=True)


async def test_a_page_never_grows_past_its_ceiling(db, tenant_ctx):
    owner = await ctx_for(db, tenant_ctx, "owner")
    r = await _call(owner, "GET", "/api/v1/products/page?limit=5000")
    assert r.status_code == 200
    assert len(r.json()["items"]) <= 200


async def test_search_by_variant_colour_and_name_plus_colour(db, tenant_ctx):
    """«أحمر» وحده و«قميص احمر» لازم يلاقوا المنتج: اللون عايش في تركيبته."""
    owner = await ctx_for(db, tenant_ctx, "owner")
    t = tenant_ctx.tenant_id
    product = await CatalogService.create_product(
        db, t, title="قميص كلاسيك", slug=f"shirt-{uuid.uuid4().hex[:8]}"
    )
    await CatalogService.update_product(db, t, product.id, status="active")
    await CatalogService.add_variant(
        db,
        t,
        product.id,
        sku=f"SHIRT-{uuid.uuid4().hex[:6]}",
        price=250,
        option_values={"color": "أحمر", "size": "L"},
    )
    other = await CatalogService.create_product(
        db, t, title="بنطلون جينز", slug=f"jeans-{uuid.uuid4().hex[:8]}"
    )
    await CatalogService.update_product(db, t, other.id, status="active")
    await CatalogService.add_variant(
        db,
        t,
        other.id,
        sku=f"JEANS-{uuid.uuid4().hex[:6]}",
        price=400,
        option_values={"color": "أزرق", "size": "32"},
    )

    for q in ("أحمر", "احمر", "قميص احمر", "قميص L"):
        found = await _call(owner, "GET", f"/api/v1/products/page?q={q}&limit=5")
        assert [item["id"] for item in found.json()["items"]] == [str(product.id)], q
