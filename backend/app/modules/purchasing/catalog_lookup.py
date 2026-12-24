"""The catalog facts purchasing needs, behind one seam.

Kept out of `service.py` because the architecture guard forbids a domain service from importing
another module's models, even inside a function. The imports stay function-scope so purchasing
does not gain a module-load edge to catalog.

Three facts live here:
  * which of these variant ids exist for the tenant,
  * what a purchasing line is, in words (name/colour/size/sku/barcode/price),
  * creating a brand-new model with its variants inline at goods entry —
    in the caller's transaction, with zero stock: quantities arrive only
    through the purchase document, never through the catalog.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Scan-code identifier kinds, oldest first wins (mirrors the catalog's own
# barcode service; duplicated as data so the read does not import it).
_SCAN_TYPES = ("ean", "gtin", "upc", "barcode")


def _catalog_models():
    from app.modules.catalog.models import Product, ProductIdentifier, ProductVariant

    return Product, ProductIdentifier, ProductVariant


async def existing_variant_ids(
    session: AsyncSession, tenant_id: UUID, variant_ids: Iterable[UUID]
) -> set[UUID]:
    _product, _identifier, ProductVariant = _catalog_models()
    wanted = set(variant_ids)
    if not wanted:
        return set()
    rows = await session.execute(
        select(ProductVariant.id).where(
            ProductVariant.tenant_id == tenant_id, ProductVariant.id.in_(wanted)
        )
    )
    return set(rows.scalars())


async def variant_labels(
    session: AsyncSession, tenant_id: UUID, variant_ids: Iterable[UUID]
) -> dict[str, dict[str, Any]]:
    """What a purchasing line is, in words: product, colour, size, sku, price.

    Names are read from the catalog rows themselves, whatever their status,
    so a line whose variant was deactivated is never anonymous. Colour/size
    use the matrix's own key list (Arabic axis names included).
    `product_id`, `sku`, `selling_price` and the oldest scan `barcode` ride
    along so a receipt can hand its goods to barcode printing without
    another catalog round-trip.
    """
    from app.modules.catalog.apparel.matrix import color_of, extra_axes, size_of

    Product, ProductIdentifier, ProductVariant = _catalog_models()
    wanted = set(variant_ids)
    if not wanted:
        return {}
    rows = (
        await session.execute(
            select(ProductVariant, Product.title)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(
                ProductVariant.tenant_id == tenant_id,
                Product.tenant_id == tenant_id,
                ProductVariant.id.in_(wanted),
            )
        )
    ).all()
    barcodes: dict[UUID, str] = {}
    identifier_rows = (
        await session.execute(
            select(ProductIdentifier)
            .where(
                ProductIdentifier.tenant_id == tenant_id,
                ProductIdentifier.variant_id.in_(wanted),
                ProductIdentifier.type.in_(_SCAN_TYPES),
            )
            .order_by(ProductIdentifier.created_at, ProductIdentifier.id)
        )
    ).scalars()
    for identifier in identifier_rows:
        barcodes.setdefault(identifier.variant_id, identifier.value)
    return {
        str(variant.id): {
            "product_id": str(variant.product_id),
            "product_name": title,
            "color": color_of(variant.option_values),
            "size": size_of(variant.option_values),
            "extra": extra_axes(variant.option_values),
            "sku": variant.sku,
            "selling_price": Decimal(variant.price),
            "barcode": barcodes.get(variant.id),
        }
        for variant, title in rows
    }


async def create_inline_model(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    title: str,
    slug: str | None,
    category_id: UUID | None,
    brand_id: UUID | None,
    season: str | None,
    material: str | None,
    variants: list[dict[str, Any]],
) -> list[UUID]:
    """Create one model + its variants (selling price each), zero stock.

    Runs in the caller's transaction: if the purchase document then fails,
    the model rolls back with it — no orphan product from a refused entry,
    and no double stock (the catalog side never receives quantities here;
    the purchase lines created from the returned ids do that). `variants`
    entries are pre-validated by the purchasing service: option_values /
    sku / selling_price / barcode / auto_barcode. Returns variant ids in
    input order.
    """
    from app.modules.catalog.service import CatalogService

    product = await CatalogService.create_product(
        session,
        tenant_id,
        title=title,
        slug=slug or f"model-{uuid.uuid4().hex[:12]}",
        category_id=category_id,
        brand_id=brand_id,
        season=season,
        material=material,
    )
    variant_ids: list[UUID] = []
    auto_barcode_ids: list[UUID] = []
    for entry in variants:
        variant = await CatalogService.add_variant(
            session,
            tenant_id,
            product.id,
            sku=entry.get("sku"),
            title=title,
            option_values=entry.get("option_values") or None,
            price=entry["selling_price"],
        )
        code = (entry.get("barcode") or "").strip()
        if code:
            await CatalogService.add_identifier(session, tenant_id, variant.id, "barcode", code)
        elif entry.get("auto_barcode"):
            auto_barcode_ids.append(variant.id)
        variant_ids.append(variant.id)
    # A model entered at receiving must be sellable at once, like intake.
    await CatalogService.update_product(session, tenant_id, product.id, status="active")
    if auto_barcode_ids:
        await assign_missing_barcodes(session, tenant_id, auto_barcode_ids)
    return variant_ids


async def assign_missing_barcodes(
    session: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]
) -> dict[UUID, str]:
    """Give variants with no scan code one of the shop's own (catalog rules)."""
    from app.modules.catalog.apparel.barcode_service import BarcodeService

    if not variant_ids:
        return {}
    result = await BarcodeService.assign_missing(session, tenant_id, variant_ids)
    return {**result.already, **result.assigned}
