"""POS worker B: void vs credit debt, credit receipt balance, confirm idempotency.

* A void says the sale never existed, so the on-account part must stop being
  owed exactly like a return's unpaid part does — not only the collected
  tenders come back.
* A credit sale's receipt must say what went on account and what the customer
  owes in total; paid-vs-total alone hid the balance.
* Confirming a pending refund is a retryable terminal recording: the same
  reference again replays the same answer (Stripe-style idempotency), a
  different reference is still a conflict.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from tests.test_pos_refunds import _paid_till, _refund_rows

pytestmark = pytest.mark.asyncio


async def _credit_sale(db, tenant_ctx, shift, variant, customer, *, payments):
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts
    from app.modules.pos.service import PosService
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set("pos.allow_sale_on_account", True)
    await Accounts.open_account(db, tenant_ctx.tenant_id, customer.id, credit_limit="100000")
    return await PosService.record_sale(
        db,
        tenant_ctx.tenant_id,
        shift.register_id,
        items=[{"variant_id": str(variant.id), "quantity": 1}],
        customer_id=customer.id,
        payments=payments,
        on_account=True,
        idempotency_key=f"credit-{uuid.uuid4().hex[:8]}",
    )


async def _void(db, tenant_ctx, shift, order_id):
    from app.modules.pos.service import PosService

    return await PosService.void_sale(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=order_id,
        reason="اتلغت الفاتورة",
        actor_user_id=tenant_ctx.user.id,
        shift_override=True,
    )


async def test_voiding_a_part_paid_credit_sale_cancels_the_debt(db, tenant_ctx):
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    sold = await _credit_sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        payments=[{"method": "cash", "amount": "30.00"}],
    )
    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("70.00")

    out = await _void(db, tenant_ctx, shift, sold["order_id"])

    # The 30 collected comes back out of the drawer; the 70 never collected
    # stops being owed instead of surviving the void.
    assert Decimal(out["refunded"]) == Decimal("30.00")
    assert Decimal(out["uncollected"]) == Decimal("70.00")
    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("0.00")


async def test_voiding_a_fully_on_account_sale_cancels_the_whole_debt(db, tenant_ctx):
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    sold = await _credit_sale(db, tenant_ctx, shift, variant, customer, payments=[])
    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("100.00")

    out = await _void(db, tenant_ctx, shift, sold["order_id"])

    assert Decimal(out["refunded"]) == Decimal("0.00")
    assert Decimal(out["uncollected"]) == Decimal("100.00")
    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("0.00")


async def test_voiding_one_credit_sale_leaves_the_other_invoice_owed(db, tenant_ctx):
    from app.modules.customer_accounts.service import CustomerAccountService as Accounts

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    first = await _credit_sale(db, tenant_ctx, shift, variant, customer, payments=[])
    await _credit_sale(db, tenant_ctx, shift, variant, customer, payments=[])
    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("200.00")

    await _void(db, tenant_ctx, shift, first["order_id"])

    assert await Accounts.balance(db, tenant_ctx.tenant_id, customer.id) == Decimal("100.00")


async def test_credit_receipt_shows_on_account_and_total_balance(db, tenant_ctx):
    from app.modules.pos.service import PosService

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    # An earlier invoice already owes 100, so the receipt's balance is the
    # customer's whole debt, not only this invoice's part.
    await _credit_sale(db, tenant_ctx, shift, variant, customer, payments=[])
    sold = await _credit_sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        payments=[{"method": "cash", "amount": "30.00"}],
    )

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])

    account = receipt["order"]["account"]
    assert Decimal(account["on_account"]) == Decimal("70.00")
    assert Decimal(account["deposit_used"]) == Decimal("0.00")
    assert Decimal(account["customer_balance"]) == Decimal("170.00")


async def test_plain_paid_receipt_carries_no_account_balance(db, tenant_ctx):
    from app.modules.pos.service import PosService
    from tests.test_pos_refunds import _sale

    shift, variant, customer = await _paid_till(db, tenant_ctx)
    sold = await _sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        payments=[{"method": "cash", "amount": "100.00"}],
    )

    receipt = await PosService.get_receipt(db, tenant_ctx.tenant_id, sold["receipt_id"])

    account = receipt["order"]["account"]
    assert Decimal(account["on_account"]) == Decimal("0.00")
    assert account["customer_balance"] is None


async def test_confirming_a_pending_refund_twice_with_same_reference_replays(db, tenant_ctx):
    from app.modules.errors import ConflictError
    from app.modules.pos.service import PosService
    from tests.test_pos_refunds import _sale

    shift, variant, customer = await _paid_till(db, tenant_ctx, methods=("cash", "card"))
    sold = await _sale(
        db,
        tenant_ctx,
        shift,
        variant,
        customer,
        payments=[{"method": "card", "amount": "100.00", "reference": "AUTH-9"}],
    )
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        shift.id,
        order_id=sold["order_id"],
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )
    refund = (await _refund_rows(db, tenant_ctx))[0]
    assert refund.status == "pending"

    first = await PosService.confirm_refund(db, tenant_ctx.tenant_id, refund.id, "RRN-42")
    # A retry after a lost response: same refund, same terminal reference.
    replay = await PosService.confirm_refund(db, tenant_ctx.tenant_id, refund.id, " RRN-42 ")

    assert replay == first
    assert replay["status"] == "processed"
    rows = await _refund_rows(db, tenant_ctx)
    assert len(rows) == 1
    # A different reference is a different reversal claim: still refused.
    with pytest.raises(ConflictError):
        await PosService.confirm_refund(db, tenant_ctx.tenant_id, refund.id, "RRN-43")
