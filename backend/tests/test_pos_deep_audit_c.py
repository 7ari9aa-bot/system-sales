"""Deep audit C: voided sales, log truncation, and the write-only vault.

A void cancels the ORDER, but receipt list/detail rows carried no order
status, so the till showed the voided invoice as a live sale, counted it in
the sales-log totals, and offered it for return. The logs also fanned out
one request per shift over the sessions endpoint's 50-row default, silently
dropping older returns/exchanges. And cash drops could be written but never
read back.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.pos.service import PosService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_exchange import _customer, _register, _sellable_variant

pytestmark = pytest.mark.usefixtures("db")


async def _till(db, tenant_ctx):
    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(
        db,
        tenant_ctx.tenant_id,
        register.id,
        opened_by=tenant_ctx.user.id,
        cashier_user_id=tenant_ctx.user.id,
    )
    return pos_session, await _customer(db, tenant_ctx)


async def _sell(db, tenant_ctx, pos_session, customer, variant, qty, price):
    return await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        actor_user_id=tenant_ctx.user.id,
        items=[{"variant_id": str(variant.id), "quantity": qty}],
        tenders=[{"method": "cash", "amount": str(Decimal(price) * qty)}],
    )


async def test_a_voided_sale_carries_its_cancelled_status_everywhere(db, tenant_ctx):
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

    rows = await PosService.list_receipts(db, tenant_ctx.tenant_id, pos_session.id)
    by_order = {r["order_id"]: r for r in rows if r["kind"] == "sale"}
    assert by_order[voided["order_id"]]["order_status"] == "cancelled"
    assert by_order[kept["order_id"]]["order_status"] != "cancelled"

    detail = await PosService.get_receipt(db, tenant_ctx.tenant_id, voided["receipt_id"])
    assert detail["order"]["status"] == "cancelled"
    # The seller is resolved server-side, not guessed from the shift.
    assert detail["receipt"]["sold_by_name"] == tenant_ctx.user.full_name

    # The return picker's search never offers a voided sale.
    number = by_order[voided["order_id"]]["number"]
    assert await PosService.search_receipts(db, tenant_ctx.tenant_id, q=number) == []


async def test_all_receipts_pages_across_shifts_without_truncation(db, tenant_ctx):
    pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="10.00", stock=50)
    for _ in range(3):
        await _sell(db, tenant_ctx, pos_session, customer, variant, 1, "10.00")

    page1 = await PosService.list_all_receipts(db, tenant_ctx.tenant_id, limit=2, offset=0)
    page2 = await PosService.list_all_receipts(db, tenant_ctx.tenant_id, limit=2, offset=2)
    assert len(page1) == 2
    assert len(page2) == 1
    assert {r["id"] for r in page1}.isdisjoint({r["id"] for r in page2})


async def test_a_return_row_carries_its_own_lines_not_the_whole_sale(db, tenant_ctx):
    pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="25.00", stock=50)
    sold = await _sell(db, tenant_ctx, pos_session, customer, variant, 4, "25.00")
    await PosService.return_sale(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        actor_user_id=tenant_ctx.user.id,
        lines=[{"variant_id": str(variant.id), "quantity": 1}],
    )

    rows = await PosService.list_all_receipts(db, tenant_ctx.tenant_id)
    ret = next(r for r in rows if r["kind"] == "return")
    assert ret["pieces"] == 1
    assert len(ret["lines"]) == 1
    assert ret["lines"][0]["quantity"] == 1
    assert Decimal(ret["lines"][0]["total"]) == Decimal("25.00")


async def test_the_vault_ledger_reads_back_what_was_dropped(db, tenant_ctx):
    pos_session, customer = await _till(db, tenant_ctx)
    variant = await _sellable_variant(db, tenant_ctx, price="100.00", stock=50)
    await _sell(db, tenant_ctx, pos_session, customer, variant, 5, "100.00")
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        direction="out",
        reason="cash_drop",
        amount=Decimal("300.00"),
        notes="توريد خزنة",
        actor_user_id=tenant_ctx.user.id,
    )
    # Both movements share this transaction's now(); age the drop so
    # "newest first" is a fact, not a uuid coin flip.
    await db.execute(
        text(
            "UPDATE pos_cash_movements SET created_at = created_at - interval '1 minute' "
            "WHERE tenant_id = :t AND reason = 'cash_drop'"
        ),
        {"t": tenant_ctx.tenant_id},
    )
    await PosService.add_cash_movement(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        direction="in",
        reason="pay_in",
        amount=Decimal("50.00"),
        actor_user_id=tenant_ctx.user.id,
    )

    ledger = await PosService.vault_ledger(db, tenant_ctx.tenant_id)
    assert Decimal(ledger["dropped_total"]) == Decimal("300.00")
    assert Decimal(ledger["pay_in_total"]) == Decimal("50.00")
    assert Decimal(ledger["pay_out_total"]) == Decimal("0.00")
    # Newest first, as the ledger contract states.
    assert [m["reason"] for m in ledger["movements"]] == ["pay_in", "cash_drop"]
