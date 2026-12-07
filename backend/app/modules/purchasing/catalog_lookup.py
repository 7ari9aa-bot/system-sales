"""The one catalog fact purchasing needs: which of these variant ids exist for the tenant.

Kept out of `service.py` because the architecture guard forbids a domain service from importing
another module's models, even inside a function. The import stays function-scope so purchasing
does not gain a module-load edge to catalog.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def existing_variant_ids(
    session: AsyncSession, tenant_id: UUID, variant_ids: Iterable[UUID]
) -> set[UUID]:
    from app.modules.catalog.models import ProductVariant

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
) -> dict[str, dict[str, str | None]]:
    """What a purchasing line is, in words: product name, colour, size.

    The list endpoints used to ship bare variant ids, so the screens resolved names from the
    sellable catalog — active products and active variants only. A line whose variant was
    deactivated, or whose product was archived, rendered as "—" even though the goods were
    real. Names are read here, from the catalog rows themselves, whatever their status, so a
    line is never anonymous. Colour/size use the matrix's own key list (Arabic axis names
    included), the same one the reports already read.
    """
    from app.modules.catalog.apparel.matrix import color_of, extra_axes, size_of
    from app.modules.catalog.models import Product, ProductVariant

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
    return {
        str(variant.id): {
            "product_name": title,
            "color": color_of(variant.option_values),
            "size": size_of(variant.option_values),
            # A third axis (length, fit, pack) rides along, so a purchase
            # order can say which length was ordered, not just size/colour.
            "extra": extra_axes(variant.option_values),
        }
        for variant, title in rows
    }
