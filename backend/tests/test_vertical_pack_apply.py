"""Applying a vertical pack to a shop: preset + seed, idempotently.

``apply_pack`` turns pack data into rows — the vertical and its preset through the existing
preset mechanism, then the seed (categories, size sets + colours, size charts, demo products
with variants + stock). Running it twice plants nothing new, and a coming-soon vertical is
refused rather than half-applied.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.errors import ValidationError
from app.core.vertical_packs import apply_pack
from app.modules.catalog.apparel.matrix import color_of, size_of
from app.modules.catalog.apparel.options import ShopOptionsService
from app.modules.catalog.apparel.size_charts import SizeChartService
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.inventory.models import InventoryBalance, InventoryLot
from app.modules.settings.capabilities import shop_capabilities
from app.modules.settings.service import SettingsService

pytestmark = pytest.mark.asyncio


async def _cats(db, tid):
    return list((await db.execute(select(Category).where(Category.tenant_id == tid))).scalars())


async def _products(db, tid):
    return list((await db.execute(select(Product).where(Product.tenant_id == tid))).scalars())


async def _variants(db, product_id):
    return list(
        (
            await db.execute(select(ProductVariant).where(ProductVariant.product_id == product_id))
        ).scalars()
    )


async def _on_hand(db, variant_id) -> int:
    total = (
        await db.execute(
            select(func.coalesce(func.sum(InventoryBalance.on_hand), 0)).where(
                InventoryBalance.variant_id == variant_id
            )
        )
    ).scalar_one()
    return int(total)


async def test_applying_the_clothing_pack_sets_the_vertical_and_its_preset(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    out = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    assert out["vertical"] == "apparel"
    assert out["business_type"] == "retail"
    assert out["preset"] == "apparel_ground_shop"
    assert out["settings_applied"] == 7  # the 8 preset keys minus business.vertical, set above
    assert (await SettingsService(db, tid).resolve("business.vertical")).value == "apparel"
    caps = (await shop_capabilities(db, tid))["capabilities"]
    assert caps["variant_matrix"] is True
    assert caps["lot_expiry"] is False


async def test_applying_the_clothing_pack_plants_the_tree_lists_and_chart(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    out = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    cats = await _cats(db, tid)
    assert {c.name for c in cats if c.parent_id is None} == {"رجالي", "نسائي", "أطفال", "مواليد"}
    assert out["categories_created"] == len(cats) == 20
    options = await ShopOptionsService.get(db, tid)
    assert options["customised"] is True
    assert options["size_sets"]["clothing"] == ["S", "M", "L", "XL", "XXL"]
    assert len(options["colours"]) == 18
    assert out["size_sets_planted"] is True
    assert out["colours_planted"] is True
    charts = await SizeChartService.list(db, tid)
    assert [c["name"] for c in charts] == ["مقاسات رجالي"]
    assert out["size_charts_created"] == 1


async def test_applying_the_clothing_pack_plants_five_products_with_stock(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    out = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    assert out["products_created"] == 5
    assert out["variants_created"] == 16  # the full size×colour grid, not just the first cells
    products = {p.slug: p for p in await _products(db, tid)}
    assert set(products) == {
        "cotton-tshirt",
        "linen-shirt",
        "jeans-trousers",
        "summer-dress",
        "winter-jacket",
    }
    shirt = products["cotton-tshirt"]
    assert shirt.category_id is not None
    assert shirt.material == "قطن"
    assert shirt.season == "SS26"
    # "بناطيل" names two branches; the pack says which one the jeans belong to.
    cats = {c.id: c for c in await _cats(db, tid)}
    jeans_cat = cats[products["jeans-trousers"].category_id]
    assert cats[jeans_cat.parent_id].name == "رجالي"
    variants = await _variants(db, shirt.id)
    assert {(size_of(v.option_values), color_of(v.option_values)) for v in variants} == {
        ("S", "أسود"),
        ("M", "أسود"),
        ("L", "أبيض"),
        ("S", "أبيض"),
        ("M", "أبيض"),
        ("L", "أسود"),
    }
    stock = {v.id: await _on_hand(db, v.id) for v in variants}
    assert sorted(stock.values()) == [15, 15, 20, 20, 20, 20]


async def test_applying_a_pack_twice_plants_nothing_new(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    first = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    assert first["products_created"] == 5
    again = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    assert again["categories_created"] == 0
    assert again["size_sets_planted"] is False
    assert again["colours_planted"] is False
    assert again["size_charts_created"] == 0
    assert again["products_created"] == 0
    assert again["variants_created"] == 0
    assert again["settings_applied"] == 0
    assert len(await _products(db, tid)) == 5


async def test_applying_a_pack_keeps_the_categories_the_owner_already_built(db, tenant_ctx) -> None:
    from app.modules.catalog.service import CatalogService

    tid = tenant_ctx.tenant_id
    await CatalogService.create_category(db, tid, name="My own section")
    out = await apply_pack(db, tid, "apparel", user_id=tenant_ctx.user.id)
    assert out["categories_created"] == 0
    assert [c.name for c in await _cats(db, tid)] == ["My own section"]


async def test_applying_the_restaurant_pack_plants_a_menu_but_no_size_sets(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    out = await apply_pack(db, tid, "restaurant", user_id=tenant_ctx.user.id)
    assert out["vertical"] == "restaurant"
    assert out["business_type"] == "fnb"
    assert out["preset"] == "restaurant_ground_shop"
    cats = await _cats(db, tid)
    assert {c.name for c in cats if c.parent_id is None} == {
        "مقبلات",
        "أطباق رئيسية",
        "مشويات",
        "حلويات",
        "مشروبات",
    }
    assert out["size_sets_planted"] is False
    assert out["colours_planted"] is False
    assert out["size_charts_created"] == 0
    assert out["products_created"] == 5
    assert out["variants_created"] == 5
    products = {p.slug: p for p in await _products(db, tid)}
    assert products["koshari"].category_id is not None
    variants = await _variants(db, products["koshari"].id)
    assert len(variants) == 1
    assert variants[0].option_values == {"unit": "dish"}
    caps = (await shop_capabilities(db, tid))["capabilities"]
    assert caps["modifiers"] is True
    assert caps["variant_matrix"] is False


async def test_applying_the_pharmacy_pack_plants_drugs_with_units_and_no_lots(
    db, tenant_ctx
) -> None:
    tid = tenant_ctx.tenant_id
    out = await apply_pack(db, tid, "pharmacy", user_id=tenant_ctx.user.id)
    assert out["vertical"] == "pharmacy"
    assert out["products_created"] == 5
    assert out["variants_created"] == 10
    products = {p.slug: p for p in await _products(db, tid)}
    paracetamol = products["paracetamol-500"]
    assert paracetamol.attributes["scientific_name"] == "Paracetamol"
    assert paracetamol.attributes["form"] == "أقراص"
    variants = await _variants(db, paracetamol.id)
    assert {v.option_values.get("unit") for v in variants} == {"box", "strip", "tablet"}
    assert sorted(float(v.price) for v in variants) == [1.5, 15.0, 45.0]
    # The demo batches are data only: no lot row is planted until the pharmacy flow exists.
    lots = list(
        (await db.execute(select(InventoryLot).where(InventoryLot.tenant_id == tid))).scalars()
    )
    assert lots == []
    caps = (await shop_capabilities(db, tid))["capabilities"]
    assert caps["lot_expiry"] is True
    assert caps["prescription_required"] is True


@pytest.mark.parametrize("vertical", ["shoes", "moon-base"])
async def test_a_coming_soon_or_unknown_vertical_is_refused_not_half_applied(
    db, tenant_ctx, vertical
) -> None:
    tid = tenant_ctx.tenant_id
    with pytest.raises(ValidationError):
        await apply_pack(db, tid, vertical, user_id=tenant_ctx.user.id)
    assert (await SettingsService(db, tid).resolve("business.vertical")).value == "general"
    assert await _cats(db, tid) == []
    assert await _products(db, tid) == []
