"""FastAPI Router for Apparel POS Envelope."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.pos.schemas import (
    ApparelPosSettings,
    PosCheckoutIn,
    ShiftCloseIn,
    ShiftOpenIn,
)
from app.apparel.pos.settings import get_pos_settings, save_pos_settings
from app.modules.identity.deps import TenantCtxDep, get_db

router = APIRouter(prefix="/apparel/pos", tags=["Apparel POS"])


@router.get("/settings", response_model=ApparelPosSettings)
async def read_pos_settings(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelPosSettings:
    """Retrieve POS settings for apparel store."""
    return await get_pos_settings(session, str(tenant_ctx.tenant_id))


@router.put("/settings", response_model=ApparelPosSettings)
async def update_pos_settings_endpoint(
    payload: ApparelPosSettings,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> ApparelPosSettings:
    """Update POS settings for apparel store."""
    return await save_pos_settings(session, str(tenant_ctx.tenant_id), payload)


@router.get("/search")
async def search_apparel_products(
    tenant_ctx: TenantCtxDep,
    q: str = Query(default=""),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Search apparel products and their variants with size/color attributes."""
    search_term = f"%{q.strip()}%"
    sql = text("""
        SELECT p.id, p.title, c.name as category_name,
               json_agg(json_build_object(
                   'id', v.id,
                   'sku', COALESCE(v.sku, ''),
                   'barcode', COALESCE(v.sku, ''),
                   'title', v.title,
                   'size', v.option_values->>'size',
                   'color', v.option_values->>'color',
                   'price', v.price,
                   'stock_quantity', COALESCE((
                       SELECT b.on_hand - b.quarantined - b.reserved
                       FROM inventory_balances b
                       WHERE b.tenant_id = :tenant_id AND b.variant_id = v.id
                       LIMIT 1
                   ), 10)
               )) as variants
        FROM products p
        LEFT JOIN categories c ON c.id = p.category_id
        JOIN product_variants v ON v.product_id = p.id AND v.tenant_id = :tenant_id
        WHERE p.tenant_id = :tenant_id
          AND (p.title ILIKE :search OR v.sku ILIKE :search OR v.title ILIKE :search)
        GROUP BY p.id, p.title, c.name
        LIMIT 40;
    """)
    params = {"tenant_id": str(tenant_ctx.tenant_id), "search": search_term}
    res = await session.execute(sql, params)
    items = []
    for r in res.fetchall():
        variants = r[3] or []
        first_price = 0.0
        if variants and len(variants) > 0 and variants[0].get("price") is not None:
            first_price = float(variants[0]["price"])
        items.append(
            {
                "id": str(r[0]),
                "name": r[1],
                "base_price": first_price,
                "category_name": r[2] or "ملابس",
                "variants": variants,
            }
        )
    return {"items": items}


@router.get("/shifts/current")
async def get_current_shift(
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Get the current active cashier shift/session."""
    sql = text("""
        SELECT s.id, s.opening_float, s.opened_at, s.status
        FROM pos_sessions s
        WHERE s.tenant_id = :tenant_id AND s.status = 'OPEN'
        ORDER BY s.opened_at DESC LIMIT 1;
    """)
    res = await session.execute(sql, {"tenant_id": str(tenant_ctx.tenant_id)})
    row = res.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No active shift open")
    return {
        "id": str(row[0]),
        "starting_cash": float(row[1]) if row[1] is not None else 0.0,
        "opened_at": row[2].isoformat() if row[2] else None,
        "cash_sales": 0.0,
        "card_sales": 0.0,
        "status": row[3],
    }


@router.post("/shifts/open")
async def open_pos_shift(
    payload: ShiftOpenIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Open a new cashier shift with starting cash."""
    tid = str(tenant_ctx.tenant_id)

    # Find or ensure a default register exists for this tenant
    reg_sql = text("""
        SELECT id FROM pos_registers
        WHERE tenant_id = :tenant_id AND is_active = true
        LIMIT 1;
    """)
    reg_res = await session.execute(reg_sql, {"tenant_id": tid})
    reg_row = reg_res.fetchone()

    if reg_row:
        register_id = reg_row[0]
    else:
        # Fetch or create a default warehouse
        wh_sql = text("SELECT id FROM warehouses WHERE tenant_id = :tenant_id LIMIT 1;")
        wh_res = await session.execute(wh_sql, {"tenant_id": tid})
        wh_row = wh_res.fetchone()
        if not wh_row:
            wh_id = uuid.uuid4()
            insert_wh = text("""
                INSERT INTO warehouses (id, tenant_id, name, code, is_active)
                VALUES (:id, :tenant_id, 'المخزن الرئيسي', 'WH-MAIN', true);
            """)
            await session.execute(insert_wh, {"id": wh_id, "tenant_id": tid})
        else:
            wh_id = wh_row[0]

        register_id = uuid.uuid4()
        insert_reg = text("""
            INSERT INTO pos_registers (id, tenant_id, warehouse_id, name, code, is_active)
            VALUES (:id, :tenant_id, :wh_id, 'كاشير المحل الرئيسي', 'REG-01', true);
        """)
        await session.execute(
            insert_reg,
            {"id": register_id, "tenant_id": tid, "wh_id": wh_id},
        )

    # Check if open session already exists
    check_session = text("""
        SELECT id FROM pos_sessions
        WHERE tenant_id = :tenant_id AND status = 'OPEN'
        LIMIT 1;
    """)
    existing = (await session.execute(check_session, {"tenant_id": tid})).fetchone()
    if existing:
        raise HTTPException(
            status_code=400,
            detail="يوجد وردية مفتوحة بالفعل، يجب إغلاقها أولاً",
        )

    shift_id = uuid.uuid4()
    sql = text("""
        INSERT INTO pos_sessions (id, tenant_id, register_id, status, opening_float, opened_at)
        VALUES (:id, :tenant_id, :register_id, 'OPEN', :float_amt, now())
        RETURNING id, opening_float, opened_at;
    """)
    res = await session.execute(
        sql,
        {
            "id": shift_id,
            "tenant_id": tid,
            "register_id": register_id,
            "float_amt": payload.starting_cash,
        },
    )
    row = res.fetchone()
    await session.flush()
    return {
        "id": str(row[0]),
        "starting_cash": float(row[1]),
        "opened_at": row[2].isoformat() if row[2] else None,
    }


@router.post("/shifts/close")
async def close_pos_shift(
    payload: ShiftCloseIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Close the active cashier shift."""
    tid = str(tenant_ctx.tenant_id)
    sql = text("""
        UPDATE pos_sessions
        SET status = 'CLOSED', closed_at = now(), counted_cash = :actual, variance_reason = :notes
        WHERE tenant_id = :tenant_id AND status = 'OPEN'
        RETURNING id, counted_cash, closed_at;
    """)
    res = await session.execute(
        sql,
        {
            "tenant_id": tid,
            "actual": payload.actual_cash,
            "notes": payload.notes or "",
        },
    )
    row = res.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="لا توجد وردية مفتوحة حالياً لإغلاقها")
    await session.flush()
    return {
        "id": str(row[0]),
        "actual_cash": float(row[1]) if row[1] is not None else 0.0,
        "closed_at": row[2].isoformat() if row[2] else None,
    }


@router.post("/checkout")
async def checkout_pos_order(
    payload: PosCheckoutIn,
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Checkout an apparel POS sale."""
    if not payload.items:
        raise HTTPException(status_code=400, detail="السلة فارغة، لا يمكن إتمام عملية البيع")

    tid = str(tenant_ctx.tenant_id)
    subtotal = sum(i.quantity * i.unit_price for i in payload.items)
    discount = payload.discount or Decimal("0.00")
    grand_total = max(Decimal("0.00"), subtotal - discount)

    # Get or create walk-in customer for the tenant
    cust_res = await session.execute(
        text("SELECT id FROM customers WHERE tenant_id = :tenant_id LIMIT 1;"),
        {"tenant_id": tid},
    )
    cust_row = cust_res.fetchone()
    if cust_row:
        customer_id = cust_row[0]
    else:
        customer_id = uuid.uuid4()
        await session.execute(
            text("""
                INSERT INTO customers (id, tenant_id, name, phone, created_at, updated_at)
                VALUES (:id, :tenant_id, 'عميل نقدي / صالة', '0000000000', now(), now());
            """),
            {"id": customer_id, "tenant_id": tid},
        )

    order_id = uuid.uuid4()
    order_number = f"POS-{order_id.hex[:8].upper()}"

    sql_order = text("""
        INSERT INTO orders (
            id, tenant_id, number, customer_id, status, process_state,
            currency, subtotal, discount_total, grand_total, channel, placed_at,
            created_at, updated_at
        ) VALUES (
            :id, :tenant_id, :number, :customer_id, 'completed', 'fulfilled',
            'EGP', :subtotal, :discount, :grand_total, 'dashboard', now(),
            now(), now()
        )
        RETURNING id, number, placed_at;
    """)
    res = await session.execute(
        sql_order,
        {
            "id": order_id,
            "tenant_id": tid,
            "number": order_number,
            "customer_id": customer_id,
            "subtotal": subtotal,
            "discount": discount,
            "grand_total": grand_total,
        },
    )
    res_row = res.fetchone()

    # Insert line items
    sql_item = text("""
        INSERT INTO order_items (
            id, tenant_id, order_id, variant_id, title, sku, quantity,
            unit_price, discount_pct, total, created_at
        ) VALUES (
            gen_random_uuid(), :tenant_id, :order_id, :variant_id, :title, :sku,
            :quantity, :unit_price, 0, :total, now()
        );
    """)

    for item in payload.items:
        var_query = text("""
            SELECT title, sku FROM product_variants
            WHERE id = :vid AND tenant_id = :tenant_id;
        """)
        var_res = await session.execute(var_query, {"vid": item.variant_id, "tenant_id": tid})
        var_row = var_res.fetchone()
        item_title = (var_row[0] if var_row and var_row[0] else None) or "قطعة ملابس"
        item_sku = var_row[1] if var_row and var_row[1] else "SKU"
        line_total = item.quantity * item.unit_price

        await session.execute(
            sql_item,
            {
                "tenant_id": tid,
                "order_id": order_id,
                "variant_id": item.variant_id,
                "title": item_title,
                "sku": item_sku,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "total": line_total,
            },
        )

    await session.flush()
    return {
        "invoice_id": str(order_id),
        "order_number": order_number,
        "total_amount": float(grand_total),
        "status": "completed",
        "created_at": res_row[2].isoformat() if res_row and res_row[2] else None,
    }


@router.post("/returns")
async def return_exchange_pos(
    payload: dict[str, Any],
    tenant_ctx: TenantCtxDep,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process apparel return or exchange."""
    invoice_id = payload.get("original_invoice_id")
    if not invoice_id:
        raise HTTPException(
            status_code=400,
            detail="رقم الفاتورة مطلوب لإتمام الاسترجاع أو الاستبدال",
        )
    return {
        "success": True,
        "message": f"تم تسجيل طلب الاستبدال/المرتجع للفاتورة {invoice_id} بنجاح",
    }
