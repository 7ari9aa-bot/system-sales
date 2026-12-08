"""Review Team 3 (backend): money/stock invariants found by independent audit.

Each test pins a defect that was live on main 6a41760f:

* a per-line discount was subtracted TWICE from the VAT base (and a >50% line
  discount crashed checkout in a VAT-registered shop);
* the order discount was rounded once over the basket while line totals round
  per line, so the receipt lines did not add up to the amount charged;
* cancelling a paid/converted order kept the money and lost the stock, and
  cancelling an order with no live hold freed ANOTHER order's reservation;
* a return/exchange/void could be run against a cancelled (voided) sale,
  restocking and refunding a second time;
* voiding a sale with the same variant on two lines booked its cost layer
  twice;
* the general ledger accepted another tenant's account id, and the trial
  balance summed every currency under one label;
* an amount with a huge exponent (``1e100``) escaped as a driver-level
  ``InvalidOperation`` (500) instead of a validation refusal.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules.catalog.service import CatalogService
from app.modules.customers.service import CustomerService
from app.modules.errors import ConflictError, ValidationError
from app.modules.financial.schemas import EntryCreate
from app.modules.financial.service import FinancialService
from app.modules.inventory.models import InventoryBalance, InventoryMovement, Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.orders.models import OrderItem
from app.modules.orders.money import exact_money, to_money
from app.modules.orders.service import OrderService
from app.modules.pos.service import PosService
from app.modules.taxation.service import TaxationService
from tests._pos_helpers import start_day, till
from tests._pos_sell import sell

D = Decimal


async def _shop(db, tenant_id, *, price="100.00", stock=10):
    customer = await CustomerService.get_or_create_by_identity(
        db,
        tenant_id,
        "whatsapp",
        f"wa-{uuid.uuid4().hex[:10]}",
        name="Buyer",
        phone=f"+2010{uuid.uuid4().hex[:8]}",
    )
    wh = Warehouse(tenant_id=tenant_id, name="WH", code=f"WH-{uuid.uuid4().hex[:6].upper()}")
    db.add(wh)
    await db.flush()
    product = await CatalogService.create_product(
        db, tenant_id, title="Widget", slug=f"w-{uuid.uuid4().hex[:10]}"
    )
    await CatalogService.update_product(db, tenant_id, product.id, status="active")
    variant = await CatalogService.add_variant(
        db, tenant_id, product.id, sku=f"W-{uuid.uuid4().hex[:6].upper()}", price=price
    )
    await InventoryService.move(
        db, tenant_id, variant.id, wh.id, direction="in", quantity=stock, reason="purchase"
    )
    return customer, variant, wh


async def _balance(db, tenant_id, variant_id, warehouse_id) -> InventoryBalance:
    return (
        await db.execute(
            select(InventoryBalance).where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.variant_id == variant_id,
                InventoryBalance.warehouse_id == warehouse_id,
            )
        )
    ).scalar_one()


async def _register_vat(db, tenant_id) -> None:
    await TaxationService.upsert_profile(
        db,
        tenant_id,
        legal_name="متجر الاختبار",
        vat_status="registered",
        tax_registration_number="123456789",
    )


# --------------------------------------------------------------------- tax ----


async def test_line_discount_is_subtracted_from_the_vat_base_once(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _register_vat(db, tenant_id)
    customer, variant, wh = await _shop(db, tenant_id)
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1, "discount_pct": "10"}],
        warehouse_id=wh.id,
    )
    # Paid 90.00; the VAT inside 90.00 at 14% is 90 - 90/1.14 = 11.05, not the
    # tax inside 80.00 (the line discount taken off twice).
    assert D(str(order.grand_total)) == D("90.00")
    assert D(str(order.tax_included)) == D("11.05")


async def test_a_deep_line_discount_does_not_crash_a_vat_shop(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    await _register_vat(db, tenant_id)
    customer, variant, wh = await _shop(db, tenant_id)
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1, "discount_pct": "60"}],
        warehouse_id=wh.id,
    )
    assert D(str(order.grand_total)) == D("40.00")
    assert D(str(order.tax_included)) == D("4.91")  # 40 - 40/1.14


async def test_line_totals_add_up_to_the_amount_charged(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer, variant, wh = await _shop(db, tenant_id, price="0.05", stock=10)
    # Three separate 0.05 lines at 50%: each line rounds its own discount
    # (0.025 -> 0.03), so the lines total 0.06 and that is what is charged.
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1, "discount_pct": "50"}] * 3,
        warehouse_id=wh.id,
    )
    items = (
        (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
    )
    lines_total = sum((D(str(i.total)) for i in items), D("0"))
    assert lines_total == D(str(order.grand_total))
    assert D(str(order.subtotal)) - D(str(order.discount_total)) == lines_total


# ------------------------------------------------------------------ cancel ----


async def test_cancelling_a_paid_order_is_refused_until_refunded(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer, variant, wh = await _shop(db, tenant_id)
    order = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 2}], warehouse_id=wh.id
    )
    payment = await OrderService.add_payment(
        db, tenant_id, order.id, method="cash", amount="200.00"
    )
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert (balance.on_hand, balance.reserved) == (8, 0)  # converted sale

    with pytest.raises(ConflictError):
        await OrderService.cancel_order(db, tenant_id, order.id)
    await db.flush()
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert (balance.on_hand, balance.reserved) == (8, 0)

    # After a full refund the cancel goes through AND the goods come back.
    await OrderService.register_refund(db, tenant_id, order.id, payment.id, amount="200.00")
    cancelled = await OrderService.cancel_order(db, tenant_id, order.id)
    assert cancelled.status == "cancelled"
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert (balance.on_hand, balance.reserved) == (10, 0)


async def test_cancelling_an_unpaid_confirmed_sale_restocks_it(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer, variant, wh = await _shop(db, tenant_id)
    order = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 3}], warehouse_id=wh.id
    )
    await OrderService.confirm_sale(db, tenant_id, order.id)
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert (balance.on_hand, balance.reserved) == (7, 0)

    await OrderService.cancel_order(db, tenant_id, order.id)
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert (balance.on_hand, balance.reserved) == (10, 0)


async def test_cancel_never_frees_another_orders_hold(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer, variant, wh = await _shop(db, tenant_id)
    held = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 4}], warehouse_id=wh.id
    )
    # A second order whose reservation already expired and was swept: it holds
    # nothing, so cancelling it must not touch the first order's hold.
    from app.modules.inventory.models import InventoryReservation

    stale = await OrderService.create_order(
        db, tenant_id, customer.id, [{"variant_id": variant.id, "quantity": 2}], warehouse_id=wh.id
    )
    rows = (
        (
            await db.execute(
                select(InventoryReservation).where(InventoryReservation.order_id == stale.id)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = "EXPIRED"
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    balance.reserved -= 2  # the expiry sweep already freed the stale hold
    await db.flush()
    assert (await _balance(db, tenant_id, variant.id, wh.id)).reserved == 4

    await OrderService.cancel_order(db, tenant_id, stale.id)
    assert (await _balance(db, tenant_id, variant.id, wh.id)).reserved == 4
    assert held.status == "pending"


# ------------------------------------------------------- cancelled POS sale ----


async def test_a_voided_sale_cannot_be_returned_again(db, tenant_ctx):
    shift, variant, customer = await till(db, tenant_ctx)
    await start_day(db, tenant_ctx, shift.register_id)
    result = await sell(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
    )
    order_id = result["order_id"]
    await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=order_id,
        reason="wrong size",
        shift_override=True,
    )
    with pytest.raises(ConflictError):
        await PosService.return_sale(
            db,
            tenant_ctx.tenant_id,
            shift.id,
            order_id=order_id,
            lines=[{"variant_id": str(variant.id), "quantity": 1}],
            shift_override=True,
        )


async def test_void_books_the_cost_layer_once_for_duplicate_lines(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    customer, variant, wh = await _shop(db, tenant_id, stock=10)
    # Cost the shelf: 10 units at 40.00 in one FIFO layer.
    from app.modules.inventory.services.valuation import ValuationService

    await ValuationService.create_cost_layer(
        db,
        tenant_id,
        variant_id=variant.id,
        warehouse_id=wh.id,
        quantity=10,
        unit_cost=D("40.0000"),
        source_type="purchase_order",
        source_id=uuid.uuid4(),
    )
    order = await OrderService.create_order(
        db,
        tenant_id,
        customer.id,
        [
            {"variant_id": variant.id, "quantity": 2},
            {"variant_id": variant.id, "quantity": 3},
        ],
        warehouse_id=wh.id,
    )
    await OrderService.confirm_sale(db, tenant_id, order.id)

    from app.modules.inventory.stock_view import VoidGateway

    await VoidGateway.restore_sold_stock(
        db,
        tenant_id,
        order_id=order.id,
        warehouse_id=wh.id,
        lines=[(variant.id, 2), (variant.id, 3)],
    )
    await db.flush()
    balance = await _balance(db, tenant_id, variant.id, wh.id)
    assert balance.on_hand == 10
    layers = (
        (
            await db.execute(
                select(InventoryMovement).where(
                    InventoryMovement.tenant_id == tenant_id,
                    InventoryMovement.reason == "void",
                    InventoryMovement.reference_id == order.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert sum(m.quantity for m in layers) == 5
    # The restored FIFO layers are worth what the sale booked: 5 units at the
    # 40.00 they cost — not twice that, once per duplicate line.
    from app.modules.inventory.models import InventoryCostLayer

    void_layers = (
        (
            await db.execute(
                select(InventoryCostLayer).where(
                    InventoryCostLayer.tenant_id == tenant_id,
                    InventoryCostLayer.source_type == "void",
                    InventoryCostLayer.source_id == order.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert sum(layer.remaining_quantity for layer in void_layers) == 5
    restored_value = sum(
        (D(str(layer.unit_cost)) * layer.remaining_quantity for layer in void_layers), D("0")
    )
    assert restored_value == D("200.0000")


# ---------------------------------------------------------------- financial ----


async def test_ledger_refuses_an_account_outside_the_tenant(db, tenant_ctx):
    mine = await FinancialService.create_account(
        db, tenant_ctx.tenant_id, code="1010", name="Cash", account_type="ASSET", currency="EGP"
    )
    # An id that is not one of THIS tenant's accounts — another shop's account
    # reads exactly like this through the tenant scope.
    foreign_id = uuid.uuid4()
    with pytest.raises((ValidationError, ConflictError)):
        await FinancialService.post_transaction(
            db,
            tenant_ctx.tenant_id,
            reference_type="manual",
            currency="EGP",
            entries=[
                EntryCreate(account_id=foreign_id, entry_type="DEBIT", amount=D("10")),
                EntryCreate(account_id=mine.account_id, entry_type="CREDIT", amount=D("10")),
            ],
        )


async def test_trial_balance_only_sums_the_named_currency(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    egp_cash = await FinancialService.create_account(
        db, tenant_id, code="1010", name="Cash EGP", account_type="ASSET", currency="EGP"
    )
    egp_rev = await FinancialService.create_account(
        db, tenant_id, code="4010", name="Sales EGP", account_type="REVENUE", currency="EGP"
    )
    usd_cash = await FinancialService.create_account(
        db, tenant_id, code="1020", name="Cash USD", account_type="ASSET", currency="USD"
    )
    usd_rev = await FinancialService.create_account(
        db, tenant_id, code="4020", name="Sales USD", account_type="REVENUE", currency="USD"
    )
    await FinancialService.post_transaction(
        db,
        tenant_id,
        reference_type="manual",
        currency="EGP",
        entries=[
            EntryCreate(account_id=egp_cash.account_id, entry_type="DEBIT", amount=D("100")),
            EntryCreate(account_id=egp_rev.account_id, entry_type="CREDIT", amount=D("100")),
        ],
    )
    await FinancialService.post_transaction(
        db,
        tenant_id,
        reference_type="manual",
        currency="USD",
        entries=[
            EntryCreate(account_id=usd_cash.account_id, entry_type="DEBIT", amount=D("7")),
            EntryCreate(account_id=usd_rev.account_id, entry_type="CREDIT", amount=D("7")),
        ],
    )
    balance = await FinancialService.get_trial_balance(db, tenant_id, currency="EGP")
    assert balance.total_debits == D("100.0000")
    assert {item.code for item in balance.items} == {"1010", "4010"}


# ------------------------------------------------------------------- money ----


def test_a_huge_exponent_amount_is_a_validation_refusal_not_a_crash():
    with pytest.raises(ValueError):
        to_money("1e100", "discount_total")
    with pytest.raises(ValueError):
        exact_money("1e100", "amount")
    with pytest.raises(ValueError):
        to_money("-1e100", "discount_total")


async def test_a_ledger_key_reused_for_another_customer_is_refused(db, tenant_ctx):
    from app.modules.customer_accounts.service import CustomerAccountService

    tenant_id = tenant_ctx.tenant_id
    first, _v, _w = await _shop(db, tenant_id)
    second = await CustomerService.get_or_create_by_identity(
        db,
        tenant_id,
        "whatsapp",
        f"wa-{uuid.uuid4().hex[:10]}",
        name="Second",
        phone=f"+2010{uuid.uuid4().hex[:8]}",
    )
    await CustomerAccountService.open_account(db, tenant_id, first.id)
    await CustomerAccountService.open_account(db, tenant_id, second.id)
    await CustomerAccountService.take_deposit(
        db, tenant_id, first.id, amount="50.00", idempotency_key="dup-key"
    )
    # Same key, different customer: a replay would silently drop this deposit.
    with pytest.raises(ConflictError):
        await CustomerAccountService.take_deposit(
            db, tenant_id, second.id, amount="50.00", idempotency_key="dup-key"
        )
    # The identical retry still replays.
    again = await CustomerAccountService.take_deposit(
        db, tenant_id, first.id, amount="50.00", idempotency_key="dup-key"
    )
    assert D(str(again.amount)) == D("-50.00")
