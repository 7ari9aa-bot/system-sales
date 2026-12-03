"""The day report must not count an invoice the till voided.

A void says the sale never happened: the shift's own Z report reads it that way
(`Order.status != 'cancelled'`). The day report counted the voided receipt as a sale anyway, so
the owner's «تقرير المبيعات» disagreed with the shift that produced it — measured live, 72
receipts / 18,360.85 against the till's 63 / 15,432.07, the difference being the day's 9 voided
invoices.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.modules.pos.service import PosService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_exchange import _customer, _register, _sellable_variant

pytestmark = pytest.mark.usefixtures("db")


async def _till(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    return pos_session, await _customer(db, tenant_ctx)


async def _sell(db, tenant_ctx, pos_session, customer, variant, qty, price):
    return await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": qty}],
        tenders=[{"method": "cash", "amount": str(Decimal(price) * qty)}],
    )


async def test_a_voided_invoice_is_not_a_sale_in_the_day_report(db, tenant_ctx):
    pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    kept = await _sell(db, tenant_ctx, pos_session, customer, variant, 2, "100.00")
    voided = await _sell(db, tenant_ctx, pos_session, customer, variant, 3, "100.00")
    await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=voided["order_id"],
        reason="wrong size rung up",
        shift_override=True,
    )

    rows = await PosService.sales_by_day(
        db, tenant_ctx.tenant_id, since=date(2000, 1, 1), until=date(2100, 1, 1)
    )

    assert len(rows) == 1
    assert rows[0]["invoices"] == 1
    assert rows[0]["pieces"] == 2
    assert Decimal(rows[0]["gross"]) == Decimal("200.00")
    assert kept["order_id"] != voided["order_id"]


async def test_the_close_preview_does_not_collect_on_a_voided_sale(db, tenant_ctx, monkeypatch):
    """The drawer's by-method figure must be the money it actually holds.

    Measured live on fihrist.world: the close preview read cash 2,746.00 while the drawer's net
    cash was 1,847.00, and the 899.00 difference was exactly the sale that had been voided. A void
    keeps the original sale receipt, so every "sale" receipt was collected on, voided ones too.
    """
    pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    kept = await _sell(db, tenant_ctx, pos_session, customer, variant, 2, "100.00")
    voided = await _sell(db, tenant_ctx, pos_session, customer, variant, 3, "100.00")
    await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=voided["order_id"],
        reason="wrong size rung up",
        shift_override=True,
    )

    collected: dict = {}
    orders = PosService._order_service()

    async def _spy(session, tenant_id, order_ids):
        collected["ids"] = list(order_ids)
        return {}

    monkeypatch.setattr(orders, "collected_by_method", _spy)
    await PosService.drawer_summary(db, tenant_ctx.tenant_id, pos_session.id)

    assert kept["order_id"] in collected["ids"]
    assert voided["order_id"] not in collected["ids"]
