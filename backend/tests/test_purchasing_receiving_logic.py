"""«وصلت بضاعة» receiving logic: optional/quick supplier, draft, partial.

The three acts the owner set (2026-12-15): a light product definition, goods
arriving as a quantity movement, and an optional supplier order. This file
locks the receiving act: goods may arrive with no supplier named (stock and
cost still recorded, no payable invented), a supplier typed quickly at
receiving time is found-or-created once, a draft moves nothing until it is
confirmed, and a partial receipt with damaged units leaves the rest open.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules.catalog.service import CatalogService
from app.modules.errors import ValidationError
from app.modules.inventory.service import InventoryService
from app.modules.purchasing.models import Supplier
from app.modules.purchasing.service import (
    CostService,
    GoodsReceiptService,
    PurchaseService,
    SupplierPaymentService,
    SupplierService,
)

D = Decimal


async def _variant(db, ctx):
    product = await CatalogService.create_product(
        db, ctx.tenant_id, title="تيشيرت قطن", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.add_variant(db, ctx.tenant_id, product.id, price="450.00")


async def _on_hand(db, ctx, var):
    return await InventoryService.total_on_hand(db, ctx.tenant_id, var.id)


def test_receiving_endpoints_are_idempotency_guarded() -> None:
    from app.core.idempotency import IDEMPOTENT_PATHS

    # Confirming a receipt and minting a quick supplier move stock/money
    # exactly once; both prefixes must replay instead of re-running.
    assert "/api/v1/goods-receipts" in IDEMPOTENT_PATHS
    assert "/api/v1/suppliers" in IDEMPOTENT_PATHS
    assert "/api/v1/purchase-orders" in IDEMPOTENT_PATHS


async def test_goods_arrive_with_no_supplier_stock_and_cost_recorded_no_payable(db, tenant_ctx):
    var = await _variant(db, tenant_ctx)
    po = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        lines=[{"variant_id": str(var.id), "quantity": 12, "unit_cost": "210.00"}],
        receive_now=True,
    )
    assert po.supplier_id is None
    assert po.status == "received"
    assert await _on_hand(db, tenant_ctx, var) == 12
    assert await CostService.get(db, tenant_ctx.tenant_id, var.id) == D("210.0000")
    # Nobody to pay: a payment naming some other supplier against this order
    # is refused for the real reason, not "another supplier".
    other = await SupplierService.create(db, tenant_ctx.tenant_id, name="مورد آخر")
    with pytest.raises(ValidationError, match="names no supplier"):
        await SupplierPaymentService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=other.id,
            amount="100.00",
            method="cash",
            purchase_order_id=po.id,
        )


async def test_quick_supplier_name_is_created_once_and_reused(db, tenant_ctx):
    var = await _variant(db, tenant_ctx)
    name = f"مصنع النور {uuid.uuid4().hex[:6]}"
    first = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_name=f"  {name}  ",
        lines=[{"variant_id": str(var.id), "quantity": 5, "unit_cost": "100.00"}],
        receive_now=True,
    )
    assert first.supplier_id is not None
    # The same name typed again (any case/spacing) is the same supplier:
    # a retry or a second delivery never splits the statement in two.
    second = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_name=name.upper(),
        lines=[{"variant_id": str(var.id), "quantity": 5, "unit_cost": "110.00"}],
        receive_now=True,
    )
    assert second.supplier_id == first.supplier_id
    rows = (
        (
            await db.execute(
                select(Supplier).where(
                    Supplier.tenant_id == tenant_ctx.tenant_id,
                    Supplier.id == first.supplier_id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, first.supplier_id)
    assert statement["balance"] == D("1050.00")


async def test_supplier_id_and_quick_name_together_are_refused(db, tenant_ctx):
    var = await _variant(db, tenant_ctx)
    sup = await SupplierService.create(db, tenant_ctx.tenant_id, name="مورد قائم")
    with pytest.raises(ValidationError, match="not both"):
        await PurchaseService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=sup.id,
            supplier_name="اسم آخر",
            lines=[{"variant_id": str(var.id), "quantity": 1, "unit_cost": "10.00"}],
        )


async def test_draft_moves_nothing_then_partial_receipt_with_damaged_units(db, tenant_ctx):
    var = await _variant(db, tenant_ctx)
    po = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_name="مورد الطلب",
        lines=[{"variant_id": str(var.id), "quantity": 100, "unit_cost": "10.00"}],
        receive_now=False,
    )
    # Draft (or auto-approved): ordered is not arrived.
    assert po.status in ("draft", "approved")
    assert await _on_hand(db, tenant_ctx, var) == 0
    assert await CostService.get(db, tenant_ctx.tenant_id, var.id) is None

    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, po.id))[0]
    # 60 good + 10 damaged (reject) of 100: 30 stay open, damaged never
    # enters stock and is never owed.
    # One delivery, one receipt: the same order line in two conditions.
    receipt = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=po.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 60,
                "unit_cost": "10.00",
                "condition": "good",
            },
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 10,
                "unit_cost": "10.00",
                "condition": "reject",
            },
        ],
    )
    assert await _on_hand(db, tenant_ctx, var) == 0  # a draft moves nothing
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, receipt.id)

    assert await _on_hand(db, tenant_ctx, var) == 60
    refreshed = await PurchaseService.get(db, tenant_ctx.tenant_id, po.id)
    assert refreshed.status == "partially_received"
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, po.id))[0]
    assert line.quantity_received == 70  # 60 in stock + 10 rejected, 30 open
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, po.supplier_id)
    assert statement["balance"] == D("600.00")  # rejected units are not owed
