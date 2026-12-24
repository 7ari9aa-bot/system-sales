"""Taxonomy, brands, categories, images, and warehouses endpoints for catalog router."""

from __future__ import annotations

import hashlib
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.errors import StorageUnavailableError, ValidationError
from app.core.storage import FetchedMedia, get_storage
from app.modules.catalog.service import CatalogService
from app.modules.identity.deps import TenantContext, require_permission

from ._deps import (
    AddImageRequest,
    CreateBrandRequest,
    CreateCategoryRequest,
    ReorderImagesRequest,
    TenantCtxDep,
    UpdateImageRequest,
    Warehouse,
    WriteCtx,
    _image_out,
)

router = APIRouter()


@router.post("/products/{product_id}/images", status_code=201)
async def add_product_image(product_id: UUID, body: AddImageRequest, ctx: WriteCtx):
    image = await CatalogService.add_image(
        ctx.session,
        ctx.tenant_id,
        product_id,
        url=body.url,
        alt=body.alt,
        variant_id=body.variant_id,
    )
    return _image_out(image, tenant_id=ctx.tenant_id)


@router.post("/products/{product_id}/images/upload", status_code=201)
async def upload_product_image(product_id: UUID, request: Request, ctx: WriteCtx):
    product = await CatalogService.get_product(ctx.session, ctx.tenant_id, product_id)
    storage = get_storage()
    if not storage.configured:
        raise StorageUnavailableError()

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    signatures = {
        "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": lambda data: (
            len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
        ),
        "image/bmp": lambda data: data.startswith(b"BM"),
    }
    signature = signatures.get(content_type)
    if signature is None:
        raise ValidationError("unsupported image type; use JPEG, PNG, GIF, WebP, or BMP")

    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > 10 * 1024 * 1024:
            raise ValidationError("image exceeds the 10 MB upload limit")
    image_data = bytes(chunks)
    if not image_data or not signature(image_data):
        raise ValidationError("image content does not match its file type")

    fetched = FetchedMedia(
        data=image_data,
        content_type=content_type,
        checksum=hashlib.sha256(image_data).hexdigest(),
    )
    stored = await storage.store(
        fetched,
        prefix=f"product-images/{ctx.tenant_id}",
        original_url="",
    )
    if not stored.durable or not stored.storage_key:
        raise StorageUnavailableError()

    try:
        image = await CatalogService.add_image(
            ctx.session,
            ctx.tenant_id,
            product_id,
            url=f"s3://{stored.storage_key}",
            alt=product.title,
        )
    except Exception:
        await storage.delete_objects([stored.storage_key])
        raise
    return _image_out(image, tenant_id=ctx.tenant_id)


@router.patch("/products/{product_id}/images/{image_id}")
async def update_product_image(
    product_id: UUID, image_id: UUID, body: UpdateImageRequest, ctx: WriteCtx
):
    """ربط الصورة بلون أو تركيبة، أو رجوعها لمعرض المنتج — بدون رفع الصورة تاني."""
    image = await CatalogService.update_image(
        ctx.session,
        ctx.tenant_id,
        product_id,
        image_id,
        alt=body.alt,
        variant_id=body.variant_id,
        unbind_variant=body.unbind_variant,
    )
    return _image_out(image, tenant_id=ctx.tenant_id)


@router.post("/products/{product_id}/images/order")
async def reorder_product_images(product_id: UUID, body: ReorderImagesRequest, ctx: WriteCtx):
    """ترتيب صور المنتج زي ما التاجر عايزها تظهر في الكاشير."""
    rows = await CatalogService.reorder_images(
        ctx.session, ctx.tenant_id, product_id, body.image_ids
    )
    return [_image_out(i, tenant_id=ctx.tenant_id) for i in rows]


@router.delete("/products/{product_id}/images/{image_id}", status_code=204)
async def delete_product_image(product_id: UUID, image_id: UUID, ctx: WriteCtx):
    """حذف صورة من المعرض، ومعاها الملف المخزّن لو كان على التخزين بتاعنا."""
    key = await CatalogService.delete_image(ctx.session, ctx.tenant_id, product_id, image_id)
    if key:
        storage = get_storage()
        if storage.configured:
            await storage.delete_objects([key])
    return None


@router.get("/products/{product_id}/images")
async def list_product_images(ctx: TenantCtxDep, product_id: UUID):
    rows = await CatalogService.list_images(ctx.session, ctx.tenant_id, product_id)
    return [_image_out(i, tenant_id=ctx.tenant_id) for i in rows]


@router.post("/categories", status_code=201)
async def create_category(ctx: WriteCtx, body: CreateCategoryRequest):
    category = await CatalogService.create_category(
        ctx.session, ctx.tenant_id, name=body.name, parent_id=body.parent_id
    )
    return {
        "id": str(category.id),
        "name": category.name,
        "parent_id": str(category.parent_id) if category.parent_id else None,
    }


@router.get("/categories")
async def list_categories(ctx: TenantCtxDep, limit: int = 200, offset: int = 0):
    rows = await CatalogService.list_categories(
        ctx.session, ctx.tenant_id, limit=limit, offset=offset
    )
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "parent_id": str(c.parent_id) if c.parent_id else None,
        }
        for c in rows
    ]


@router.post("/brands", status_code=201)
async def create_brand(ctx: WriteCtx, body: CreateBrandRequest):
    brand = await CatalogService.create_brand(ctx.session, ctx.tenant_id, name=body.name)
    return {"id": str(brand.id), "name": brand.name}


@router.get("/brands")
async def list_brands(ctx: TenantCtxDep, limit: int = 200, offset: int = 0):
    rows = await CatalogService.list_brands(ctx.session, ctx.tenant_id, limit=limit, offset=offset)
    return [{"id": str(b.id), "name": b.name} for b in rows]


@router.get("/warehouses")
async def list_warehouses(ctx: TenantCtxDep, limit: int = 200, offset: int = 0):
    """Read-only warehouse list (the inventory module owns stock, not this)."""
    rows = (
        (
            await ctx.session.execute(
                select(Warehouse)
                .where(Warehouse.tenant_id == ctx.tenant_id)
                .order_by(Warehouse.name.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(w.id),
            "name": w.name,
            "code": w.code,
            "address": w.address,
            "is_active": w.is_active,
        }
        for w in rows
    ]


@router.post("/warehouses/ensure-default")
async def ensure_default_warehouse(
    ctx: Annotated[TenantContext, Depends(require_permission("settings:write"))],
):
    """First-use setup: make sure the shop has a warehouse, and return it.

    A brand-new shop has none, and every stock movement, POS profile and register needs a
    ``warehouse_id``. This reuses the inventory service's race-safe "first active warehouse,
    bootstrapping 'Main'" so a double click converges on one row. Manager-only
    (``settings:write``) like the rest of the POS setup.
    """
    from app.modules.inventory.services import InventoryService  # inventory owns warehouses

    w = await InventoryService.get_default_warehouse(ctx.session, ctx.tenant_id)
    return {
        "id": str(w.id),
        "name": w.name,
        "code": w.code,
        "address": w.address,
        "is_active": w.is_active,
    }


# ---------------------------------------------------------------------------
# إدارة التصنيفات والعلامات والمواسم (صفحة المنتجات): إعادة تسمية، دمج،
# حذف محروس بعدّاد المنتجات. الإنشاء وحده كان يخلّي الغلطة الإملائية دائمة.
# ---------------------------------------------------------------------------
class RenameTaxonomyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class MergeTaxonomyRequest(BaseModel):
    target_id: UUID


@router.get("/taxonomy/overview")
async def taxonomy_overview(ctx: TenantCtxDep):
    """Categories/brands/seasons with the product count each one carries."""
    return await CatalogService.taxonomy_overview(ctx.session, ctx.tenant_id)


@router.patch("/categories/{category_id}")
async def rename_category(category_id: UUID, body: RenameTaxonomyRequest, ctx: WriteCtx):
    return await CatalogService.rename_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "category",
        category_id,
        body.name,
        actor_user_id=ctx.user.id,
    )


@router.post("/categories/{category_id}/merge")
async def merge_category(category_id: UUID, body: MergeTaxonomyRequest, ctx: WriteCtx):
    return await CatalogService.merge_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "category",
        category_id,
        body.target_id,
        actor_user_id=ctx.user.id,
    )


@router.delete("/categories/{category_id}")
async def delete_category(category_id: UUID, ctx: WriteCtx):
    return await CatalogService.delete_taxonomy(
        ctx.session, ctx.tenant_id, "category", category_id, actor_user_id=ctx.user.id
    )


@router.patch("/brands/{brand_id}")
async def rename_brand(brand_id: UUID, body: RenameTaxonomyRequest, ctx: WriteCtx):
    return await CatalogService.rename_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "brand",
        brand_id,
        body.name,
        actor_user_id=ctx.user.id,
    )


@router.post("/brands/{brand_id}/merge")
async def merge_brand(brand_id: UUID, body: MergeTaxonomyRequest, ctx: WriteCtx):
    return await CatalogService.merge_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "brand",
        brand_id,
        body.target_id,
        actor_user_id=ctx.user.id,
    )


@router.delete("/brands/{brand_id}")
async def delete_brand(brand_id: UUID, ctx: WriteCtx):
    return await CatalogService.delete_taxonomy(
        ctx.session, ctx.tenant_id, "brand", brand_id, actor_user_id=ctx.user.id
    )


class MergeLooseSeasonRequest(BaseModel):
    source_name: str = Field(min_length=1, max_length=63)
    target_id: UUID


@router.post("/seasons/merge-name")
async def merge_loose_season(body: MergeLooseSeasonRequest, ctx: WriteCtx):
    """A season written only on products, merged into a managed season."""
    return await CatalogService.merge_loose_season(
        ctx.session,
        ctx.tenant_id,
        body.source_name,
        body.target_id,
        actor_user_id=ctx.user.id,
    )


@router.patch("/seasons/{season_id}")
async def rename_season(season_id: UUID, body: RenameTaxonomyRequest, ctx: WriteCtx):
    """Rename also re-files the products carrying the old spelling."""
    return await CatalogService.rename_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "season",
        season_id,
        body.name,
        actor_user_id=ctx.user.id,
    )


@router.post("/seasons/{season_id}/merge")
async def merge_season(season_id: UUID, body: MergeTaxonomyRequest, ctx: WriteCtx):
    return await CatalogService.merge_taxonomy(
        ctx.session,
        ctx.tenant_id,
        "season",
        season_id,
        body.target_id,
        actor_user_id=ctx.user.id,
    )


@router.delete("/seasons/{season_id}")
async def delete_season(season_id: UUID, ctx: WriteCtx):
    return await CatalogService.delete_taxonomy(
        ctx.session, ctx.tenant_id, "season", season_id, actor_user_id=ctx.user.id
    )
