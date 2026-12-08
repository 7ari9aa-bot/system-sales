"""A drawer belongs to the cashier who holds it: nobody else rings, refunds or closes on it.

The open path was already guarded (one open drawer per user, the user must operate the profile), but
every OTHER operation took a session id and trusted it. Cashier A could ring a sale into cashier B's
every OTHER operation took a session id and trusted it. Cashier A could ring a sale into B's
or holds pos:override (a manager closing for an absent cashier).

Two cases are deliberately left alone:
  * a shift with NO holder (legacy, cashier_user_id IS NULL) behaves exactly as before;
  * an unknown actor on a shift that HAS a holder is refused: HTTP always supplies the user, so a
    missing one means an internal caller, and "unknown" must not be a way around the check.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.core.security import hash_password
from app.modules.errors import PermissionDeniedError
from app.modules.pos.service import PosService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_returns import _customer, _register, _sellable_variant

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _record_only(db, tenant_ctx):
    """This file tests who may work a drawer, not money: the shop records, never takes it.

    D24, phase 6: ``pos.take_payments`` defaults to on now — with it on, a manager's close
    demands a drawer count and a pay-out is refused from an empty drawer, so the ownership
    cases under test never reach the guard they are about. The sales here already go through
    the shared ``sell`` helper (record-only); the fixture covers the closes and cash
    movements that do not sell."""
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.take_payments", False)


async def _user(db, name):
    from app.modules.identity.models import User

    user = User(
        email=f"{name}-{uuid.uuid4().hex[:8]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name=name,
    )
    db.add(user)
    await db.flush()
    return user


async def _owned_shift(db, tenant_ctx):
    """B's open drawer, with a sold order on it, plus a stranger A."""
    holder = await _user(db, "holder")
    stranger = await _user(db, "stranger")
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(
        db, tenant_ctx.tenant_id, register.id, opened_by=holder.id, cashier_user_id=holder.id
    )
    variant = await _sellable_variant(db, tenant_ctx, price="50.00", stock=20)
    customer = await _customer(db, tenant_ctx)
    return shift, holder, stranger, variant, customer


def _items(variant):
    return [{"variant_id": str(variant.id), "quantity": 1}]


async def _sell(db, tenant_ctx, shift, variant, customer, **kw):
    return await pos_sell(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        customer_id=customer.id,
        items=_items(variant),
        **kw,
    )


async def test_the_holder_can_sell_on_their_own_drawer(db, tenant_ctx):
    shift, holder, _s, variant, customer = await _owned_shift(db, tenant_ctx)
    sold = await _sell(db, tenant_ctx, shift, variant, customer, actor_user_id=holder.id)
    assert Decimal(sold["grand_total"]) == Decimal("50.00")


async def test_a_manager_may_work_a_drawer_that_is_not_theirs(db, tenant_ctx):
    shift, _h, stranger, variant, customer = await _owned_shift(db, tenant_ctx)
    sold = await _sell(
        db, tenant_ctx, shift, variant, customer,
        actor_user_id=stranger.id, shift_override=True,
    )  # fmt: skip
    assert Decimal(sold["grand_total"]) == Decimal("50.00")


async def test_a_drawer_with_no_holder_behaves_as_before(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    shift = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    assert shift.cashier_user_id is None
    variant = await _sellable_variant(db, tenant_ctx, price="50.00", stock=20)
    customer = await _customer(db, tenant_ctx)
    anyone = await _user(db, "anyone")
    sold = await _sell(db, tenant_ctx, shift, variant, customer, actor_user_id=anyone.id)
    assert Decimal(sold["grand_total"]) == Decimal("50.00")
    again = await _sell(db, tenant_ctx, shift, variant, customer, actor_user_id=None)
    assert Decimal(again["grand_total"]) == Decimal("50.00")


async def test_a_stranger_cannot_close_it(db, tenant_ctx):
    shift, _h, stranger, _v, _c = await _owned_shift(db, tenant_ctx)
    with pytest.raises(PermissionDeniedError, match="drawer"):
        await PosService.close_session(db, tenant_ctx.tenant_id, shift.id, closed_by=stranger.id)


async def test_a_manager_can_close_an_absent_cashiers_drawer(db, tenant_ctx):
    shift, _h, stranger, _v, _c = await _owned_shift(db, tenant_ctx)
    closed = await PosService.close_session(
        db, tenant_ctx.tenant_id, shift.id, closed_by=stranger.id, shift_override=True,
    )  # fmt: skip
    assert closed.status == "CLOSED"


async def test_a_stranger_cannot_return_or_exchange_on_it(db, tenant_ctx):
    shift, holder, stranger, variant, customer = await _owned_shift(db, tenant_ctx)
    sold = await _sell(db, tenant_ctx, shift, variant, customer, actor_user_id=holder.id)
    order_id = sold["order_id"]
    with pytest.raises(PermissionDeniedError, match="drawer"):
        await PosService.return_sale(
            db, tenant_ctx.tenant_id, shift.id, order_id=order_id,
            lines=_items(variant), actor_user_id=stranger.id,
        )  # fmt: skip
    with pytest.raises(PermissionDeniedError, match="drawer"):
        await PosService.exchange(
            db, tenant_ctx.tenant_id, shift.id, order_id=order_id,
            return_lines=_items(variant), new_lines=_items(variant),
            actor_user_id=stranger.id,
        )  # fmt: skip


# --------------------------------------------------- cash expenses draw on the same drawer -----


async def _category(db, tenant_ctx):
    from tests.test_expenses import _category as make

    return await make(db, tenant_ctx)


async def _expense(db, tenant_ctx, shift, cat, *, by, **kw):
    from app.modules.expenses.service import ExpenseService

    return await ExpenseService.create(
        db,
        tenant_ctx.tenant_id,
        category_id=cat.id,
        description="أكياس",
        amount="20.00",
        payment_method="cash",
        session_id=shift.id,
        created_by=by,
        **kw,
    )


# --------------------------- the routes, a stranger at the till, with REAL role permissions -----


async def _stranger_ctx(db, tenant_ctx, stranger, role_code):
    from tests._pos_helpers import ctx_for as _ctx_for

    ctx = await _ctx_for(db, tenant_ctx, role_code)
    ctx.user = stranger
    return ctx


async def _grant(ctx, method="POST", path="/pos/test"):
    """What the real dependency makes of this caller (a manager is a grant, a cashier is not)."""
    from app.modules.pos.override import resolve_override

    return await resolve_override(ctx)


async def test_on_the_routes_a_cashier_is_refused_and_a_manager_is_not(db, tenant_ctx):
    from app.modules.pos.router import close_session

    shift, _h, stranger, _variant, _customer = await _owned_shift(db, tenant_ctx)
    staff = await _stranger_ctx(db, tenant_ctx, stranger, "staff")
    manager = await _stranger_ctx(db, tenant_ctx, stranger, "manager")

    with pytest.raises(PermissionDeniedError):
        await close_session(shift.id, staff, await _grant(staff))

    closed = await close_session(shift.id, manager, await _grant(manager))
    assert closed["status"] == "CLOSED"


async def test_a_stranger_cannot_take_cash_out_of_it_or_put_cash_in(db, tenant_ctx):
    """A pay-out takes cash out without a sale, so it needs the holder (or a manager) too."""
    shift, _h, stranger, _v, _c = await _owned_shift(db, tenant_ctx)
    for reason, direction in (("pay_out", "out"), ("cash_drop", "out"), ("pay_in", "in")):
        with pytest.raises(PermissionDeniedError, match="drawer"):
            await PosService.add_cash_movement(
                db, tenant_ctx.tenant_id, shift.id,
                direction=direction, reason=reason, amount="50.00", actor_user_id=stranger.id,
            )  # fmt: skip
    assert await PosService.list_cash_movements(db, tenant_ctx.tenant_id, shift.id) == []


async def test_the_holder_and_a_manager_can_move_cash_on_it(db, tenant_ctx):
    shift, holder, stranger, _v, _c = await _owned_shift(db, tenant_ctx)
    mine = await PosService.add_cash_movement(
        db, tenant_ctx.tenant_id, shift.id,
        direction="out", reason="pay_out", amount="20.00", actor_user_id=holder.id,
    )  # fmt: skip
    covered = await PosService.add_cash_movement(
        db, tenant_ctx.tenant_id, shift.id,
        direction="in", reason="pay_in", amount="5.00", actor_user_id=stranger.id,
        shift_override=True,
    )  # fmt: skip
    assert (mine.amount, covered.amount) == (Decimal("20.00"), Decimal("5.00"))


async def test_a_drawer_with_no_holder_still_takes_cash_movements(db, tenant_ctx):
    """A legacy shift with no holder behaves as before: cash can still be moved on it."""
    from tests.test_pos_returns import _register as register_for

    register = await register_for(db, tenant_ctx)
    shift = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    row = await PosService.add_cash_movement(
        db, tenant_ctx.tenant_id, shift.id,
        direction="out", reason="pay_out", amount="10.00", actor_user_id=None,
    )  # fmt: skip
    assert row.amount == Decimal("10.00")


async def test_an_unknown_actor_cannot_move_cash_on_a_held_drawer(db, tenant_ctx):
    """HTTP always names the user, so a missing one is an internal caller: not a way around it."""
    shift, _h, _s, _v, _c = await _owned_shift(db, tenant_ctx)
    with pytest.raises(PermissionDeniedError, match="drawer"):
        await PosService.add_cash_movement(
            db, tenant_ctx.tenant_id, shift.id,
            direction="out", reason="pay_out", amount="10.00", actor_user_id=None,
        )  # fmt: skip
