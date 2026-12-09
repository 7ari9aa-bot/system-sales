"""Axis POS fix round: stock timing, orders read gate, zero-total till,
exchange discount, shift-close counting, orders API tax/discount guards."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.modules.errors import ValidationError
from app.modules.inventory.models import InventoryBalance
from app.modules.orders.routers import orders as orders_router
from app.modules.orders.routers import payments as payments_router
from app.modules.orders.routers import shipments as shipments_router
from app.modules.orders.routers._deps import OrdersReadCtx
from app.modules.orders.service import OrderService
from app.modules.pos.router import ExchangeRequest
from app.modules.pos.service import PosService
from app.modules.pos.tender import TenderLine, settle
from app.modules.settings.service import SettingsService
from app.modules.taxation.service import TaxationService
from tests._pos_helpers import start_day, till

D = Decimal


async def _on_hand(db, tenant_ctx, variant_id) -> int:
    row = (
        (
            await db.execute(
                select(InventoryBalance).where(
                    InventoryBalance.tenant_id == tenant_ctx.tenant_id,
                    InventoryBalance.variant_id == variant_id,
                )
            )
        )
        .scalars()
        .first()
    )
    return int(row.on_hand)


async def _ready(db, tenant_ctx):
    shift, variant, customer = await till(db, tenant_ctx)
    await start_day(db, tenant_ctx, shift.register_id)
    return shift, variant, customer


# ---- P0-1: a POS sale deducts at the counter whatever the order timing ----


@pytest.mark.parametrize("deduct_on", ["ship", "deliver"])
async def test_pos_sale_with_payments_deducts_stock_at_sale(db, tenant_ctx, deduct_on):
    shift, variant, customer = await _ready(db, tenant_ctx)
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("orders.deduct_stock_on", deduct_on)
    await svc.set("pos.take_payments", True)
    before = await _on_hand(db, tenant_ctx, variant.id)
    await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 2}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": "200.00"}],
        actor_user_id=tenant_ctx.user.id,
    )
    assert await _on_hand(db, tenant_ctx, variant.id) == before - 2


async def test_pos_record_only_sale_deducts_stock_at_sale(db, tenant_ctx):
    shift, variant, customer = await _ready(db, tenant_ctx)
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("orders.deduct_stock_on", "deliver")
    await svc.set("pos.take_payments", False)
    before = await _on_hand(db, tenant_ctx, variant.id)
    await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
    )
    assert await _on_hand(db, tenant_ctx, variant.id) == before - 1


# ---- P0-2: orders read endpoints require orders:read ----


def test_orders_read_endpoints_require_orders_read():
    for fn in (
        orders_router.list_orders,
        orders_router.get_order,
        payments_router.list_order_payments,
        payments_router.list_order_status_history,
        shipments_router.list_shipments,
    ):
        assert fn.__annotations__["ctx"] in (OrdersReadCtx, "OrdersReadCtx"), fn.__name__


# ---- P1-5: zero-total sale on a payments till ----


async def test_settle_zero_total_needs_no_payment_line():
    result = settle([], total=D("0.00"), allowed_methods=("cash",))
    assert result.paid == D("0.00")
    with pytest.raises(ValidationError):
        settle([TenderLine("cash", D("1"))], total=D("0.00"), allowed_methods=("cash",))


async def test_zero_total_sale_completes_on_payments_till(db, tenant_ctx):
    shift, variant, customer = await _ready(db, tenant_ctx)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)
    before = await _on_hand(db, tenant_ctx, variant.id)
    result = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        discount_total="100.00",
        payments=[],
        actor_user_id=tenant_ctx.user.id,
    )
    assert D(str(result["grand_total"])) == D("0.00")
    assert await _on_hand(db, tenant_ctx, variant.id) == before - 1


# ---- P1-6: exchange replacement discount_pct survives the router model ----


def test_exchange_request_keeps_replacement_discount_pct():
    import uuid

    body = ExchangeRequest(
        order_id=uuid.uuid4(),
        return_lines=[{"variant_id": uuid.uuid4(), "quantity": 1}],
        new_lines=[{"variant_id": uuid.uuid4(), "quantity": 1, "discount_pct": "25"}],
    )
    assert body.new_lines[0].discount_pct == "25"


# ---- P1-9: shift close counting ----


async def test_close_refuses_cash_counted_twice(db, tenant_ctx):
    shift, _variant, _customer = await _ready(db, tenant_ctx)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)
    session = await PosService._today_session(
        db,
        tenant_ctx.tenant_id,
        await PosService._get_register(db, tenant_ctx.tenant_id, shift.register_id),
    )
    with pytest.raises(ValidationError, match="counted_cash"):
        await PosService.close_session(
            db,
            tenant_ctx.tenant_id,
            session.id,
            closed_by=tenant_ctx.user.id,
            counted_cash="0.00",
            counted_methods={"cash": "999.00"},
        )
    assert (await PosService._get_session(db, tenant_ctx.tenant_id, session.id)).status == "OPEN"


async def test_close_counts_negative_non_cash(db, tenant_ctx, monkeypatch):
    shift, _variant, _customer = await _ready(db, tenant_ctx)
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("pos.take_payments", True)
    await svc.set("pos.settle_payment_methods", True)
    session = await PosService._today_session(
        db,
        tenant_ctx.tenant_id,
        await PosService._get_register(db, tenant_ctx.tenant_id, shift.register_id),
    )

    async def fake_summary(session_, tenant_id, session_id):
        return {"expected_cash": "0.00", "by_method": {"card": "-20.00"}}

    monkeypatch.setattr(PosService, "drawer_summary", staticmethod(fake_summary))
    # Uncounted negative card total refuses the close...
    with pytest.raises(ValidationError, match="card"):
        await PosService.close_session(
            db,
            tenant_ctx.tenant_id,
            session.id,
            closed_by=tenant_ctx.user.id,
            counted_cash="0.00",
        )
    # ...and counting it (a negative count) closes.
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        session.id,
        closed_by=tenant_ctx.user.id,
        counted_cash="0.00",
        counted_methods={"card": "-20.00"},
    )
    assert closed.status == "CLOSED"


# ---- P1-12: orders API caller tax / discount ceiling ----


async def test_caller_tax_total_refused_when_vat_already_in_prices(db, tenant_ctx):
    _shift, variant, customer = await _ready(db, tenant_ctx)
    await TaxationService.upsert_profile(
        db,
        tenant_ctx.tenant_id,
        legal_name="متجر الاختبار",
        vat_status="registered",
        tax_registration_number="123456789",
    )
    with pytest.raises(ValidationError, match="twice"):
        await OrderService.create_order(
            db,
            tenant_ctx.tenant_id,
            customer.id,
            [{"variant_id": variant.id, "quantity": 1}],
            tax_total="14.00",
        )


async def test_orders_api_discount_ceiling_binds_and_manager_exempt(db, tenant_ctx):
    _shift, variant, customer = await _ready(db, tenant_ctx)
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.max_discount_pct", 10)
    body = orders_router.CreateOrderRequest(
        customer_id=customer.id,
        items=[{"variant_id": variant.id, "quantity": 1}],
        discount_total=D("50.00"),
    )
    ctx = SimpleNamespace(
        session=db,
        tenant_id=tenant_ctx.tenant_id,
        currency="EGP",
        permission_codes={"orders:write"},
    )
    with pytest.raises(ValidationError, match="10"):
        await orders_router.create_order(body, ctx)
    ctx.permission_codes = {"orders:write", "pos:override"}
    created = await orders_router.create_order(body, ctx)
    assert created["grand_total"] == "50.00"
