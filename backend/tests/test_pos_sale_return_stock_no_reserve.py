"""BUG-8 / N1 (UX pass round 2): a sale + return must leave stock where it started.

Reproduces the live cycle on fihrist.world (2026-12-06): a shop on the
apparel preset (``inventory.auto_reserve`` off — ``physical_retail`` sets it
False and ``apparel_ground_shop`` inherits it) creates 100 pieces, sells 1,
returns 1 to the shelf, and the shelf reads 101 instead of 100: the sale
never deducted anything (the only deduction path is converting a stock
reservation, and with auto-reserve off no reservation ever exists), while
the return added its piece back. Cost/retail values follow on_hand, so they
are wrong by the same phantom piece (25,250 / 45,450 instead of
25,000 / 45,000).

The fix (in ``InventoryReservationService.convert``) deducts the sale
directly from the order's lines when the order has no reservation rows at
all, guarded by the sale movement the deduction itself writes, so a retry
or a second payment line never deducts twice.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules.inventory.models import InventoryBalance
from app.modules.pos.service import PosService
from app.modules.pos.stock_view import StockViewService
from app.modules.purchasing.models import VariantCost
from app.modules.settings.service import SettingsService
from tests._pos_helpers import start_day
from tests._pos_sell import sell as pos_sell
from tests.test_pos_returns import _customer, _register, _warehouse

pytestmark = pytest.mark.asyncio

D = Decimal


async def _disable_auto_reserve(db, tenant_ctx):
    """The apparel ground-shop preset: no automatic stock hold for orders."""
    await SettingsService(db, tenant_ctx.tenant_id).set("inventory.auto_reserve", False)


async def _product_with_sizes(db, tenant_ctx, *, stock=50):
    """One product, two variants (M black / L black), 450.00 each, cost 250.00."""
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    warehouse = await _warehouse(db, tenant_ctx)
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="تيشيرت اختبار", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variants = {}
    for size in ("M", "L"):
        variant = await CatalogService.add_variant(
            db,
            tenant_ctx.tenant_id,
            product.id,
            title=f"أسود، {size}",
            option_values={"size": size, "color": "أسود"},
            price="450.00",
        )
        await InventoryService.move(
            db,
            tenant_ctx.tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=stock,
            reason="purchase",
        )
        db.add(
            VariantCost(
                tenant_id=tenant_ctx.tenant_id,
                variant_id=variant.id,
                avg_cost=D("250.00"),
            )
        )
        variants[size] = variant
    await db.flush()
    return variants


async def _on_hand(db, tenant_ctx, variant_id):
    row = (
        await db.execute(
            select(InventoryBalance).where(
                InventoryBalance.tenant_id == tenant_ctx.tenant_id,
                InventoryBalance.variant_id == variant_id,
            )
        )
    ).scalar_one()
    return int(row.on_hand), int(row.reserved)


async def _summary(db, tenant_ctx):
    return await StockViewService.summary(db, tenant_ctx.tenant_id)


async def _cash_till(db, tenant_ctx):
    """An open day on a cash till (the live cycle paid cash)."""
    from app.modules.pos.profiles import PosProfileService

    register = await _register(db, tenant_ctx)
    warehouse = await _warehouse(db, tenant_ctx)
    profile = await PosProfileService.create(
        db,
        tenant_ctx.tenant_id,
        name="كاشير",
        code=f"P{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
        allowed_payment_methods=["cash"],
    )
    shift = await PosService.open_session(
        db, tenant_ctx.tenant_id, register.id, profile_id=profile.id
    )
    # D24, phase 6: ``pos.take_payments`` defaults to on now, and the close of a
    # till that takes payments demands a counted drawer. The shift sold nothing
    # on an empty drawer, so the count is exact — and the setting is turned on
    # explicitly below, because the sale under test pays cash.
    await PosService.close_session(db, tenant_ctx.tenant_id, shift.id, counted_cash="0.00")
    register.profile_id = profile.id
    await db.flush()
    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)
    await start_day(db, tenant_ctx, register.id, opening="200.00")
    return register


async def test_sale_then_return_restores_100_when_auto_reserve_off(db, tenant_ctx):
    await _disable_auto_reserve(db, tenant_ctx)
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variants = await _product_with_sizes(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    summary = await _summary(db, tenant_ctx)
    assert summary["pieces"] == 100
    assert D(summary["cost_value"]) == D("25000.00")
    assert D(summary["retail_value"]) == D("45000.00")

    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variants["M"].id), "quantity": 1}],
    )
    # The sale itself must take the piece off the shelf: 100 - 1 = 99.
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (49, 0)
    assert await _on_hand(db, tenant_ctx, variants["L"].id) == (50, 0)
    summary = await _summary(db, tenant_ctx)
    assert summary["pieces"] == 99
    assert D(summary["cost_value"]) == D("24750.00")
    assert D(summary["retail_value"]) == D("44550.00")

    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        restock=True,
    )
    # Live bug: the shelf read 101 (M: 51, L: 50) here.
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (50, 0)
    assert await _on_hand(db, tenant_ctx, variants["L"].id) == (50, 0)
    summary = await _summary(db, tenant_ctx)
    assert summary["pieces"] == 100
    assert D(summary["cost_value"]) == D("25000.00")
    assert D(summary["retail_value"]) == D("45000.00")


async def test_cash_sale_then_return_restores_100_when_auto_reserve_off(db, tenant_ctx):
    """The exact live path: a cash sale through ``add_payment`` + return."""
    await _disable_auto_reserve(db, tenant_ctx)
    register = await _cash_till(db, tenant_ctx)
    pos_session = await PosService._today_session(db, tenant_ctx.tenant_id, register)
    variants = await _product_with_sizes(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    sold = await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        register.id,
        items=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
        payments=[{"method": "cash", "amount": "450.00"}],
    )
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (49, 0)

    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        restock=True,
    )
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (50, 0)
    assert await _on_hand(db, tenant_ctx, variants["L"].id) == (50, 0)
    summary = await _summary(db, tenant_ctx)
    assert summary["pieces"] == 100
    assert D(summary["cost_value"]) == D("25000.00")
    assert D(summary["retail_value"]) == D("45000.00")


async def test_sell_return_sell_roundtrip_never_double_counts(db, tenant_ctx):
    await _disable_auto_reserve(db, tenant_ctx)
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variants = await _product_with_sizes(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    async def sell_one():
        return await pos_sell(
            db,
            tenant_ctx.tenant_id,
            pos_session.id,
            customer_id=customer.id,
            items=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        )

    async def give_back(order_id):
        await PosService.return_sale(
            db,
            tenant_ctx.tenant_id,
            pos_session.id,
            order_id=order_id,
            lines=[{"variant_id": str(variants["M"].id), "quantity": 1}],
            restock=True,
        )

    first = await sell_one()
    assert (await _summary(db, tenant_ctx))["pieces"] == 99
    await give_back(first["order_id"])
    assert (await _summary(db, tenant_ctx))["pieces"] == 100

    second = await sell_one()
    assert (await _summary(db, tenant_ctx))["pieces"] == 99
    await give_back(second["order_id"])
    assert (await _summary(db, tenant_ctx))["pieces"] == 100


async def test_return_without_restock_leaves_the_sale_deducted(db, tenant_ctx):
    """A return that does NOT go back on the shelf must not add stock."""
    await _disable_auto_reserve(db, tenant_ctx)
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variants = await _product_with_sizes(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variants["M"].id), "quantity": 1}],
    )
    assert (await _summary(db, tenant_ctx))["pieces"] == 99
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        restock=False,
    )
    assert (await _summary(db, tenant_ctx))["pieces"] == 99
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (49, 0)


async def test_sale_with_auto_reserve_on_still_deducts_exactly_once(db, tenant_ctx):
    """The reserved path (registry default) is untouched: one sale, one piece."""
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    variants = await _product_with_sizes(db, tenant_ctx)
    customer = await _customer(db, tenant_ctx)

    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variants["M"].id), "quantity": 1}],
    )
    assert await _on_hand(db, tenant_ctx, variants["M"].id) == (49, 0)
    assert (await _summary(db, tenant_ctx))["pieces"] == 99

    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variants["M"].id), "quantity": 1}],
        restock=True,
    )
    assert (await _summary(db, tenant_ctx))["pieces"] == 100
