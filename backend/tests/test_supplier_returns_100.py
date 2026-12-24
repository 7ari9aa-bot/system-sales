"""Supplier returns 100%: partial acceptance, cancel, replacement tracking,
cash-vs-credit statement truth, Cairo shop day, stale-return alerts, and the
customer-return 'supplier' condition no longer vanishing goods."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.modules.catalog.service import CatalogService
from app.modules.errors import ConflictError, ValidationError
from app.modules.inventory.services import InventoryService
from app.modules.purchasing.service import (
    PurchaseService,
    SupplierReturnService,
    SupplierService,
    _shop_today,
)

D = Decimal


async def _variant(db, tenant_ctx):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="جاكيت", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.add_variant(db, tenant_ctx.tenant_id, product.id, price="200.00")


async def _supplier(db, tenant_ctx):
    return await SupplierService.create(
        db, tenant_ctx.tenant_id, name=f"مورد {uuid.uuid4().hex[:6]}"
    )


async def _received(db, tenant_ctx, supplier, var, qty=10, cost="100.00"):
    return await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(var.id), "quantity": qty, "unit_cost": cost}],
        receive_now=True,
    )


async def _on_hand(db, tenant_ctx, var):
    return await InventoryService.total_on_hand(db, tenant_ctx.tenant_id, var.id)


async def test_partial_acceptance_restocks_refused_and_settles_accepted_only(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=10)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        lines=[{"variant_id": str(var.id), "quantity": 6}],
    )
    assert await _on_hand(db, tenant_ctx, var) == 4
    decided = await SupplierReturnService.accept(
        db,
        t,
        ret.id,
        accepted_lines=[{"variant_id": str(var.id), "accepted_quantity": 4}],
    )
    assert decided.status == "partial"
    assert decided.total == D("400.00")
    # Refused 2 are back on the shelf; credit reduced the payable by 400 only.
    assert await _on_hand(db, tenant_ctx, var) == 6
    statement = await SupplierService.statement(db, t, sup.id)
    assert statement["credit_returns"] == D("400.00")
    assert statement["balance"] == D("600.00")
    lines = await SupplierReturnService.lines_of(db, t, ret.id)
    assert lines[0].accepted_quantity == 4
    # The refused units may be returned again (cap counts accepted only).
    again = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        lines=[{"variant_id": str(var.id), "quantity": 6}],
    )
    assert again.status == "review"


async def test_accepting_nothing_is_a_rejection_and_overaccept_is_refused(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=5)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        lines=[{"variant_id": str(var.id), "quantity": 5}],
    )
    with pytest.raises(ValidationError, match="only 5 were sent"):
        await SupplierReturnService.accept(
            db,
            t,
            ret.id,
            accepted_lines=[{"variant_id": str(var.id), "accepted_quantity": 6}],
        )
    decided = await SupplierReturnService.accept(
        db,
        t,
        ret.id,
        accepted_lines=[{"variant_id": str(var.id), "accepted_quantity": 0}],
    )
    assert decided.status == "rejected"
    assert decided.total == D("0.00")
    assert await _on_hand(db, tenant_ctx, var) == 5


async def test_cancel_before_decision_restocks_and_is_not_a_rejection(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=8)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="cash",
        lines=[{"variant_id": str(var.id), "quantity": 3}],
    )
    cancelled = await SupplierReturnService.cancel(db, t, ret.id)
    assert cancelled.status == "cancelled"
    assert await _on_hand(db, tenant_ctx, var) == 8
    with pytest.raises(ConflictError, match="already cancelled"):
        await SupplierReturnService.accept(db, t, ret.id)
    # Cancelled units are returnable again.
    again = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="cash",
        lines=[{"variant_id": str(var.id), "quantity": 8}],
    )
    assert again.status == "review"


async def test_cash_refund_does_not_reduce_payable_but_credit_does(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=10)
    cash_ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="cash",
        lines=[{"variant_id": str(var.id), "quantity": 2}],
    )
    await SupplierReturnService.accept(db, t, cash_ret.id)
    statement = await SupplierService.statement(db, t, sup.id)
    # Cash is in hand; the invoice is still owed in full. Netting both
    # would short the supplier by the refund.
    assert statement["cash_returns"] == D("200.00")
    assert statement["balance"] == D("1000.00")
    balances = await SupplierService.document_balances(db, t, supplier_id=sup.id)
    assert balances[order.id] == D("1000.00")


async def test_replacement_tracking_links_only_accepted_replace(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    other = await _supplier(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=4)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="replace",
        lines=[{"variant_id": str(var.id), "quantity": 2}],
    )
    with pytest.raises(ConflictError, match="not accepted"):
        await SupplierReturnService.link_replacement(db, t, ret.id, purchase_order_id=order.id)
    await SupplierReturnService.accept(db, t, ret.id)
    replacement = await _received(db, tenant_ctx, sup, var, qty=2)
    linked = await SupplierReturnService.link_replacement(
        db, t, ret.id, purchase_order_id=replacement.id
    )
    assert linked.replacement_purchase_order_id == replacement.id
    foreign = await _received(db, tenant_ctx, other, var, qty=1)
    with pytest.raises(ValidationError, match="another supplier"):
        await SupplierReturnService.link_replacement(db, t, ret.id, purchase_order_id=foreign.id)


async def test_list_filters_settlement_and_inclusive_dates(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=10)
    await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="cash",
        return_date=date(2026, 12, 10),
        lines=[{"variant_id": str(var.id), "quantity": 1}],
    )
    await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        return_date=date(2026, 12, 20),
        lines=[{"variant_id": str(var.id), "quantity": 1}],
    )
    cash_only = await SupplierReturnService.list(db, t, supplier_id=sup.id, settlement="cash")
    assert [r.settlement for r in cash_only] == ["cash"]
    ranged = await SupplierReturnService.list(
        db, t, supplier_id=sup.id, date_from=date(2026, 12, 20), date_to=date(2026, 12, 20)
    )
    assert len(ranged) == 1 and ranged[0].settlement == "credit"


async def test_stale_pending_return_alerts_owner(db, tenant_ctx):
    t = tenant_ctx.tenant_id
    sup, var = await _supplier(db, tenant_ctx), await _variant(db, tenant_ctx)
    order = await _received(db, tenant_ctx, sup, var, qty=5)
    today = await _shop_today(db, t)
    ret = await SupplierReturnService.create(
        db,
        t,
        supplier_id=sup.id,
        purchase_order_id=order.id,
        settlement="credit",
        return_date=today - timedelta(days=9),
        lines=[{"variant_id": str(var.id), "quantity": 2}],
    )
    alerts = await SupplierService.payable_alerts(db, t, as_of=today)
    mine = [a for a in alerts if a["kind"] == "supplier_return_pending"]
    assert len(mine) == 1
    assert mine[0]["supplier_return_id"] == ret.id
    assert mine[0]["days_overdue"] == 9
    assert mine[0]["action_url"] == "/cashier/supplier-returns"


async def test_shop_today_is_cairo_not_utc(db, tenant_ctx):
    today = await _shop_today(db, tenant_ctx.tenant_id)
    assert today == datetime.now(ZoneInfo("Africa/Cairo")).date()
    assert abs((today - datetime.now(UTC).date()).days) <= 1
