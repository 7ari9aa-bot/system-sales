"""Customer-account (credit/deposit) settlement across POS returns/exchanges.

Relocated from the removed customer-value suite: these pin the general
account-leg fixes (debt/deposit follow the goods, returned sales are
terminal, cancelling an on-account order cancels its debt) that must
survive independently of store credit / gift cards / loyalty.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.core.errors import ConflictError
from tests.test_pos_returns import _customer

D = Decimal


async def _order(db, tenant_id, customer_id, *, total="250.00", status="completed"):
    from app.modules.orders.models import Order

    order = Order(
        tenant_id=tenant_id,
        number=f"T-{uuid.uuid4().hex[:10]}",
        customer_id=customer_id,
        status=status,
        currency="EGP",
        grand_total=D(total),
        placed_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    return order


async def _outbox_payloads(db, tenant_id, event_type):
    from sqlalchemy import text

    return (
        (
            await db.execute(
                text(
                    "SELECT payload FROM outbox_events "
                    "WHERE meta->>'tenant_id' = :t "
                    "AND payload->>'event_type' = :type"
                ),
                {"t": str(tenant_id), "type": event_type},
            )
        )
        .scalars()
        .all()
    )


async def test_exchange_against_account_and_deposit_then_return_cancels_debt(
    db, tenant_ctx
) -> None:
    """Debt/deposit move to the replacement; its return cancels/restores."""
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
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
    assert sold["deposit_used"] == "30.00" and sold["on_account"] == "50.00"
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    pos_session = await _today(db, tenant_ctx, register)
    replacement = await _sellable_variant(db, tenant_ctx, price="100.00")
    result = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    # The debt is computed against the replacement now, unchanged in total.
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, result["new_order_id"]) == D("80.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, sold["order_id"]) == D("0.00")
    # Returning the replacement cancels the 50 debt and restores the
    # 30 deposit (negative balance: the shop holds the customer's money).
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=result["new_order_id"],
        lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    assert D(returned["refunded"]) == D("100.00")
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


async def test_second_generation_exchange_moves_account_leg_again(db, tenant_ctx) -> None:
    """Exchange of a replacement: debt/deposit follow the goods twice."""
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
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
    pos_session = await _today(db, tenant_ctx, register)
    first = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchange1 = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(first.id), "quantity": 1}],
    )
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange1["new_order_id"]) == D(
        "80.00"
    )
    second = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchange2 = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=exchange1["new_order_id"],
        return_lines=[{"variant_id": str(first.id), "quantity": 1}],
        new_lines=[{"variant_id": str(second.id), "quantity": 1}],
    )
    # The leg stands against the second replacement now, total unchanged.
    assert await Accounts.balance(db, t, customer.id) == D("50.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange2["new_order_id"]) == D(
        "80.00"
    )
    assert await Accounts.unpaid_on_order(db, t, customer.id, exchange1["new_order_id"]) == D(
        "0.00"
    )
    # Returning the second replacement cancels the debt and restores
    # the deposit exactly once.
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=exchange2["new_order_id"],
        lines=[{"variant_id": str(second.id), "quantity": 1}],
    )
    assert D(returned["refunded"]) == D("100.00")
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


async def test_cheaper_exchange_on_a_no_payments_till_settles_debt_and_deposit(
    db, tenant_ctx
) -> None:
    """Record-only till, cheaper replacement: the difference cancels account value.

    The whole account leg (debt + consumed deposit) moved onto the
    replacement and the difference settled nothing, so the customer
    kept owing for value the cheaper goods no longer stood against.
    """
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert sold["deposit_used"] == "30.00" and sold["on_account"] == "70.00"
    assert await Accounts.balance(db, t, customer.id) == D("70.00")
    # The till stops recording payments before the exchange.
    await SettingsService(db, t).set("pos.take_payments", False)
    pos_session = await _today(db, tenant_ctx, register)
    cheaper = await _sellable_variant(db, tenant_ctx, price="70.00")
    result = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(cheaper.id), "quantity": 1}],
    )
    # Goods 70, deposit 30 consumed against them: 40 still owed, and the
    # leg standing on the replacement is the deposit plus that debt.
    assert await Accounts.balance(db, t, customer.id) == D("40.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, result["new_order_id"]) == D("70.00")
    assert await Accounts.unpaid_on_order(db, t, customer.id, sold["order_id"]) == D("0.00")


async def test_cancelling_an_on_account_order_cancels_its_debt(db, tenant_ctx) -> None:
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.orders.service import OrderService
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService
    from tests.test_pos_take_payments import _shop

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)
    await SettingsService(db, t).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    await Accounts.take_deposit(db, t, customer.id, amount="30")
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[],
        on_account=True,
        actor_user_id=tenant_ctx.user.id,
    )
    assert await Accounts.balance(db, t, customer.id) == D("70.00")
    await OrderService.cancel_order(db, t, sold["order_id"])
    assert await Accounts.balance(db, t, customer.id) == D("-30.00")


async def test_voiding_a_returned_sale_does_not_restock_twice(db, tenant_ctx) -> None:
    """A ``returned`` sale's goods are already back; a void must refuse."""
    from sqlalchemy import text

    from app.modules.inventory.service import InventoryService
    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx, stock=5)
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        t,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    assert await InventoryService.total_on_hand(db, t, variant.id) == 4
    # The order-return saga closed it as returned (goods restocked there,
    # no POS return line for the void's cap to see).
    await db.execute(
        text("UPDATE orders SET status = 'returned' WHERE tenant_id = :t AND id = :oid"),
        {"t": t, "oid": sold["order_id"]},
    )
    await db.flush()
    with pytest.raises(ConflictError, match="already returned"):
        await PosService.void_sale(
            db,
            t,
            pos_session.id,
            order_id=sold["order_id"],
            reason="المقاس غلط",
            actor_user_id=tenant_ctx.user.id,
            shift_override=True,
        )
    assert await InventoryService.total_on_hand(db, t, variant.id) == 4


async def test_exchange_against_a_returned_sale_is_refused(db, tenant_ctx) -> None:
    from sqlalchemy import text

    from app.modules.pos.service import PosService
    from tests._pos_sell import sell as pos_sell
    from tests.test_pos_returns import _register, _sellable_variant

    t = tenant_ctx.tenant_id
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, t, register.id)
    variant = await _sellable_variant(db, tenant_ctx)
    replacement = await _sellable_variant(db, tenant_ctx, price="25.00")
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        t,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    # The order-return saga closed it as returned (no POS return line).
    await db.execute(
        text("UPDATE orders SET status = 'returned' WHERE tenant_id = :t AND id = :oid"),
        {"t": t, "oid": sold["order_id"]},
    )
    await db.flush()
    with pytest.raises(ConflictError):
        await PosService.exchange(
            db,
            t,
            pos_session.id,
            order_id=sold["order_id"],
            return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
            new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
        )


async def test_returning_an_exchange_credit_card_replacement_waits_for_terminal(
    db, tenant_ctx
) -> None:
    """The replacement's exchange-credit card leg is the customer's card money.

    Returning it must wait for the terminal confirmation like any card
    reversal, not land ``processed`` because the leg was internal when
    the exchange created it.
    """
    from app.modules.pos.service import PosService
    from tests.test_pos_returns import _sellable_variant
    from tests.test_pos_take_payments import _shop, _today

    t = tenant_ctx.tenant_id
    register, variant, customer = await _shop(db, tenant_ctx)  # 100.00 variant
    sold = await PosService.record_sale(
        db,
        t,
        register.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=[{"method": "card", "amount": "100.00"}],
        actor_user_id=tenant_ctx.user.id,
    )
    pos_session = await _today(db, tenant_ctx, register)
    replacement = await _sellable_variant(db, tenant_ctx, price="100.00")
    exchanged = await PosService.exchange(
        db,
        t,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(variant.id), "quantity": 1}],
        new_lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    returned = await PosService.return_sale(
        db,
        t,
        pos_session.id,
        order_id=exchanged["new_order_id"],
        lines=[{"variant_id": str(replacement.id), "quantity": 1}],
    )
    # Promised, not processed: nothing refunded until the terminal confirms.
    assert D(returned["refunded"]) == D("0.00")
    awaiting = returned["awaiting_confirmation"]
    assert [(row["method"], D(row["amount"])) for row in awaiting] == [("card", D("100.00"))]
    confirmed = await PosService.confirm_refund(
        db, t, uuid.UUID(awaiting[0]["refund_id"]), "RRN-434"
    )
    assert confirmed["status"] == "processed"


async def test_account_reversal_emits_event(db, tenant_ctx) -> None:
    from app.core.customer_value import reverse_order_account_balance
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts

    t = tenant_ctx.tenant_id
    customer = await _customer(db, tenant_ctx)
    await Accounts.open_account(db, t, customer.id, credit_limit="500")
    order = await _order(db, t, customer.id, total="100.00", status="completed")
    await Accounts.charge(db, t, customer.id, sale_total="100", order_id=order.id)
    reversed_amount = await reverse_order_account_balance(db, t, order_id=order.id)
    assert reversed_amount == D("100.00")
    events = await _outbox_payloads(db, t, "customer_account.order_reversed")
    assert len(events) == 1
    assert events[0]["amount"] == "-100.00"
    assert events[0]["order_id"] == str(order.id)
