"""Catalog routers package — aggregates all sub-routers.

The whole group is one product surface: every sub-router here reads or writes the
shop's products, variants, categories and brands, which is what ``retail.core``
sells. The gate is declared once on the aggregate so a new sub-router cannot be
mounted without it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.modules.applications.dependencies import workspace_gate
from app.modules.identity.deps import TenantContext, get_tenant_ctx

from .apparel import router as apparel_router
from .identifiers import router as identifiers_router
from .imports import router as imports_router
from .options import router as options_router
from .products import router as products_router
from .taxonomy import router as taxonomy_router
from .variants import router as variants_router


async def _catalog_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """The catalogue is the core product, not an add-on: it is what a shop sells."""
    return await workspace_gate("retail.core", ctx)


router = APIRouter(tags=["catalog"], dependencies=[Depends(_catalog_gate)])
router.include_router(products_router)
router.include_router(variants_router)
router.include_router(apparel_router)
router.include_router(identifiers_router)
router.include_router(options_router)
router.include_router(taxonomy_router)
router.include_router(imports_router)

__all__ = [
    "router",
    "products_router",
    "variants_router",
    "apparel_router",
    "identifiers_router",
    "options_router",
    "taxonomy_router",
    "imports_router",
]
