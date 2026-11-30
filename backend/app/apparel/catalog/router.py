"""FastAPI Router for Apparel Catalog Envelope."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.catalog.schemas import (
    ApparelCatalogSettings,
    ProductCreateIn,
    ProductUpdateIn,
)
from app.apparel.catalog.settings import get_catalog_settings, save_catalog_settings
from app.modules.identity.deps import TenantCtxDep, get_db

router = APIRouter(prefix="/apparel/catalog", tags=["Apparel Catalog"])


def _slugify(text_val: str) -> str:
    cleaned = re.sub(r"[^\w\s-]", "", text_val, flags=re.UNICODE).strip()
    slug = re.sub(r"[-\s]+", "-", cleaned)
    return slug.lower() or f"product-{uuid.uuid4().hex[:6]}"


@router.get("/settings", response_model=ApparelCatalogSettings)
async def read_catalog_settings(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelCatalogSettings:
    """Retrieve catalog settings for apparel store."""
    return await get_catalog_settings(session, str(tenant_ctx.tenant_id))


@router.put("/settings", response_model=ApparelCatalogSettings)
async def update_catalog_settings_endpoint(
    payload: ApparelCatalogSettings,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelCatalogSettings:
    """Update catalog settings for apparel store."""
    return await save_catalog_settings(session, str(tenant_ctx.tenant_id), payload)


@router.get("/products")
async def list_apparel_products(
    tenant_ctx: TenantCtxDep,
    q: str = Query(default=""),
    season: str | None = Query(default=None),
    material: str | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List apparel garments with variant count, sizes, colors, and stock."""
    tid = str(tenant_ctx.tenant_id)
    search_term = f"%{q.strip()}%"

    sql = text("""
        SELECT p.id, p.title, c.name as category_name, p.season, p.material, p.status,
               COALESCE(MIN(v.price), 0) as min_price,
               COUNT(v.id) as variant_count,
               array_remove(array_agg(DISTINCT v.option_values->>'size'), NULL) as sizes,
               array_remove(array_agg(DISTINCT v.option_values->>'color'), NULL) as colors,
               COALESCE(SUM(
                   (SELECT COALESCE(b.on_hand - b.quarantined - b.reserved, 0)
                    FROM inventory_balances b
                    WHERE b.tenant_id = :tenant_id AND b.variant_id = v.id
                    LIMIT 1)
               ), 0) as total_stock
        FROM products p
        LEFT JOIN categories c ON c.id = p.category_id
        LEFT JOIN product_variants v ON v.product_id = p.id AND v.tenant_id = :tenant_id
        WHERE p.tenant_id = :tenant_id
          AND (:search = '%%' OR p.title ILIKE :search OR v.sku ILIKE :search)
          AND (:season IS NULL OR p.season = :season)
          AND (:material IS NULL OR p.material = :material)
          AND (:category_id IS NULL OR p.category_id = :category_id)
        GROUP BY p.id, p.title, c.name, p.season, p.material, p.status
        ORDER BY p.created_at DESC
        LIMIT 100;
    """)

    params = {
        "tenant_id": tid,
        "search": search_term,
        "season": season,
        "material": material,
        "category_id": category_id,
    }
    res = await session.execute(sql, params)
    items = []
    for r in res.fetchall():
        items.append(
            {
                "id": str(r[0]),
                "title": r[1],
                "category_name": r[2] or "ملابس",
                "season": r[3],
                "material": r[4],
                "status": r[5],
                "base_price": float(r[6]),
                "variant_count": int(r[7]),
                "sizes": r[8] or [],
                "colors": r[9] or [],
                "total_stock": int(r[10]),
            }
        )
    return {"items": items}


@router.post("/products", status_code=201)
async def create_apparel_product(
    payload: ProductCreateIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new apparel product and optionally generate its size x color matrix."""
    tid = str(tenant_ctx.tenant_id)
    product_id = uuid.uuid4()
    base_slug = _slugify(payload.title)
    unique_slug = f"{base_slug}-{product_id.hex[:6]}"

    extra_attrs = {}
    if payload.fit:
        extra_attrs["fit"] = payload.fit

    insert_sql = text("""
        INSERT INTO products (
            id, tenant_id, title, slug, description, category_id,
            status, season, material, attributes, created_at, updated_at
        ) VALUES (
            :id, :tenant_id, :title, :slug, :desc, :cat_id,
            'active', :season, :material, :attrs::jsonb, now(), now()
        );
    """)
    await session.execute(
        insert_sql,
        {
            "id": product_id,
            "tenant_id": tid,
            "title": payload.title,
            "slug": unique_slug,
            "desc": payload.description or "",
            "cat_id": payload.category_id,
            "season": payload.season,
            "material": payload.material,
            "attrs": str(extra_attrs).replace("'", '"'),
        },
    )

    prefix = (payload.sku_prefix or payload.title[:3]).upper().replace(" ", "")
    created_variants = []

    # If sizes and colors provided, generate size x color matrix
    if payload.sizes and payload.colors:
        insert_var = text("""
            INSERT INTO product_variants (
                id, tenant_id, product_id, sku, title, option_values,
                price, is_active, created_at, updated_at
            ) VALUES (
                :id, :tenant_id, :product_id, :sku, :title, :opts::jsonb,
                :price, true, now(), now()
            );
        """)
        for color in payload.colors:
            for size in payload.sizes:
                var_id = uuid.uuid4()
                sku = f"{prefix}-{color[:2]}-{size}".upper()
                var_title = f"{payload.title} - {color} / {size}"
                opts = f'{{"size": "{size}", "color": "{color}"}}'
                await session.execute(
                    insert_var,
                    {
                        "id": var_id,
                        "tenant_id": tid,
                        "product_id": product_id,
                        "sku": sku,
                        "title": var_title,
                        "opts": opts,
                        "price": payload.base_price,
                    },
                )
                created_variants.append(
                    {
                        "id": str(var_id),
                        "sku": sku,
                        "size": size,
                        "color": color,
                    }
                )

    await session.flush()
    return {
        "id": str(product_id),
        "title": payload.title,
        "slug": unique_slug,
        "variants_created": len(created_variants),
        "variants": created_variants,
    }


@router.get("/products/{product_id}")
async def get_apparel_product_detail(
    product_id: uuid.UUID,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get full details of an apparel product including all size/color variants."""
    tid = str(tenant_ctx.tenant_id)
    p_sql = text("""
        SELECT p.id, p.title, p.slug, p.description, p.category_id, c.name as category_name,
               p.season, p.material, p.status, p.attributes
        FROM products p
        LEFT JOIN categories c ON c.id = p.category_id
        WHERE p.id = :id AND p.tenant_id = :tenant_id;
    """)
    p_res = await session.execute(p_sql, {"id": product_id, "tenant_id": tid})
    p_row = p_res.fetchone()
    if not p_row:
        raise HTTPException(status_code=404, detail="المنتج غير موجود")

    v_sql = text("""
        SELECT v.id, v.sku, v.title, v.price, v.option_values->>'size' as size,
               v.option_values->>'color' as color,
               COALESCE((
                   SELECT b.on_hand - b.quarantined - b.reserved
                   FROM inventory_balances b
                   WHERE b.tenant_id = :tenant_id AND b.variant_id = v.id
                   LIMIT 1
               ), 0) as stock_quantity
        FROM product_variants v
        WHERE v.product_id = :id AND v.tenant_id = :tenant_id
        ORDER BY v.created_at ASC;
    """)
    v_res = await session.execute(v_sql, {"id": product_id, "tenant_id": tid})
    variants = []
    for vr in v_res.fetchall():
        variants.append(
            {
                "id": str(vr[0]),
                "sku": vr[1],
                "barcode": vr[1],
                "title": vr[2],
                "price": float(vr[3]),
                "size": vr[4],
                "color": vr[5],
                "stock_quantity": int(vr[6]),
            }
        )

    return {
        "id": str(p_row[0]),
        "title": p_row[1],
        "slug": p_row[2],
        "description": p_row[3],
        "category_id": str(p_row[4]) if p_row[4] else None,
        "category_name": p_row[5],
        "season": p_row[6],
        "material": p_row[7],
        "status": p_row[8],
        "attributes": p_row[9] or {},
        "variants": variants,
    }


@router.put("/products/{product_id}")
async def update_apparel_product(
    product_id: uuid.UUID,
    payload: ProductUpdateIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update garment product attributes."""
    tid = str(tenant_ctx.tenant_id)
    fields = []
    params: dict[str, Any] = {"id": product_id, "tenant_id": tid}

    if payload.title is not None:
        fields.append("title = :title")
        params["title"] = payload.title
    if payload.season is not None:
        fields.append("season = :season")
        params["season"] = payload.season
    if payload.material is not None:
        fields.append("material = :material")
        params["material"] = payload.material
    if payload.description is not None:
        fields.append("description = :description")
        params["description"] = payload.description
    if payload.category_id is not None:
        fields.append("category_id = :cat_id")
        params["cat_id"] = payload.category_id

    if not fields:
        return {"updated": False}

    fields.append("updated_at = now()")
    sql = text(f"""
        UPDATE products
        SET {", ".join(fields)}
        WHERE id = :id AND tenant_id = :tenant_id;
    """)
    await session.execute(sql, params)
    await session.flush()
    return {"updated": True}


@router.delete("/products/{product_id}")
async def archive_apparel_product(
    product_id: uuid.UUID,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Archive an apparel product."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        UPDATE products
        SET status = 'archived', updated_at = now()
        WHERE id = :id AND tenant_id = :tenant_id;
    """)
    await session.execute(sql, {"id": product_id, "tenant_id": tid})
    await session.flush()
    return {"archived": True}
