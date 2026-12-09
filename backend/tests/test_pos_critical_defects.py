"""The four critical POS defects from the deep audit, each pinned by a row.

1. An exchange lost the return credit: the replacement invoice was created at
   its full total and only the difference was tendered, leaving a phantom
   balance equal to the credit.
2. A same-item exchange at zero stock was refused: the replacement reserved
   before the returned unit was restocked.
3. A return restocked the REGISTER's warehouse, not the warehouse the
   original sale drew from.
4. Serial codes / lot sent by the till were dropped before the sale line was
   written, so returns could not prove which units came back.

DB-free guards run everywhere; the DB-backed flows run on CI (they skip
locally without a database, which is reported as not executed, never passing).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa

# --------------------------------------------------------- DB-free guards --


def test_cart_and_return_lines_carry_traceability() -> None:
    from app.modules.pos.router import CartLine, ExchangeLine, ReturnLine, _lines

    variant_id = uuid.uuid4()
    lot_id = uuid.uuid4()
    cart = CartLine(variant_id=variant_id, quantity=1, serial_codes=["SN-1"], lot_id=lot_id)
    assert _lines([cart]) == [
        {
            "variant_id": str(variant_id),
            "quantity": 1,
            "serial_codes": ["SN-1"],
            "lot_id": str(lot_id),
        }
    ]
    returned = ReturnLine(variant_id=variant_id, quantity=1, serial_codes=["SN-1"], lot_id=lot_id)
    assert returned.serial_codes == ["SN-1"] and returned.lot_id == lot_id
    exchanged = ExchangeLine(
        variant_id=variant_id, quantity=1, serial_codes=["SN-2"], lot_id=lot_id
    )
    assert exchanged.serial_codes == ["SN-2"] and exchanged.lot_id == lot_id


def test_line_traceability_refuses_more_serials_than_units() -> None:
    from app.modules.errors import ValidationError
    from app.modules.orders.service import OrderService

    with pytest.raises(ValidationError, match="cannot name 2 serial"):
        OrderService._line_traceability({"serial_codes": ["A", "B"]}, 1)
    with pytest.raises(ValidationError, match="named twice"):
        OrderService._line_traceability({"serial_codes": ["A", "A"]}, 2)
    codes, lot_id = OrderService._line_traceability(
        {"serial_codes": [" SN-9 "], "lot_id": str(uuid.uuid4())}, 1
    )
    assert codes == ["SN-9"] and lot_id is not None


def test_traceability_columns_and_migration_exist() -> None:
    from app.modules.orders.models import OrderItem
    from app.modules.pos.models import PosReturnLine

    for model in (OrderItem, PosReturnLine):
        assert "serial_codes" in model.__table__.columns
        assert "lot_id" in model.__table__.columns
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "fe2026120908_pos_line_traceability.py"
    )
    text = migration.read_text()
    assert 'revision: str = "fe2026120908"' in text
    assert 'down_revision: str | None = "fe2026120907"' in text


# ----------------------------------------------------------- DB-backed -----


async def _warehouse(db, tenant_ctx, *, new=False):
    from app.modules.inventory.models import Warehouse
    from app.modules.inventory.service import InventoryService

    default = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    if not new:
        return default
    warehouse = Warehouse(
        tenant_id=tenant_ctx.tenant_id,
        name="فرع تاني",
        code=f"W{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    return warehouse


async def _register_on(db, tenant_ctx, warehouse):
    from app.modules.pos.service import PosService

    return await PosService.create_register(
        db,
        tenant_ctx.tenant_id,
        name="كاشير",
        code=f"REG-{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
    )


async def _variant(db, tenant_ctx, warehouse, *, price="100.00", stock=10):
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.service import InventoryService

    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="صنف", slug=f"x-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, title="وحدة", price=price
    )
    if stock:
        await InventoryService.move(
            db,
            tenant_ctx.tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=stock,
            reason="purchase",
        )
    return variant


async def _paid_till(db, tenant_ctx, warehouse=None):
    from app.modules.customers.service import CustomerService
    from app.modules.pos.profiles import PosProfileService
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", True)
    warehouse = warehouse or await _warehouse(db, tenant_ctx)
    register = await _register_on(db, tenant_ctx, warehouse)
    profile = await PosProfileService.create(
        db,
        tenant_ctx.tenant_id,
        name="كاشير",
        code=f"P{uuid.uuid4().hex[:6]}",
        warehouse_id=warehouse.id,
        allowed_payment_methods=["cash", "card"],
    )
    shift = await PosService.open_session(
        db, tenant_ctx.tenant_id, register.id, profile_id=profile.id
    )
    customer = await CustomerService.create_from_import(
        db, tenant_ctx.tenant_id, name="زبون", source="pos"
    )
    return shift, customer, warehouse


async def _sell(db, tenant_ctx, shift, customer, variant, *, quantity=1, **line):
    from app.modules.pos.service import PosService

    price = Decimal(str(variant.price)) * quantity
    return await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": quantity, **line}],
        customer_id=customer.id,
        payments=[{"method": "cash", "amount": str(price)}],
    )


async def _payments(db, tenant_ctx, order_id):
    from app.modules.orders.models import OrderPayment

    return list(
        (
            await db.execute(
                sa.select(OrderPayment)
                .where(
                    OrderPayment.tenant_id == tenant_ctx.tenant_id,
                    OrderPayment.order_id == order_id,
                )
                .order_by(OrderPayment.amount)
            )
        )
        .scalars()
        .all()
    )


async def _cash_moves(db, tenant_ctx, session_id):
    from app.modules.pos.models import PosCashMovement

    return list(
        (
            await db.execute(
                sa.select(PosCashMovement).where(
                    PosCashMovement.tenant_id == tenant_ctx.tenant_id,
                    PosCashMovement.session_id == session_id,
                )
            )
        )
        .scalars()
        .all()
    )


async def _on_hand(db, tenant_ctx, variant_id, warehouse_id):
    from app.modules.inventory.models import InventoryBalance

    row = (
        await db.execute(
            sa.select(InventoryBalance.on_hand, InventoryBalance.reserved).where(
                InventoryBalance.tenant_id == tenant_ctx.tenant_id,
                InventoryBalance.variant_id == variant_id,
                InventoryBalance.warehouse_id == warehouse_id,
            )
        )
    ).one_or_none()
    return (0, 0) if row is None else (int(row[0]), int(row[1]))


async def test_equal_exchange_credit_pays_the_replacement(db, tenant_ctx):
    from app.modules.customers.models import Customer
    from app.modules.orders.models import Refund
    from app.modules.pos.service import PosService

    shift, customer, warehouse = await _paid_till(db, tenant_ctx)
    sold_variant = await _variant(db, tenant_ctx, warehouse)
    new_variant = await _variant(db, tenant_ctx, warehouse)
    sold = await _sell(db, tenant_ctx, shift, customer, sold_variant)

    result = await PosService.exchange(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(sold_variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(new_variant.id), "quantity": 1}],
    )
    assert Decimal(result["credit_applied"]) == Decimal("100.00")
    # The replacement is PAID by the credit: no phantom balance.
    payments = await _payments(db, tenant_ctx, result["new_order_id"])
    assert [(p.method, Decimal(str(p.amount)), p.provider) for p in payments] == [
        ("cash", Decimal("100.00"), "exchange_credit")
    ]
    # The original tender carries the internal refund slice; no cash left.
    refunds = list(
        (await db.execute(sa.select(Refund).where(Refund.tenant_id == tenant_ctx.tenant_id)))
        .scalars()
        .all()
    )
    assert [(Decimal(str(r.amount)), r.status) for r in refunds] == [
        (Decimal("100.00"), "processed")
    ]
    moves = await _cash_moves(db, tenant_ctx, shift.id)
    assert [(m.direction, Decimal(str(m.amount))) for m in moves] == [("in", Decimal("100.00"))]
    # Lifetime value is the one sale the customer kept, not both invoices.
    worth = (
        await db.execute(sa.select(Customer.lifetime_value).where(Customer.id == customer.id))
    ).scalar_one()
    assert Decimal(str(worth)) == Decimal("100.00")


async def test_pricier_exchange_credit_plus_difference_settles_invoice(db, tenant_ctx):
    from app.modules.pos.service import PosService

    shift, customer, warehouse = await _paid_till(db, tenant_ctx)
    sold_variant = await _variant(db, tenant_ctx, warehouse)
    new_variant = await _variant(db, tenant_ctx, warehouse, price="150.00")
    sold = await _sell(db, tenant_ctx, shift, customer, sold_variant)

    result = await PosService.exchange(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(sold_variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(new_variant.id), "quantity": 1}],
        payments=[{"method": "cash", "amount": "50.00"}],
    )
    assert Decimal(result["credit_applied"]) == Decimal("100.00")
    payments = await _payments(db, tenant_ctx, result["new_order_id"])
    assert sum(Decimal(str(p.amount)) for p in payments) == Decimal("150.00")
    assert {p.provider for p in payments} == {"exchange_credit", None}
    moves = await _cash_moves(db, tenant_ctx, shift.id)
    assert sum(Decimal(str(m.amount)) for m in moves if m.direction == "in") == Decimal("150.00")


async def test_cheaper_exchange_refunds_only_the_excess(db, tenant_ctx):
    from app.modules.orders.models import Refund
    from app.modules.pos.service import PosService

    shift, customer, warehouse = await _paid_till(db, tenant_ctx)
    sold_variant = await _variant(db, tenant_ctx, warehouse)
    new_variant = await _variant(db, tenant_ctx, warehouse, price="60.00")
    sold = await _sell(db, tenant_ctx, shift, customer, sold_variant)

    result = await PosService.exchange(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(sold_variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(new_variant.id), "quantity": 1}],
    )
    assert Decimal(result["credit_applied"]) == Decimal("60.00")
    payments = await _payments(db, tenant_ctx, result["new_order_id"])
    assert [(Decimal(str(p.amount)), p.provider) for p in payments] == [
        (Decimal("60.00"), "exchange_credit")
    ]
    refunds = list(
        (await db.execute(sa.select(Refund).where(Refund.tenant_id == tenant_ctx.tenant_id)))
        .scalars()
        .all()
    )
    # 60 internal credit slice + 40 real excess back to the customer.
    assert sorted(Decimal(str(r.amount)) for r in refunds) == [
        Decimal("40.00"),
        Decimal("60.00"),
    ]
    moves = await _cash_moves(db, tenant_ctx, shift.id)
    assert [Decimal(str(m.amount)) for m in moves if m.direction == "out"] == [Decimal("40.00")]


async def test_same_item_exchange_at_zero_stock(db, tenant_ctx):
    from app.modules.pos.service import PosService

    shift, customer, warehouse = await _paid_till(db, tenant_ctx)
    variant = await _variant(db, tenant_ctx, warehouse, stock=1)
    sold = await _sell(db, tenant_ctx, shift, customer, variant)
    assert await _on_hand(db, tenant_ctx, variant.id, warehouse.id) == (0, 0)

    result = await PosService.exchange(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert Decimal(result["net"]) == Decimal("0.00")
    # The handed-back unit went straight out again: shelf still empty.
    assert await _on_hand(db, tenant_ctx, variant.id, warehouse.id) == (0, 0)


async def test_return_restocks_the_original_sale_warehouse(db, tenant_ctx):
    from app.modules.pos.service import PosService

    warehouse_a = await _warehouse(db, tenant_ctx)
    warehouse_b = await _warehouse(db, tenant_ctx, new=True)
    shift_a, customer, _ = await _paid_till(db, tenant_ctx, warehouse_a)
    variant = await _variant(db, tenant_ctx, warehouse_a, stock=10)
    sold = await _sell(db, tenant_ctx, shift_a, customer, variant)
    assert await _on_hand(db, tenant_ctx, variant.id, warehouse_a.id) == (9, 0)

    # The return is taken at another branch's register.
    register_b = await _register_on(db, tenant_ctx, warehouse_b)
    shift_b = await PosService.open_session(db, tenant_ctx.tenant_id, register_b.id)
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        shift_b.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
        restock=True,
    )
    assert await _on_hand(db, tenant_ctx, variant.id, warehouse_a.id) == (10, 0)
    assert await _on_hand(db, tenant_ctx, variant.id, warehouse_b.id) == (0, 0)


async def test_serial_and_lot_survive_sale_and_return(db, tenant_ctx):
    import app.modules.purchasing.models  # noqa: F401  (registers suppliers for the lot FK)
    from app.modules.inventory.models import InventoryCostLayer, InventorySerial
    from app.modules.inventory.services.traceability import TraceabilityService
    from app.modules.orders.models import OrderItem
    from app.modules.pos.models import PosReturnLine
    from app.modules.pos.service import PosService

    shift, customer, warehouse = await _paid_till(db, tenant_ctx)
    variant = await _variant(db, tenant_ctx, warehouse, stock=1)
    lot = await TraceabilityService.create_lot(
        db,
        tenant_ctx.tenant_id,
        variant_id=variant.id,
        lot_code="LOT-1",
        unit_cost="40.00",
    )
    await TraceabilityService.register_serials(
        db,
        tenant_ctx.tenant_id,
        variant_id=variant.id,
        serial_codes=["SN-1"],
        lot_id=lot.id,
    )
    sold = await _sell(
        db,
        tenant_ctx,
        shift,
        customer,
        variant,
        serial_codes=["SN-1"],
        lot_id=str(lot.id),
    )
    item = (
        await db.execute(sa.select(OrderItem).where(OrderItem.order_id == sold["order_id"]))
    ).scalar_one()
    assert item.serial_codes == ["SN-1"]
    assert item.lot_id == lot.id
    status = (
        await db.execute(
            sa.select(InventorySerial.status).where(
                InventorySerial.tenant_id == tenant_ctx.tenant_id,
                InventorySerial.serial_code == "SN-1",
            )
        )
    ).scalar_one()
    assert status == "sold"

    # The cashier names no codes on the return: the sale's remaining serial
    # and its single lot are inherited, and the unit is sellable again.
    result = await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
        restock=True,
    )
    assert result["lines"][0]["serial_codes"] == ["SN-1"]
    assert result["lines"][0]["lot_id"] == str(lot.id)
    return_line = (
        await db.execute(
            sa.select(PosReturnLine).where(PosReturnLine.tenant_id == tenant_ctx.tenant_id)
        )
    ).scalar_one()
    assert return_line.serial_codes == ["SN-1"]
    assert return_line.lot_id == lot.id
    status = (
        await db.execute(
            sa.select(InventorySerial.status).where(
                InventorySerial.tenant_id == tenant_ctx.tenant_id,
                InventorySerial.serial_code == "SN-1",
            )
        )
    ).scalar_one()
    assert status == "in_stock"
    # The batch rejoined its lot layer, so expiry sees the returned unit.
    layer_qty = (
        await db.execute(
            sa.select(
                sa.func.coalesce(sa.func.sum(InventoryCostLayer.remaining_quantity), 0)
            ).where(
                InventoryCostLayer.tenant_id == tenant_ctx.tenant_id,
                InventoryCostLayer.lot_id == lot.id,
            )
        )
    ).scalar_one()
    assert int(layer_qty) == 1
