"""An exchange reads as ONE «استبدال» row, and neither half is listed again as sale or return.

U-05 (live UX on fihrist.world): an exchange showed up as a `sale 299.00` row and a
`return 149.99` row with the same instant, and `GET /activity?kinds=exchange` answered
`422 unknown kind`. The pair is stored truthfully (the new sale receipt names the return it was
traded against), so the timeline can name it: the sale and return branches now skip both halves
and the exchange branch states the money that actually changed hands.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.activity.router import _kinds
from app.modules.activity.service import KINDS, ActivityService
from tests._pos_sell import sell as pos_sell
from tests.test_pos_exchange import _customer, _register, _sellable_variant


async def _exchange_pair(db, tenant_ctx, *, old_price="25.00", new_price="40.00"):
    """A real exchange: sell the old item, then trade it for a pricier one."""
    from app.modules.pos.service import PosService

    register = await _register(db, tenant_ctx)
    pos_session = await PosService.open_session(db, tenant_ctx.tenant_id, register.id)
    old = await _sellable_variant(db, tenant_ctx, price=old_price)
    new = await _sellable_variant(db, tenant_ctx, price=new_price)
    customer = await _customer(db, tenant_ctx)
    sold = await pos_sell(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        customer_id=customer.id,
        items=[{"variant_id": str(old.id), "quantity": 1}],
        tenders=[{"method": "cash", "amount": old_price}],
    )
    result = await PosService.exchange(
        db,
        tenant_ctx.tenant_id,
        pos_session.id,
        order_id=sold["order_id"],
        return_lines=[{"variant_id": str(old.id), "quantity": 1}],
        new_lines=[{"variant_id": str(new.id), "quantity": 1}],
        restock=True,
    )
    return result


def test_the_route_accepts_the_exchange_kind() -> None:
    assert "exchange" in KINDS
    assert _kinds("exchange") == ("exchange",)
    # still refuses a kind that does not exist
    with pytest.raises(HTTPException) as refused:
        _kinds("exhcange")
    assert refused.value.status_code == 422


async def test_an_exchange_is_one_row_worth_the_difference(db, tenant_ctx) -> None:
    result = await _exchange_pair(db, tenant_ctx, old_price="25.00", new_price="40.00")

    rows, _ = await ActivityService.feed(db, tenant_ctx.tenant_id, kinds=("exchange",), limit=10)
    mine = [r for r in rows if str(r["ref_id"]) == str(result["new_receipt_id"])]
    assert len(mine) == 1, rows
    row = mine[0]
    assert row["kind"] == "exchange"
    # 40.00 traded for 25.00: the owner collected 15.00, not 40.00 and not 25.00.
    assert Decimal(row["amount"]) == Decimal("15.00")
    assert row["detail"] == "exchange" and row["before_value"]


async def test_neither_half_is_listed_again_as_a_sale_or_a_return(db, tenant_ctx) -> None:
    result = await _exchange_pair(db, tenant_ctx)

    rows, _ = await ActivityService.feed(
        db, tenant_ctx.tenant_id, kinds=("sale", "return", "exchange"), limit=50
    )
    refs = [(r["kind"], str(r["ref_id"])) for r in rows]
    assert ("exchange", str(result["new_receipt_id"])) in refs
    # the new sale receipt must not ALSO appear as a sale, nor the paired return as a return
    assert ("sale", str(result["new_receipt_id"])) not in refs
    assert ("return", str(result["return_receipt_id"])) not in refs
    assert all(
        r["kind"] != "return" or str(r["ref_id"]) != str(result["return_receipt_id"]) for r in rows
    )
