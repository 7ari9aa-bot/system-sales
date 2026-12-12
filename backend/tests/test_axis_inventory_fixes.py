"""Axis-inventory fix round regressions (INV-01..06, 07/08/10/11/12/15/18/21/27).

Each test names the defect it locks: stock/money corruption reachable through
document lifecycles that bypassed each other.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.catalog.apparel.options import DEFAULT_SIZE_SETS
from app.modules.catalog.service import CatalogService
from app.modules.errors import ConflictError, ValidationError
from app.modules.inventory.service import InventoryService
from app.modules.inventory.services._common import (
    MANUAL_MOVEMENT_REASONS,
    MOVEMENT_REASON_PATTERN,
    _positive_int,
)
from app.modules.orders.errors import InsufficientStockError
from app.modules.purchasing.service import (
    GoodsReceiptService,
    PurchaseService,
    SupplierPaymentService,
    SupplierReturnService,
    SupplierService,
)

D = Decimal


async def _supplier(db, ctx, name=None):
    return await SupplierService.create(
        db, ctx.tenant_id, name=name or f"مورد {uuid.uuid4().hex[:6]}"
    )


async def _variant(db, ctx):
    product = await CatalogService.create_product(
        db, ctx.tenant_id, title="بنطلون", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.add_variant(db, ctx.tenant_id, product.id, price="200.00")


async def _po(db, ctx, sup, var, qty=100, cost="10.00", receive=False):
    return await PurchaseService.create(
        db,
        ctx.tenant_id,
        supplier_id=sup.id,
        lines=[{"variant_id": str(var.id), "quantity": qty, "unit_cost": cost}],
        receive_now=receive,
    )


async def _gr(db, ctx, po, qty, condition="good", cost="10.00"):
    line = (await PurchaseService._lines_in(db, ctx.tenant_id, po.id))[0]
    return await GoodsReceiptService.create(
        db,
        ctx.tenant_id,
        purchase_order_id=po.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(line.variant_id),
                "quantity": qty,
                "unit_cost": cost,
                "condition": condition,
            }
        ],
    )


async def _on_hand(db, ctx, var):
    return await InventoryService.total_on_hand(db, ctx.tenant_id, var.id)


# INV-01: partial GR (40/100) -> direct receive moves only the remaining 60.
async def test_direct_receive_after_partial_goods_receipt_does_not_double_count(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=100)
    gr = await _gr(db, tenant_ctx, po, 40)
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    assert await _on_hand(db, tenant_ctx, var) == 40
    await PurchaseService.receive(db, tenant_ctx.tenant_id, po.id)
    assert await _on_hand(db, tenant_ctx, var) == 100
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, po.id))[0]
    assert line.quantity_received == 100


# INV-02: two drafts for the full quantity — the second post is refused.
async def test_second_draft_goods_receipt_cannot_over_receive(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=50)
    first = await _gr(db, tenant_ctx, po, 50)
    second = await _gr(db, tenant_ctx, po, 50)
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, first.id)
    with pytest.raises(ConflictError):
        await GoodsReceiptService.post(db, tenant_ctx.tenant_id, second.id)
    assert await _on_hand(db, tenant_ctx, var) == 50


# INV-02/03: a receipt drafted before cancellation cannot post after it, and
# cancelling a partially received order is refused (payable must not vanish).
async def test_cancelled_order_receipt_cannot_post_and_partial_cancel_refused(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=50)
    gr = await _gr(db, tenant_ctx, po, 50)
    await PurchaseService.cancel(db, tenant_ctx.tenant_id, po.id)
    with pytest.raises(ConflictError):
        await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    assert await _on_hand(db, tenant_ctx, var) == 0

    po2 = await _po(db, tenant_ctx, sup, var, qty=50)
    gr2 = await _gr(db, tenant_ctx, po2, 20)
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr2.id)
    with pytest.raises(ConflictError):
        await PurchaseService.cancel(db, tenant_ctx.tenant_id, po2.id)
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, sup.id)
    assert statement["balance"] == D("200.00")


# INV-07: rejected units are not owed; GR price is what is owed.
async def test_statement_excludes_rejected_and_uses_receipt_cost(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=100, cost="10.00")
    line = (await PurchaseService._lines_in(db, tenant_ctx.tenant_id, po.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=po.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 100,
                "unit_cost": "12.00",
                "condition": "good",
            }
        ],
    )
    # second draft for the reject leg would over-receive; use one receipt with
    # two conditions via a fresh order instead
    await GoodsReceiptService.cancel(db, tenant_ctx.tenant_id, gr.id)
    gr = await GoodsReceiptService.create(
        db,
        tenant_ctx.tenant_id,
        purchase_order_id=po.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(var.id),
                "quantity": 80,
                "unit_cost": "12.00",
                "condition": "good",
            }
        ],
    )
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    gr2 = await _gr(db, tenant_ctx, po, 20, condition="reject", cost="12.00")
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr2.id)
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, sup.id)
    assert statement["total_supplied"] == D("960.00")  # 80 x 12, rejected 20 not owed
    assert statement["balance"] == D("960.00")


# INV-07/10: cash return is an asset, debt stays full (no double count);
# partial delivery is payable; reversal works.
async def test_cash_return_settles_and_partial_is_payable_and_reversal(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=100, cost="10.00")
    gr = await _gr(db, tenant_ctx, po, 40)
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    payment = await SupplierPaymentService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=sup.id,
        amount="400.00",
        method="bank_transfer",
        purchase_order_id=po.id,
    )
    with pytest.raises(ConflictError):
        await SupplierPaymentService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=sup.id,
            amount="1.00",
            method="bank_transfer",
            purchase_order_id=po.id,
        )
    await SupplierPaymentService.reverse(db, tenant_ctx.tenant_id, payment.id)
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, sup.id)
    assert statement["paid"] == D("0.00") and statement["balance"] == D("400.00")

    ret = await SupplierReturnService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=sup.id,
        lines=[{"variant_id": str(var.id), "quantity": 10}],
        settlement="cash",
        purchase_order_id=po.id,
    )
    await SupplierReturnService.accept(db, tenant_ctx.tenant_id, ret.id)
    statement = await SupplierService.statement(db, tenant_ctx.tenant_id, sup.id)
    assert statement["cash_returns"] == D("100.00")
    # Cash in hand + full debt: subtracting both double-counted the return.
    assert statement["balance"] == D("400.00")


# INV-08: return against partially received order capped at what arrived.
async def test_return_against_partial_order_capped_at_arrived(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=100)
    gr = await _gr(db, tenant_ctx, po, 30)
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    with pytest.raises(ConflictError):
        await SupplierReturnService.create(
            db,
            tenant_ctx.tenant_id,
            supplier_id=sup.id,
            lines=[{"variant_id": str(var.id), "quantity": 31}],
            settlement="credit",
            purchase_order_id=po.id,
        )


# INV-04: hand-written movements may only be adjustment/damage.
def test_manual_movement_reasons_are_adjustment_and_damage_only():
    assert MANUAL_MOVEMENT_REASONS == frozenset({"adjustment", "damage"})
    import re

    for forged in ("purchase", "sale", "return", "transfer_in", "transfer_out"):
        assert not re.fullmatch(MOVEMENT_REASON_PATTERN, forged)


# INV-18: strict quantity + adjust to zero.
def test_positive_int_is_strict():
    for bad in (1.9, True, "1.5", "1e3"):
        with pytest.raises(ValueError):
            _positive_int(bad)
    assert _positive_int(3) == 3 and _positive_int("4") == 4


async def test_adjust_to_zero_and_quarantine_invariant(db, tenant_ctx):
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=10, receive=True)
    wh_id = po.warehouse_id
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        var.id,
        wh_id,
        direction="adjust",
        quantity=0,
        reason="adjustment",
    )
    assert await _on_hand(db, tenant_ctx, var) == 0

    # Quarantined subset: selling below the quarantined count is refused.
    po2 = await _po(db, tenant_ctx, sup, var, qty=10)
    gr = await _gr(db, tenant_ctx, po2, 10, condition="quarantine")
    await GoodsReceiptService.post(db, tenant_ctx.tenant_id, gr.id)
    with pytest.raises(InsufficientStockError):
        await InventoryService.move(
            db,
            tenant_ctx.tenant_id,
            var.id,
            wh_id,
            direction="out",
            quantity=1,
            reason="sale",
        )
    # Damage write-off consumes quarantine first and keeps the invariant.
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        var.id,
        wh_id,
        direction="out",
        quantity=4,
        reason="damage",
    )
    balance = await InventoryService.get_balance(db, tenant_ctx.tenant_id, var.id, wh_id)
    assert balance.on_hand == 6 and balance.quarantined == 6


# INV-11: duplicate transfer lines aggregate; partial ship can ship the rest.
async def test_transfer_duplicate_lines_and_partial_ship_remainder(db, tenant_ctx):
    from app.modules.inventory.services.transfers import TransferServiceMixin
    from app.modules.inventory.services.warehouses import WarehouseService

    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    po = await _po(db, tenant_ctx, sup, var, qty=20, receive=True)
    other = await WarehouseService.create(
        db, tenant_ctx.tenant_id, name="فرع", code=f"B-{uuid.uuid4().hex[:6]}"
    )
    transfer = await TransferServiceMixin.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=po.warehouse_id,
        to_warehouse_id=other.id,
        lines=[{"variant_id": str(var.id), "quantity": 10}],
    )
    with pytest.raises(ValidationError):
        await TransferServiceMixin.ship_transfer(
            db,
            tenant_ctx.tenant_id,
            transfer.id,
            lines=[
                {"variant_id": str(var.id), "quantity": 6},
                {"variant_id": str(var.id), "quantity": 6},
            ],
        )
    await TransferServiceMixin.ship_transfer(
        db,
        tenant_ctx.tenant_id,
        transfer.id,
        lines=[{"variant_id": str(var.id), "quantity": 4}],
    )
    receipt = await TransferServiceMixin.receive_transfer(db, tenant_ctx.tenant_id, transfer.id)
    refreshed = await TransferServiceMixin.get_transfer(db, tenant_ctx.tenant_id, transfer.id)
    assert refreshed.status == "partially_received"  # not completed: 6 still to ship
    await TransferServiceMixin.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)
    await TransferServiceMixin.receive_transfer(db, tenant_ctx.tenant_id, transfer.id)
    refreshed = await TransferServiceMixin.get_transfer(db, tenant_ctx.tenant_id, transfer.id)
    assert refreshed.status == "completed"
    assert receipt is not None


# INV-15/21/27 small obvious fixes.
def test_pants_and_abaya_size_sets_exist():
    assert DEFAULT_SIZE_SETS["pants"] == ["28", "30", "32", "34", "36", "38", "40", "42", "44"]
    assert DEFAULT_SIZE_SETS["abaya"] == ["52", "54", "56", "58", "60"]


async def test_supplier_rename_cannot_duplicate(db, tenant_ctx):
    first = await _supplier(db, tenant_ctx, name="النور")
    second = await _supplier(db, tenant_ctx, name="السلام")
    with pytest.raises(ConflictError):
        await SupplierService.update(db, tenant_ctx.tenant_id, second.id, name="النور")
    assert first.id != second.id


async def test_product_update_refuses_foreign_taxonomy(db, tenant_ctx):
    var = await _variant(db, tenant_ctx)
    with pytest.raises(ValidationError):
        await CatalogService.update_product(
            db, tenant_ctx.tenant_id, var.product_id, category_id=uuid.uuid4()
        )
