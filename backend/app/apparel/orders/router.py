"""FastAPI Router for Apparel Orders Envelope."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.orders.schemas import (
    ApparelOrdersSettings,
    OrderStatusUpdateIn,
)
from app.apparel.orders.settings import get_orders_settings, save_orders_settings
from app.modules.identity.deps import TenantCtxDep, get_db

router = APIRouter(prefix="/apparel/orders", tags=["Apparel Orders"])


@router.get("/settings", response_model=ApparelOrdersSettings)
async def read_orders_settings(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelOrdersSettings:
    """Retrieve orders settings for apparel store."""
    return await get_orders_settings(session, str(tenant_ctx.tenant_id))


@router.put("/settings", response_model=ApparelOrdersSettings)
async def update_orders_settings_endpoint(
    payload: ApparelOrdersSettings,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelOrdersSettings:
    """Update orders settings for apparel store."""
    return await save_orders_settings(session, str(tenant_ctx.tenant_id), payload)


@router.get("")
async def list_apparel_orders(
    tenant_ctx: TenantCtxDep,
    q: str = Query(default=""),
    status: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List apparel orders with customer and total amounts."""
    tid = str(tenant_ctx.tenant_id)
    search_term = f"%{q.strip()}%"

    sql = text("""
        SELECT o.id, o.number, o.status, o.channel, o.grand_total, o.placed_at,
               c.name as customer_name, c.phone as customer_phone,
               (SELECT COUNT(*) FROM order_items oi WHERE oi.order_id = o.id) as items_count
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        WHERE o.tenant_id = :tenant_id
          AND (:status IS NULL OR o.status = :status)
          AND (:channel IS NULL OR o.channel = :channel)
          AND (
              :search = '%%'
              OR o.number ILIKE :search
              OR c.name ILIKE :search
              OR c.phone ILIKE :search
          )
        ORDER BY o.placed_at DESC NULLS LAST, o.created_at DESC
        LIMIT 100;
    """)

    params = {
        "tenant_id": tid,
        "status": status,
        "channel": channel,
        "search": search_term,
    }
    res = await session.execute(sql, params)
    items = []
    for r in res.fetchall():
        items.append(
            {
                "id": str(r[0]),
                "number": r[1],
                "status": r[2],
                "channel": r[3] or "كاشير / صالة",
                "grand_total": float(r[4]),
                "placed_at": r[5].isoformat() if r[5] else None,
                "customer_name": r[6] or "عميل نقدي",
                "customer_phone": r[7] or "",
                "items_count": int(r[8]),
            }
        )
    return {"items": items}


@router.get("/{order_id}")
async def get_apparel_order_detail(
    order_id: uuid.UUID,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get full details of an apparel order including size and color lines."""
    tid = str(tenant_ctx.tenant_id)
    sql_order = text("""
        SELECT o.id, o.number, o.customer_id, o.status, o.channel, o.currency,
               o.subtotal, o.discount_total, o.shipping_total, o.grand_total, o.placed_at,
               c.name as customer_name, c.phone as customer_phone
        FROM orders o
        LEFT JOIN customers c ON c.id = o.customer_id
        WHERE o.id = :id AND o.tenant_id = :tenant_id;
    """)
    res = await session.execute(sql_order, {"id": order_id, "tenant_id": tid})
    row = res.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="الطلب غير موجود")

    sql_items = text("""
        SELECT oi.id, oi.variant_id, oi.title, oi.sku, oi.quantity, oi.unit_price, oi.total,
               v.option_values->>'size' as size,
               v.option_values->>'color' as color
        FROM order_items oi
        LEFT JOIN product_variants v ON v.id = oi.variant_id
        WHERE oi.order_id = :order_id AND oi.tenant_id = :tenant_id;
    """)
    items_res = await session.execute(sql_items, {"order_id": order_id, "tenant_id": tid})
    items = []
    for ir in items_res.fetchall():
        items.append(
            {
                "id": str(ir[0]),
                "variant_id": str(ir[1]),
                "title": ir[2],
                "sku": ir[3],
                "quantity": int(ir[4]),
                "unit_price": float(ir[5]),
                "total": float(ir[6]),
                "size": ir[7],
                "color": ir[8],
            }
        )

    return {
        "id": str(row[0]),
        "number": row[1],
        "customer_id": str(row[2]),
        "status": row[3],
        "channel": row[4] or "كاشير / صالة",
        "currency": row[5] or "EGP",
        "subtotal": float(row[6]),
        "discount_total": float(row[7]),
        "shipping_total": float(row[8]),
        "grand_total": float(row[9]),
        "placed_at": row[10].isoformat() if row[10] else None,
        "customer_name": row[11] or "عميل نقدي",
        "customer_phone": row[12] or "",
        "items": items,
    }


@router.put("/{order_id}/status")
async def update_order_status(
    order_id: uuid.UUID,
    payload: OrderStatusUpdateIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Update apparel order status."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        UPDATE orders
        SET status = :status, updated_at = now()
        WHERE id = :id AND tenant_id = :tenant_id
        RETURNING id, status;
    """)
    res = await session.execute(sql, {"id": order_id, "tenant_id": tid, "status": payload.status})
    row = res.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="الطلب غير موجود")
    await session.flush()
    return {"id": str(row[0]), "status": row[1], "message": "تم تحديث حالة الطلب بنجاح"}
