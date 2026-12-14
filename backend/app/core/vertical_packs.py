"""Applying a vertical pack to a shop.

A pack is data (``app/modules/settings/packs/*.json``); this is the one place that turns it into
rows. It runs at app creation, on a fresh tenant, and it is safe to run twice: the preset fills
only the switches the owner never touched, the category tree is planted only into a shop with no
categories, size sets/colours/charts only into a shop that never customised them, and demo
products are skipped by slug when they already exist.

What it does, in order:

1. the vertical (+ the derived business segment) and the pack's preset — applied through the
   existing preset mechanism (``SettingsService.apply_preset``), never by writing keys directly.
   ``business.vertical`` is written first so the capability gate in ``SettingsService.set``
   reads the new vertical when the preset's capability keys land.
2. the seed: categories, size sets + colours, size charts, demo products with variants + stock.

A vertical with no pack model (shoes — coming soon, its model unverified) cannot be applied:
that is a refusal, not a partial application. The whole application runs in one savepoint, so a
failure midway leaves the shop exactly as it was.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shop_type import VERTICAL_TO_SEGMENT, _has_categories
from app.core.tenancy import current_scope
from app.modules.catalog.apparel.matrix import color_of, size_of
from app.modules.catalog.models import Category, Product, ShopSizeSet
from app.modules.errors import ValidationError
from app.modules.settings.packs.loader import PackError, load_pack
from app.modules.settings.service import SettingsService


def _settings(session: AsyncSession, tenant_id: UUID) -> SettingsService:
    return SettingsService(session, tenant_id)


def _slug_prefix(slug: str) -> str:
    """A short SKU prefix from a product slug: ``cotton-tshirt`` → ``CT``."""
    return "".join(part[0] for part in slug.split("-") if part).upper() or "P"


async def _category_id_by_name(
    session: AsyncSession,
    tenant_id: UUID,
    name: str,
    *,
    parent_name: str | None = None,
) -> UUID | None:
    """The category this name means in this shop, workspace-scoped like the tree plant.

    A name alone is enough when it names one category. The clothing tree has names that
    repeat under several branches ("بناطيل" is under both "رجالي" and "نسائي"), so a
    product that means one of them must also name its branch (``category_parent`` in the
    pack); without it the lookup refuses instead of silently picking a branch. When the
    named branch — or the child under it — is not in this shop at all (the owner built
    their own categories and the pack tree was never planted), the product is planted
    unlinked, the way a product with an unknown category always has been: the loader is
    where a pack is checked against its own tree, the planter stays lenient with a shop
    the owner already shaped.
    """
    workspace_id, _location_id = current_scope()
    stmt = select(Category.id).where(Category.tenant_id == tenant_id, Category.name == name)
    if workspace_id is not None:
        stmt = stmt.where(Category.workspace_id == workspace_id)
    if parent_name is not None:
        parent_stmt = select(Category.id).where(
            Category.tenant_id == tenant_id,
            Category.name == parent_name,
            Category.parent_id.is_(None),
        )
        if workspace_id is not None:
            parent_stmt = parent_stmt.where(Category.workspace_id == workspace_id)
        parent_id = (await session.execute(parent_stmt)).scalar_one_or_none()
        if parent_id is None:
            return None
        stmt = stmt.where(Category.parent_id == parent_id)
    return (await session.execute(stmt)).scalar_one_or_none()


async def _plant_categories(
    session: AsyncSession, tenant_id: UUID, tree: dict[str, list[str]]
) -> int:
    """Plant the pack's category tree. Only into a shop with no categories at all."""
    from app.modules.catalog.service import CatalogService

    if await _has_categories(session, tenant_id):
        return 0
    created = 0
    for branch, children in tree.items():
        parent = await CatalogService.create_category(session, tenant_id, name=branch)
        created += 1
        for child in children:
            await CatalogService.create_category(
                session, tenant_id, name=child, parent_id=parent.id
            )
            created += 1
    return created


async def _plant_size_sets_and_colours(
    session: AsyncSession, tenant_id: UUID, seed: dict
) -> tuple[bool, bool]:
    """Plant the pack's size sets + colours, unless the shop customised its own lists."""
    from app.modules.catalog.apparel.options import ShopOptionsService

    size_sets = seed.get("size_sets")
    colours = seed.get("colours")
    if not size_sets and not colours:
        return False, False
    if (await ShopOptionsService.get(session, tenant_id))["customised"]:
        return False, False
    planted_sets = planted_colours = False
    if size_sets:
        await ShopOptionsService.save_size_sets(session, tenant_id, size_sets)
        planted_sets = True
    if colours:
        await ShopOptionsService.save_colours(session, tenant_id, colours)
        planted_colours = True
    return planted_sets, planted_colours


async def _plant_size_charts(session: AsyncSession, tenant_id: UUID, charts: list[dict]) -> int:
    """Plant the pack's size charts, unless the shop already has any."""
    from app.modules.catalog.apparel.size_charts import SizeChartService

    if not charts:
        return 0
    if await SizeChartService.list(session, tenant_id):
        return 0
    created = 0
    for chart in charts:
        size_set_id = None
        size_set_name = chart.get("size_set")
        if size_set_name:
            size_set_id = (
                await session.execute(
                    select(ShopSizeSet.id).where(
                        ShopSizeSet.tenant_id == tenant_id,
                        ShopSizeSet.name == size_set_name,
                    )
                )
            ).scalar_one_or_none()
        await SizeChartService.create(
            session,
            tenant_id,
            name=chart["name"],
            size_system=chart.get("size_system"),
            size_set_id=size_set_id,
            rows=chart.get("rows"),
        )
        created += 1
    return created


async def _stock_variant(
    session: AsyncSession,
    tenant_id: UUID,
    warehouse_id: UUID,
    variant_id: UUID,
    stock: int,
) -> None:
    from app.modules.inventory.service import InventoryService

    await InventoryService.move(
        session,
        tenant_id,
        variant_id,
        warehouse_id,
        direction="in",
        quantity=stock,
        reason="purchase",
    )


async def _plant_products(
    session: AsyncSession, tenant_id: UUID, products: list[dict]
) -> tuple[int, int]:
    """Plant the pack's demo products with variants + stock. Skips slugs that exist."""
    from app.modules.catalog.apparel.service import ApparelMatrixService
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    if not products:
        return 0, 0
    warehouse = await InventoryService.get_default_warehouse(session, tenant_id)
    products_created = variants_created = 0
    for seed_product in products:
        slug = seed_product["slug"]
        existing = (
            await session.execute(
                select(Product.id).where(Product.tenant_id == tenant_id, Product.slug == slug)
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue
        category_id = None
        if seed_product.get("category"):
            category_id = await _category_id_by_name(
                session,
                tenant_id,
                seed_product["category"],
                parent_name=seed_product.get("category_parent"),
            )
        product = await CatalogService.create_product(
            session,
            tenant_id,
            title=seed_product["title"],
            slug=slug,
            category_id=category_id,
            attributes=dict(seed_product.get("attributes") or {}),
            season=seed_product.get("season"),
            material=seed_product.get("material"),
        )
        product = await CatalogService.update_product(
            session, tenant_id, product.id, status="active"
        )
        products_created += 1
        variants = seed_product["variants"]
        # A size×colour product is built by the matrix in one call (one price per product in
        # every pack); a unit product (a drug's box/strip/tablet, a dish) gets one plain
        # variant per unit.
        if variants and "size" in variants[0]:
            sizes = sorted({v["size"] for v in variants})
            colours = sorted({v["colour"] for v in variants})
            price = variants[0]["price"]
            result = await ApparelMatrixService.generate(
                session,
                tenant_id,
                product.id,
                sizes=sizes,
                colors=colours,
                price=price,
                sku_prefix=_slug_prefix(slug),
            )
            variants_created += len(result.created)
            by_cell = {
                (size_of(v.option_values), color_of(v.option_values)): v for v in result.created
            }
            for variant in variants:
                stocked = by_cell.get((variant["size"], variant["colour"]))
                stock = variant.get("stock")
                if stocked is not None and stock:
                    await _stock_variant(session, tenant_id, warehouse.id, stocked.id, stock)
        else:
            for variant in variants:
                title = variant.get("unit") or variant.get("size") or "وحدة"
                created = await CatalogService.add_variant(
                    session,
                    tenant_id,
                    product.id,
                    title=title,
                    option_values=({"unit": variant["unit"]} if variant.get("unit") else None),
                    price=variant["price"],
                )
                variants_created += 1
                stock = variant.get("stock")
                if stock:
                    await _stock_variant(session, tenant_id, warehouse.id, created.id, stock)
    return products_created, variants_created


async def apply_pack(
    session: AsyncSession,
    tenant_id: UUID,
    vertical: str,
    *,
    user_id: UUID | None = None,
    permissions: Collection[str] | None = None,
) -> dict[str, Any]:
    """Apply a vertical pack to a shop. Idempotent; atomic; refuses a coming-soon vertical.

    ``permissions`` is the caller's permission codes. ``None`` means an internal caller that
    already holds owner rights (app creation), the same convention ``SettingsService.set`` uses.
    """
    try:
        pack = load_pack(vertical)
    except PackError as exc:
        raise ValidationError(str(exc)) from exc
    if "preset_name" not in pack:
        raise ValidationError(
            f"vertical {vertical!r} is not available yet: {pack.get('model_status_note_en', '')}"
        )
    preset_name = pack["preset_name"]
    seed = pack["seed"]

    async with session.begin_nested():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"apply_pack:{tenant_id}"},
        )
        await _settings(session, tenant_id).set("business.vertical", vertical, user_id=user_id)
        await session.execute(
            text("UPDATE tenants SET application_key = :v WHERE id = :tid"),
            {"v": vertical, "tid": tenant_id},
        )
        segment = VERTICAL_TO_SEGMENT.get(vertical, "retail")
        await _settings(session, tenant_id).set("business.type", segment, user_id=user_id)
        applied = await _settings(session, tenant_id).apply_preset(
            preset_name, user_id=user_id, permissions=permissions, only_missing=True
        )
        categories_created = await _plant_categories(
            session, tenant_id, seed.get("categories") or {}
        )
        sets_planted, colours_planted = await _plant_size_sets_and_colours(session, tenant_id, seed)
        charts_created = await _plant_size_charts(session, tenant_id, seed.get("size_charts") or [])
        products_created, variants_created = await _plant_products(
            session, tenant_id, seed.get("products") or []
        )
    return {
        "vertical": vertical,
        "business_type": segment,
        "preset": preset_name,
        "settings_applied": len(applied["applied"]),
        "categories_created": categories_created,
        "size_sets_planted": sets_planted,
        "colours_planted": colours_planted,
        "size_charts_created": charts_created,
        "products_created": products_created,
        "variants_created": variants_created,
    }
