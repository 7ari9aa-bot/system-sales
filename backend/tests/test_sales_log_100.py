"""Sales-log 100%: void ETA return receipt, collect remaining, price adjustment.

Each test asserts rows/money, not screens: the void's e-receipt context is a
return receipt linked to the original, a collection drops the invoice's own
remaining and enters the drawer, and a price adjustment refunds without
moving stock.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa

import app.core.model_registry  # noqa: F401
from app.modules.pos.eta_adapter import NotReady, build_context
from app.modules.pos.models import PosReceipt
from app.modules.pos.service import PosService
from app.modules.settings.service import SettingsService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_returns import _customer, _register, _sellable_variant

pytestmark = pytest.mark.asyncio
D = Decimal


async def _sold(db, tenant_ctx, *, price="114.00", qty=2):
    tid = tenant_ctx.tenant_id
    svc = SettingsService(db, tid)
    await svc.set("business.tax_id", "674859545")
    await svc.set("business.legal_name", "متجر الملابس")
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(db, tid, register.id)
    variant = await _sellable_variant(db, tenant_ctx, price=price, stock=50)
    from app.modules.catalog.service import CatalogService

    await CatalogService.add_identifier(db, tid, variant.id, "egs", "EG-1001")
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        tid,
        shift.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": qty}],
    )
    receipt = (
        await db.execute(sa.select(PosReceipt).where(PosReceipt.id == sold["receipt_id"]))
    ).scalar_one()
    return shift, variant, customer, sold, receipt


async def test_void_context_is_a_return_receipt_linked_to_the_original(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    shift, _variant, _customer_row, sold, receipt = await _sold(db, tenant_ctx)
    # The original sale reached the authority.
    from app.modules.einvoice.models import EInvoiceDocument

    db.add(
        EInvoiceDocument(
            tenant_id=tid,
            order_id=sold["order_id"],
            receipt_id=receipt.id,
            invoice_number=receipt.number,
            country_code="EG",
            provider_type="eta",
            document_type="sale_receipt",
            status="reported",
            invoice_hash="original-uuid-hash",
            pih="pih",
        )
    )
    await db.flush()
    result = await PosService.void_sale(
        db,
        tid,
        shift.id,
        order_id=sold["order_id"],
        reason="المقاس غلط",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    void_receipt = (
        await db.execute(sa.select(PosReceipt).where(PosReceipt.id == result["void_receipt_id"]))
    ).scalar_one()
    ctx = await build_context(db, tid, void_receipt)
    assert ctx.document_type == "return_receipt"
    assert ctx.original_reference == receipt.number
    assert ctx.original_uuid == "original-uuid-hash"
    assert ctx.grand_total == D("228.00000")


async def test_void_without_an_original_e_receipt_is_not_ready_not_invented(db, tenant_ctx):
    tid = tenant_ctx.tenant_id
    shift, _variant, _customer_row, sold, _receipt = await _sold(db, tenant_ctx)
    result = await PosService.void_sale(
        db,
        tid,
        shift.id,
        order_id=sold["order_id"],
        reason="سعر غلط",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    void_receipt = (
        await db.execute(sa.select(PosReceipt).where(PosReceipt.id == result["void_receipt_id"]))
    ).scalar_one()
    with pytest.raises(NotReady, match="no e-receipt to refer to"):
        await build_context(db, tid, void_receipt)


async def test_collect_remaining_drops_invoice_debt_and_enters_drawer(db, tenant_ctx):
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": "20.00"}],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert sold["on_account"] == "80.00"
    pos_session = await _today(db, tenant_ctx, register)

    with pytest.raises(Exception, match="more than this invoice still owes"):
        await PosService.collect_remaining(
            db,
            t,
            pos_session.id,
            order_id=sold["order_id"],
            amount="90.00",
            method="cash",
            actor_user_id=tenant_ctx.user.id,
            shift_override=True,
        )

    result = await PosService.collect_remaining(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        amount="50.00",
        method="cash",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    assert result["remaining"] == "30.00"
    assert await Accounts.unpaid_on_order(db, t, customer.id, sold["order_id"]) == D("30.00")
    assert await Accounts.balance(db, t, customer.id) == D("30.00")
    summary = await PosService.drawer_summary(db, t, pos_session.id)
    assert D(summary["expected_cash"]) >= D("70.00")  # 20 sale cash + 50 collected


async def test_price_adjustment_refunds_without_moving_stock(db, tenant_ctx):
    from app.modules.inventory.service import InventoryService
    from tests.test_pos_refunds import _paid_till, _sale

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    sold = await _sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        quantity=2,
        payments=[{"method": "cash", "amount": "200.00"}],
    )
    on_hand = await InventoryService.total_on_hand(db, tenant_ctx.tenant_id, variant.id)
    result = await PosService.price_adjustment(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        amount="30.00",
        reason="عيب مصنعي والعميل احتفظ بالقطعة",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )
    assert result["adjusted"] == "30.00"
    assert await InventoryService.total_on_hand(db, tenant_ctx.tenant_id, variant.id) == on_hand
    rows = await PosService.list_all_receipts(db, tenant_ctx.tenant_id)
    sale_row = next(
        r for r in rows if r["number"] == sold.get("receipt_number") or r["kind"] == "sale"
    )
    assert D(sale_row["refunded_total"]) == D("30.00")
    assert sale_row["returned_units"] == 0
    assert uuid.UUID(str(result["receipt_id"]))
