"""FastAPI Router for Apparel Purchasing Envelope."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.purchasing.schemas import (
    ApparelPurchasingSettings,
    PurchaseOrderCreateIn,
    SupplierCreateIn,
)
from app.apparel.purchasing.settings import (
    get_purchasing_settings,
    save_purchasing_settings,
)
from app.modules.identity.deps import TenantCtxDep, get_db

router = APIRouter(prefix="/apparel/purchasing", tags=["Apparel Purchasing"])


@router.get("/settings", response_model=ApparelPurchasingSettings)
async def read_purchasing_settings(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelPurchasingSettings:
    """Retrieve purchasing settings for apparel store."""
    return await get_purchasing_settings(session, str(tenant_ctx.tenant_id))


@router.put("/settings", response_model=ApparelPurchasingSettings)
async def update_purchasing_settings_endpoint(
    payload: ApparelPurchasingSettings,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelPurchasingSettings:
    """Update purchasing settings for apparel store."""
    return await save_purchasing_settings(session, str(tenant_ctx.tenant_id), payload)


@router.get("/suppliers")
async def list_suppliers(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List apparel workshops and factories."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        SELECT id, name, company, contact_name, phone, city, status
        FROM suppliers
        WHERE tenant_id = :tenant_id AND status = 'active'
        ORDER BY name ASC;
    """)
    res = await session.execute(sql, {"tenant_id": tid})
    suppliers = [
        {
            "id": str(r[0]),
            "name": r[1],
            "company": r[2] or "",
            "contact_name": r[3] or "",
            "phone": r[4] or "",
            "city": r[5] or "",
            "status": r[6],
        }
        for r in res.fetchall()
    ]
    return {"items": suppliers}


@router.post("/suppliers", status_code=201)
async def create_supplier(
    payload: SupplierCreateIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new apparel supplier or factory."""
    tid = str(tenant_ctx.tenant_id)
    sup_id = uuid.uuid4()
    sql = text("""
        INSERT INTO suppliers (
            id, tenant_id, name, company, contact_name, phone, city,
            address, notes, status, created_at, updated_at
        ) VALUES (
            :id, :tenant_id, :name, :company, :contact, :phone, :city,
            :address, :notes, 'active', now(), now()
        )
        RETURNING id, name;
    """)
    res = await session.execute(
        sql,
        {
            "id": sup_id,
            "tenant_id": tid,
            "name": payload.name,
            "company": payload.company,
            "contact": payload.contact_name,
            "phone": payload.phone,
            "city": payload.city,
            "address": payload.address,
            "notes": payload.notes,
        },
    )
    row = res.fetchone()
    await session.flush()
    return {"id": str(row[0]), "name": row[1]}


@router.get("/orders")
async def list_purchase_orders(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List purchase orders from garment suppliers."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        SELECT po.id, po.number, s.name as supplier_name, w.name as warehouse_name,
               po.order_date, po.status, po.total,
               COALESCE((
                   SELECT COUNT(*) FROM purchase_order_lines pol
                   WHERE pol.purchase_order_id = po.id
               ), 0) as lines_count
        FROM purchase_orders po
        JOIN suppliers s ON s.id = po.supplier_id
        JOIN warehouses w ON w.id = po.warehouse_id
        WHERE po.tenant_id = :tenant_id
        ORDER BY po.created_at DESC
        LIMIT 100;
    """)
    res = await session.execute(sql, {"tenant_id": tid})
    items = []
    for r in res.fetchall():
        items.append(
            {
                "id": str(r[0]),
                "number": r[1],
                "supplier_name": r[2],
                "warehouse_name": r[3],
                "order_date": r[4].isoformat() if r[4] else None,
                "status": r[5],
                "total": float(r[6]),
                "lines_count": int(r[7]),
            }
        )
    return {"items": items}


@router.post("/orders", status_code=201)
async def create_purchase_order(
    payload: PurchaseOrderCreateIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new purchase order for garment size/color pieces."""
    if not payload.lines:
        raise HTTPException(status_code=400, detail="أمر الشراء لا يحتوي على أي بنود")

    tid = str(tenant_ctx.tenant_id)
    wh_id = payload.warehouse_id
    if not wh_id:
        wh_row = (
            await session.execute(
                text("SELECT id FROM warehouses WHERE tenant_id = :tenant_id LIMIT 1;"),
                {"tenant_id": tid},
            )
        ).fetchone()
        if not wh_row:
            raise HTTPException(status_code=400, detail="لا يوجد مخزن متاح")
        wh_id = wh_row[0]

    po_id = uuid.uuid4()
    po_number = f"PO-{po_id.hex[:8].upper()}"
    total = sum(Decimal(line.quantity) * line.unit_cost for line in payload.lines)

    sql_po = text("""
        INSERT INTO purchase_orders (
            id, tenant_id, number, supplier_id, warehouse_id, order_date,
            status, total, note, created_at, updated_at
        ) VALUES (
            :id, :tenant_id, :number, :supplier_id, :wh_id, :odate,
            'approved', :total, :note, now(), now()
        );
    """)
    await session.execute(
        sql_po,
        {
            "id": po_id,
            "tenant_id": tid,
            "number": po_number,
            "supplier_id": payload.supplier_id,
            "wh_id": wh_id,
            "odate": date.today(),
            "total": total,
            "note": payload.note,
        },
    )

    sql_line = text("""
        INSERT INTO purchase_order_lines (
            id, tenant_id, purchase_order_id, variant_id, quantity,
            quantity_received, unit_cost, line_total, position, created_at
        ) VALUES (
            gen_random_uuid(), :tenant_id, :po_id, :vid, :qty,
            0, :cost, :ltotal, :pos, now()
        );
    """)

    for idx, line in enumerate(payload.lines):
        line_total = Decimal(line.quantity) * line.unit_cost
        await session.execute(
            sql_line,
            {
                "tenant_id": tid,
                "po_id": po_id,
                "vid": line.variant_id,
                "qty": line.quantity,
                "cost": line.unit_cost,
                "ltotal": line_total,
                "pos": idx + 1,
            },
        )

    await session.flush()
    return {
        "id": str(po_id),
        "number": po_number,
        "total": float(total),
        "status": "approved",
    }


@router.post("/orders/{order_id}/receive")
async def receive_purchase_order(
    order_id: uuid.UUID,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Receive a purchase order and increment stock balances in inventory."""
    tid = str(tenant_ctx.tenant_id)
    po_row = (
        await session.execute(
            text("""
                SELECT warehouse_id, status FROM purchase_orders
                WHERE id = :id AND tenant_id = :tenant_id;
            """),
            {"id": order_id, "tenant_id": tid},
        )
    ).fetchone()
    if not po_row:
        raise HTTPException(status_code=404, detail="أمر الشراء غير موجود")
    if po_row[1] == "received":
        raise HTTPException(status_code=400, detail="تم استلام أمر الشراء مسبقاً")

    wh_id = po_row[0]

    # Fetch lines
    lines_res = await session.execute(
        text("""
            SELECT variant_id, quantity, unit_cost
            FROM purchase_order_lines
            WHERE purchase_order_id = :po_id AND tenant_id = :tenant_id;
        """),
        {"po_id": order_id, "tenant_id": tid},
    )

    for line in lines_res.fetchall():
        vid, qty, cost = line[0], line[1], line[2]
        # Update or insert into inventory_balances
        bal_row = (
            await session.execute(
                text("""
                SELECT id, on_hand FROM inventory_balances
                WHERE tenant_id = :tenant_id AND warehouse_id = :wh_id AND variant_id = :vid
                LIMIT 1;
            """),
                {"tenant_id": tid, "wh_id": wh_id, "vid": vid},
            )
        ).fetchone()

        if bal_row:
            new_on_hand = bal_row[1] + qty
            await session.execute(
                text("""
                    UPDATE inventory_balances
                    SET on_hand = :new_qty, updated_at = now()
                    WHERE id = :id;
                """),
                {"id": bal_row[0], "new_qty": new_on_hand},
            )
        else:
            new_on_hand = qty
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
                {"tenant_id": tid, "wh_id": wh_id, "vid": vid, "new_qty": new_on_hand},
            )

        # Record inventory ledger movement
        await session.execute(
            text("""
                INSERT INTO inventory_movements (
                    id, tenant_id, variant_id, warehouse_id, direction,
                    quantity, reason, balance_after, cost_value, created_at
                ) VALUES (
                    gen_random_uuid(), :tenant_id, :vid, :wh_id, 'in',
                    :qty, 'purchase', :bal_after, :cost, now()
                );
            """),
            {
                "tenant_id": tid,
                "vid": vid,
                "wh_id": wh_id,
                "qty": qty,
                "bal_after": new_on_hand,
                "cost": cost,
            },
        )

    # Mark PO as received
    await session.execute(
        text("""
            UPDATE purchase_orders
            SET status = 'received', received_at = now(), updated_at = now()
            WHERE id = :id AND tenant_id = :tenant_id;
        """),
        {"id": order_id, "tenant_id": tid},
    )

    await session.flush()
    return {"success": True, "message": "تم استلام البضاعة وزيادة أرصدة المخزون بنجاح"}
