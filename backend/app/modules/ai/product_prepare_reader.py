"""Real read-only product reader for Phase-9 product prepare (Team A).

Composition seam outside the kernel (the kernel preparer imports no
catalog code): wraps the existing tenant-scoped domain reads --
``CatalogService.get_product`` / ``list_variants`` -- plus the shop's
``catalog.max_variants_per_product`` setting and a tenant-wide SKU
existence probe for exactly the proposed SKUs. It has no write method
and calls no catalog write service; preparing a Plan through it changes
no catalog rows.

A missing product and a foreign-tenant product both return ``None``
(the domain read is tenant-scoped), so preparation cannot be used as a
cross-tenant existence oracle. Workspace pinning is surfaced on the
snapshot for the preparer to enforce; branch is the caller's recorded
scope (catalog rows are tenant/workspace scoped, not branch scoped).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.kernel.policy import CallerContext
from app.modules.ai.kernel.product_prepare import ProductSnapshot, VariantRow
from app.modules.catalog.models import ProductVariant
from app.modules.catalog.services import CatalogService
from app.modules.errors import NotFoundError

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class CatalogProductReader:
    """``ProductReader`` protocol over an injected async session factory."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def read(
        self,
        ctx: CallerContext,
        product_id: str,
        proposed_skus: tuple[str, ...] = (),
    ) -> ProductSnapshot | None:
        try:
            tenant_id = UUID(ctx.tenant_id)
            product_uuid = UUID(product_id)
        except (ValueError, AttributeError, TypeError):
            return None  # unparseable ids read as not-found, never an oracle
        async with self._session_factory() as session:
            try:
                product = await CatalogService.get_product(session, tenant_id, product_uuid)
            except NotFoundError:
                return None
            variants = await CatalogService.list_variants(session, tenant_id, product_uuid)
            # Function-scope: module-scope service imports are ratcheted
            # (tests/test_module_boundaries.py); ai must not add one.
            from app.modules.settings.service import SettingsService

            max_variants = await SettingsService(session, tenant_id).value(
                "catalog.max_variants_per_product"
            )
            sku_taken: frozenset[str] = frozenset()
            if proposed_skus:
                rows = (
                    await session.execute(
                        select(ProductVariant.sku).where(
                            ProductVariant.tenant_id == tenant_id,
                            ProductVariant.sku.in_(sorted(set(proposed_skus))),
                        )
                    )
                ).scalars()
                sku_taken = frozenset(sku for sku in rows if sku)
        return ProductSnapshot(
            tenant_id=str(product.tenant_id),
            workspace_id=str(product.workspace_id) if product.workspace_id else None,
            branch_id=ctx.branch_id,
            product_id=str(product.id),
            title=product.title,
            slug=product.slug,
            description=product.description,
            status=product.status,
            season=product.season,
            material=product.material,
            variants=tuple(
                VariantRow(
                    variant_id=str(variant.id),
                    sku=variant.sku,
                    option_values=tuple(sorted((variant.option_values or {}).items())),
                    price_minor=int((variant.price * 100).to_integral_value()),
                    is_active=bool(variant.is_active),
                )
                for variant in variants
            ),
            max_variants=int(max_variants) if max_variants else None,
            sku_taken=sku_taken,
        )


# Re-exported for callers building the preparer without importing kernel
# internals twice; the preparer itself stays catalog-free.
__all__ = ["CatalogProductReader", "SessionFactory"]
