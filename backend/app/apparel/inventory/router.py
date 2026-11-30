"""FastAPI Router for Apparel Inventory Envelope."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.inventory.schemas import (
    ApparelInventorySettings,
    StockAdjustmentIn,
)
from app.apparel.inventory.settings import (
    get_inventory_settings,
    save_inventory_settings,
)
from app.modules.identity.deps import TenantCtxDep, get_db

router = APIRouter(prefix="/apparel/inventory", tags=["Apparel Inventory"])


@router.get("/settings", response_model=ApparelInventorySettings)
async def read_inventory_settings(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelInventorySettings:
    """Retrieve inventory settings for apparel store."""
    return await get_inventory_settings(session, str(tenant_ctx.tenant_id))


@router.put("/settings", response_model=ApparelInventorySettings)
async def update_inventory_settings_endpoint(
    payload: ApparelInventorySettings,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelInventorySettings:
    """Update inventory settings for apparel store."""
    return await save_inventory_settings(session, str(tenant_ctx.tenant_id), payload)


@router.get("/warehouses")
async def list_warehouses(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List store warehouses/branches."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        SELECT id, name, code, is_active
        FROM warehouses
        WHERE tenant_id = :tenant_id AND is_active = true
        ORDER BY name ASC;
    """)
    res = await session.execute(sql, {"tenant_id": tid})
    warehouses = [
        {"id": str(r[0]), "name": r[1], "code": r[2], "is_active": r[3]} for r in res.fetchall()
    ]
    if not warehouses:
        # Default warehouse if none exists yet
        wh_id = uuid.uuid4()
        ins = text("""
            INSERT INTO warehouses (id, tenant_id, name, code, is_active)
            VALUES (:id, :tenant_id, 'المخزن الرئيسي', 'WH-MAIN', true)
            RETURNING id, name, code, is_active;
        """)
        r = (await session.execute(ins, {"id": wh_id, "tenant_id": tid})).fetchone()
        await session.flush()
        warehouses = [{"id": str(r[0]), "name": r[1], "code": r[2], "is_active": r[3]}]
    return {"items": warehouses}


@router.get("/balances")
async def list_apparel_balances(
    tenant_ctx: TenantCtxDep,
    q: str = Query(default=""),
    warehouse_id: uuid.UUID | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    size: str | None = Query(default=None),
    color: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List stock balances for all apparel garments per size and color."""
    tid = str(tenant_ctx.tenant_id)
    search_term = f"%{q.strip()}%"
    settings = await get_inventory_settings(session, tid)
    threshold = settings.low_stock_threshold_per_size

    sql = text("""
        SELECT v.id as variant_id, p.id as product_id, p.title as product_title,
               v.option_values->>'size' as size,
               v.option_values->>'color' as color,
               v.sku, v.price,
               w.id as warehouse_id, w.name as warehouse_name,
               COALESCE(b.on_hand, 0) as on_hand,
               COALESCE(b.reserved, 0) as reserved,
               COALESCE(b.quarantined, 0) as quarantined,
               (COALESCE(b.on_hand, 0) - COALESCE(b.quarantined, 0) - COALESCE(b.reserved, 0))
                   as available
        FROM product_variants v
        JOIN products p ON p.id = v.product_id AND p.tenant_id = :tenant_id
        CROSS JOIN warehouses w
        LEFT JOIN inventory_balances b ON b.tenant_id = :tenant_id
                                      AND b.variant_id = v.id
                                      AND b.warehouse_id = w.id
        WHERE v.tenant_id = :tenant_id
          AND w.tenant_id = :tenant_id
          AND w.is_active = true
          AND (:warehouse_id IS NULL OR w.id = :warehouse_id)
          AND (:size IS NULL OR v.option_values->>'size' = :size)
          AND (:color IS NULL OR v.option_values->>'color' = :color)
          AND (:search = '%%' OR p.title ILIKE :search OR v.sku ILIKE :search)
        ORDER BY p.title ASC, v.created_at ASC
        LIMIT 200;
    """)

    params = {
        "tenant_id": tid,
        "warehouse_id": warehouse_id,
        "size": size,
        "color": color,
        "search": search_term,
    }
    res = await session.execute(sql, params)
    items = []
    for r in res.fetchall():
        on_hand = int(r[9])
        reserved = int(r[10])
        available = int(r[12])
        is_low = available <= threshold

        if low_stock_only and not is_low:
            continue

        items.append(
            {
                "variant_id": str(r[0]),
                "product_id": str(r[1]),
                "product_title": r[2],
                "size": r[3],
                "color": r[4],
                "sku": r[5] or "",
                "barcode": r[5] or "",
                "price": float(r[6]),
                "warehouse_id": str(r[7]),
                "warehouse_name": r[8],
                "on_hand": on_hand,
                "reserved": reserved,
                "available": available,
                "is_low_stock": is_low,
            }
        )

    return {"items": items, "threshold": threshold}


@router.post("/adjustments")
async def adjust_stock_balance(
    payload: StockAdjustmentIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Adjust inventory stock balance for a variant."""
    tid = str(tenant_ctx.tenant_id)

    # Determine warehouse
    wh_id = payload.warehouse_id
    if not wh_id:
        wh_row = (
            await session.execute(
                text("SELECT id FROM warehouses WHERE tenant_id = :tenant_id LIMIT 1;"),
                {"tenant_id": tid},
            )
        ).fetchone()
        if not wh_row:
            raise HTTPException(status_code=400, detail="لا يوجد مخزن متاح للتسوية")
        wh_id = wh_row[0]

    # Check current balance
    bal_row = (
        await session.execute(
            text("""
            SELECT id, on_hand FROM inventory_balances
            WHERE tenant_id = :tenant_id AND warehouse_id = :wh_id AND variant_id = :vid
            LIMIT 1;
        """),
            {"tenant_id": tid, "wh_id": wh_id, "vid": payload.variant_id},
        )
    ).fetchone()

    current_on_hand = bal_row[1] if bal_row else 0
    if payload.adjustment_type == "set":
        new_on_hand = payload.quantity
        diff = new_on_hand - current_on_hand
    elif payload.adjustment_type == "add":
        diff = payload.quantity
        new_on_hand = current_on_hand + diff
    elif payload.adjustment_type == "subtract":
        diff = -payload.quantity
        new_on_hand = max(0, current_on_hand + diff)
    else:
        raise HTTPException(status_code=400, detail="نوع التسوية غير صالح")

    if bal_row:
        await session.execute(
            text("""
                UPDATE inventory_balances
                SET on_hand = :new_qty, updated_at = now()
                WHERE id = :id;
            """),
            {"id": bal_row[0], "new_qty": new_on_hand},
        )
    else:
        await session.execute(
            text("""
                INSERT INTO inventory_balances (
                    id, tenant_id, warehouse_id, variant_id, on_hand,
                    reserved, quarantined, created_at, updated_at
                ) VALUES (
                    gen_random_uuid(), :tenant_id, :wh_id, :vid, :new_qty,
                    0, 0, now(), now()
                );
            """),
            {"tenant_id": tid, "wh_id": wh_id, "vid": payload.variant_id, "new_qty": new_on_hand},
        )

    # Record ledger movement
    direction = "in" if diff >= 0 else "out"
    await session.execute(
        text("""
            INSERT INTO inventory_movements (
                id, tenant_id, variant_id, warehouse_id, direction,
                quantity, reason, balance_after, created_at
            ) VALUES (
                gen_random_uuid(), :tenant_id, :vid, :wh_id, :direction,
                :qty, 'adjustment', :bal_after, now()
            );
        """),
        {
            "tenant_id": tid,
            "vid": payload.variant_id,
            "wh_id": wh_id,
            "direction": direction,
            "qty": abs(diff),
            "bal_after": new_on_hand,
        },
    )

    await session.flush()
    return {
        "success": True,
        "variant_id": str(payload.variant_id),
        "warehouse_id": str(wh_id),
        "on_hand": new_on_hand,
        "adjusted_by": diff,
    }


@router.get("/transfers")
async def list_transfers(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List stock transfers between warehouses."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        SELECT t.id, t.transfer_number, t.status, t.created_at,
               w1.name as from_wh, w2.name as to_wh,
               COALESCE((
                   SELECT COUNT(*) FROM inventory_transfer_items ti
                   WHERE ti.transfer_id = t.id
               ), 0) as item_count
        FROM inventory_transfers t
        JOIN warehouses w1 ON w1.id = t.from_warehouse_id
        JOIN warehouses w2 ON w2.id = t.to_warehouse_id
        WHERE t.tenant_id = :tenant_id
        ORDER BY t.created_at DESC
        LIMIT 50;
    """)
    try:
        res = await session.execute(sql, {"tenant_id": tid})
        items = [
            {
                "id": str(r[0]),
                "transfer_number": r[1],
                "status": r[2],
                "created_at": r[3].isoformat() if r[3] else None,
                "from_warehouse": r[4],
                "to_warehouse": r[5],
                "item_count": int(r[6]),
            }
            for r in res.fetchall()
        ]
        return {"items": items}
    except Exception:
        return {"items": []}
