"""Shift-close criticals: returns netted, blind count, approver identity, held carts.

Four defects, one close:
* the per-method close target was GROSS collected, so a return read as a shortage;
* the expected figure was handed to any ``orders:read`` caller via close-preview /
  drawer / session / report, so the "blind" count was counting towards the screen;
* a manager-PIN approval was recorded against the cashier who stayed signed in;
* closing zeroed held carts (المعلقة), including on the stale-day auto-close.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.modules.pos.service import PosService
from app.modules.settings.service import SettingsService
from tests.test_pos_refunds import _paid_till, _sale

D = Decimal


async def _split_sale_with_returns(db, tenant_ctx):
    """500 sale (200 cash + 300 card); 200 back in cash, 100 back on card (pending)."""
    shift, variant, customer = await _paid_till(db, tenant_ctx, methods=("cash", "card"))
    sold = await _sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        quantity=5,
        payments=[
            {"method": "cash", "amount": "200.00"},
            {"method": "card", "amount": "300.00", "reference": "AUTH-1"},
        ],
    )
    for qty in (2, 1):
        await PosService.return_sale(
            db,
            tenant_ctx.tenant_id,
            shift.id,
            order_id=sold["order_id"],
            lines=[{"variant_id": str(variant.id), "quantity": qty}],
        )
    return shift


async def test_close_count_subtracts_returns_per_method(db, tenant_ctx):
    shift = await _split_sale_with_returns(db, tenant_ctx)

    summary = await PosService.drawer_summary(db, tenant_ctx.tenant_id, shift.id)
    # Cash: 200 in, 200 back out. Card: 300 captured, 100 reversal promised.
    assert summary["by_method"] == {"cash": "0.00", "card": "200.00"}
    preview = await PosService.close_preview(db, tenant_ctx.tenant_id, shift.id)
    assert preview["by_method"] == {"cash": "0.00", "card": "200.00"}

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.settle_payment_methods", True)
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        counted_cash="0.00",
        counted_methods={"card": "200.00"},
    )
    assert closed.variance == D("0.00")
    from sqlalchemy import select

    from app.modules.pos.models import PosSessionReconciliation

    rows = (
        (
            await db.execute(
                select(PosSessionReconciliation).where(
                    PosSessionReconciliation.session_id == shift.id
                )
            )
        )
        .scalars()
        .all()
    )
    by_method = {r.method: r for r in rows}
    assert by_method["card"].expected_amount == D("200.00")
    assert by_method["card"].variance == D("0.00")


async def test_blind_count_withholds_expected_until_close(db, tenant_ctx):
    shift = await _split_sale_with_returns(db, tenant_ctx)
    tid = tenant_ctx.tenant_id

    drawer = await PosService.drawer_summary(db, tid, shift.id, reveal_expected=False)
    assert drawer["blind"] is True
    assert drawer["expected_cash"] is None
    # Method names survive (the screen must ask for the card count); amounts do not,
    # and the fully-refunded cash method is not named at all.
    assert drawer["by_method"] == {"card": None}

    preview = await PosService.close_preview(db, tid, shift.id, reveal_expected=False)
    assert preview["blind"] is True
    assert preview["by_method"] == {"card": None}
    for key in ("sales_total", "returns_total", "closing_balance", "net_sales"):
        assert preview[key] is None, key
    assert preview["invoice_count"] == 1

    detail = await PosService.get_session(db, tid, shift.id, reveal_expected=False)
    assert detail["expected_now"] is None
    assert detail["inflow"] is None and detail["outflow"] is None

    report = await PosService.session_report(db, tid, shift.id, reveal_expected=False)
    assert report["closing_balance"] is None
    assert report["sales"]["total"] is None

    # A manager (reveal) still sees the target while the shift is open.
    seen = await PosService.drawer_summary(db, tid, shift.id, reveal_expected=True)
    assert seen["expected_cash"] == "0.00"
    assert seen["by_method"] == {"cash": "0.00", "card": "200.00"}

    # After the count is committed the same cashier read reveals (the Z-report).
    await PosService.close_session(
        db, tid, shift.id, counted_cash="0.00", counted_methods={"card": "200.00"}
    )
    after = await PosService.drawer_summary(db, tid, shift.id, reveal_expected=False)
    assert after["blind"] is False
    assert after["expected_cash"] == "0.00"


async def test_manager_approval_is_recorded_as_the_manager_not_the_cashier(db, tenant_ctx):
    from app.core.security import hash_password
    from app.modules.identity.models import User

    manager = User(
        id=uuid.uuid4(),
        email=f"manager-{uuid.uuid4().hex[:8]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Manager",
    )
    db.add(manager)
    await db.flush()

    shift, _variant, _customer = await _paid_till(db, tenant_ctx, opening="200.00")
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set("pos.variance_approval_threshold", 5)

    # The cashier (tenant owner here, standing in for the signed-in till user) closes
    # 20 short; the approval came from the manager's PIN grant.
    closed = await PosService.close_session(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        closed_by=tenant_ctx.user.id,
        shift_override=True,
        approver_user_id=manager.id,
        counted_cash="180.00",
        variance_reason="باقي ناقص",
    )
    assert closed.variance_approved_by_user_id == manager.id
    assert closed.closed_by_user_id == tenant_ctx.user.id


def test_approval_refusal_does_not_leak_the_gap():
    from app.core.errors import ValidationError
    from app.modules.pos.tender import check_close_variance

    with pytest.raises(ValidationError) as excinfo:
        check_close_variance(
            variance_amount=D("-20.00"),
            reason="x",
            reason_required=True,
            approval_threshold=D("5.00"),
            may_approve=False,
        )
    assert "20" not in str(excinfo.value)
    assert "5" not in str(excinfo.value)


async def test_close_does_not_zero_held_carts_and_next_shift_carries_them(db, tenant_ctx):
    shift, variant, customer = await _paid_till(db, tenant_ctx)
    held = await PosService.hold_cart(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        label="Ahmed",
    )
    held_id = held.id

    await PosService.close_session(db, tenant_ctx.tenant_id, shift.id, counted_cash="0.00")
    still = await PosService.list_held_carts(db, tenant_ctx.tenant_id, shift.id)
    assert [h.id for h in still] == [held_id]

    nxt = await PosService.open_day(
        db, tenant_ctx.tenant_id, shift.register_id, opening_float="0.00"
    )
    carried = await PosService.list_held_carts(db, tenant_ctx.tenant_id, nxt.id)
    assert [h.id for h in carried] == [held_id]
    assert carried[0].label == "Ahmed"
