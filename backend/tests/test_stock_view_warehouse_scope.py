"""The stock screen can be narrowed to ONE branch, and a branch's shelf is never the chain's.

`GET /pos/stock` summed every warehouse. A shop with one branch read the right number by luck:
the moment it opens a second, the row the owner reads is the chain total while nothing on screen
says so, and a size that is out in this branch is hidden by stock sitting in another one. The
warehouse filter closes that gap.

Rules pinned here:
  * no warehouse picked -> the row is the whole shop's (unchanged behaviour, one-branch shops)
  * a picked warehouse -> the BALANCE is scoped to it; the ROWS are not, so a variant with
    nothing in that branch still appears at zero and lands in its "out" list honestly
  * reserved/quarantined in another branch is not held against this one
  * the totals follow the same scope (a card above a filtered grid must not describe the chain)
  * an id that is not one of THIS shop's warehouses is NOT FOUND, never an empty shelf: every
    row at zero would read as "the stock is gone"
  * the routes forward the parameter (a filter the API drops is the same bug with a dropdown on
    top of it)
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules.inventory.models import Warehouse
from app.modules.inventory.service import InventoryService
from app.modules.pos.router import count_stock as count_stock_route
from app.modules.pos.router import list_stock as list_stock_route
from app.modules.pos.router import stock_summary as stock_summary_route
from app.modules.pos.stock_view import StockViewService
from tests.test_inventory_stock_view import _variant

pytestmark = pytest.mark.asyncio


async def _second_warehouse(db: AsyncSession, tenant_ctx, name: str = "فرع تاني") -> Warehouse:
    """A branch that is not the default one. Stock moves into it like any other warehouse."""
    warehouse = Warehouse(
        tenant_id=tenant_ctx.tenant_id,
        name=name,
        code=f"WH-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    return warehouse


async def _move(db, tenant_ctx, variant_id, warehouse_id, quantity: int, direction="in") -> None:
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant_id,
        warehouse_id,
        direction=direction,
        quantity=quantity,
        reason="purchase" if direction == "in" else "adjustment",
    )


async def _row(db, tenant_ctx, variant, warehouse_id=None) -> dict:
    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, warehouse_id=warehouse_id)
    mine = [r for r in rows if r["variant_id"] == str(variant.id)]
    assert len(mine) == 1, "the variant must keep its row in every branch view"
    return mine[0]


async def test_without_a_warehouse_the_shelf_is_still_the_whole_shop(db, tenant_ctx) -> None:
    """One-branch shops keep reading exactly what they read before the filter existed."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=5)
    second = await _second_warehouse(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 3)

    assert (await _row(db, tenant_ctx, variant))["on_hand"] == 8


async def test_a_picked_warehouse_reads_only_that_branchs_shelf(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=5)
    second = await _second_warehouse(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 3)

    assert (await _row(db, tenant_ctx, variant, first.id))["on_hand"] == 5
    assert (await _row(db, tenant_ctx, variant, second.id))["on_hand"] == 3


async def test_a_variant_with_nothing_in_the_branch_shows_at_zero_not_missing(
    db, tenant_ctx
) -> None:
    """The branch's list is complete: "not here" is a zero row, not a silently absent product."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=5)
    second = await _second_warehouse(db, tenant_ctx)

    row = await _row(db, tenant_ctx, variant, second.id)
    assert row["on_hand"] == 0
    assert row["sellable"] == 0
    assert row["status"] == "out"


async def test_a_size_that_is_out_here_is_out_even_if_stock_sits_elsewhere(db, tenant_ctx) -> None:
    """The whole point of the filter: another branch's stock must not hide an empty shelf."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=40)
    second = await _second_warehouse(db, tenant_ctx)

    assert (await _row(db, tenant_ctx, variant, second.id))["status"] == "out"
    assert (await _row(db, tenant_ctx, variant))["status"] == "in"

    low = await StockViewService.list_stock(
        db, tenant_ctx.tenant_id, status="out", warehouse_id=second.id
    )
    assert str(variant.id) in {r["variant_id"] for r in low}


async def test_reserved_in_another_branch_is_not_held_against_this_one(db, tenant_ctx) -> None:
    """A hold belongs to the branch holding the piece, so it cannot shrink another shelf."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=5)
    second = await _second_warehouse(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 4)
    await InventoryService.reserve(db, tenant_ctx.tenant_id, variant.id, second.id, 3)

    here = await _row(db, tenant_ctx, variant, first.id)
    assert (here["on_hand"], here["reserved"], here["available"]) == (5, 0, 5)

    there = await _row(db, tenant_ctx, variant, second.id)
    assert (there["on_hand"], there["reserved"], there["available"]) == (4, 3, 1)


async def test_the_count_and_the_totals_follow_the_same_branch(db, tenant_ctx) -> None:
    """A grid narrowed to a branch, under a card describing the chain, is two different shops."""
    _p, variant, first = await _variant(db, tenant_ctx, stock=5)
    second = await _second_warehouse(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 3)

    whole = await StockViewService.summary(db, tenant_ctx.tenant_id)
    here = await StockViewService.summary(db, tenant_ctx.tenant_id, warehouse_id=first.id)
    there = await StockViewService.summary(db, tenant_ctx.tenant_id, warehouse_id=second.id)

    assert whole["pieces"] == 8
    assert (here["pieces"], there["pieces"]) == (5, 3)
    assert whole["variants"] == here["variants"] == there["variants"]
    assert here["retail_value"] == "500.00"
    assert there["retail_value"] == "300.00"
    assert whole["retail_value"] == "800.00"

    counted = await StockViewService.count_stock(db, tenant_ctx.tenant_id, warehouse_id=second.id)
    assert counted == 1
    page = await StockViewService.list_stock_page(
        db, tenant_ctx.tenant_id, warehouse_id=second.id, limit=1
    )
    assert page["total"] == 1


async def test_a_warehouse_from_another_shop_is_not_found_not_an_empty_shelf(
    db, tenant_ctx
) -> None:
    """A stale link or a foreign id must not be answered with every row at zero."""
    _p, variant, _first = await _variant(db, tenant_ctx, stock=5)

    with pytest.raises(NotFoundError):
        await StockViewService.list_stock(db, tenant_ctx.tenant_id, warehouse_id=uuid.uuid4())
    with pytest.raises(NotFoundError):
        await StockViewService.count_stock(db, tenant_ctx.tenant_id, warehouse_id=uuid.uuid4())
    with pytest.raises(NotFoundError):
        await StockViewService.summary(db, tenant_ctx.tenant_id, warehouse_id=uuid.uuid4())


async def test_an_inactive_branch_can_still_be_read(db, tenant_ctx) -> None:
    """Closing a branch does not delete its history: its shelf must stay readable."""
    _p, variant, first = await _variant(db, tenant_ctx, stock=5)
    first.is_active = False
    await db.flush()

    assert (await _row(db, tenant_ctx, variant, first.id))["on_hand"] == 5


async def test_the_routes_forward_the_warehouse(monkeypatch) -> None:
    """The filter only exists if the API keeps passing it on."""
    wanted = uuid.uuid4()
    seen: dict = {}
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4())

    async def fake_list(session, tenant_id, **kw):
        seen["list"] = kw
        return []

    async def fake_count(session, tenant_id, **kw):
        seen["count"] = kw
        return 0

    async def fake_summary(session, tenant_id, **kw):
        seen["summary"] = kw
        return {}

    monkeypatch.setattr(StockViewService, "list_stock", fake_list)
    monkeypatch.setattr(StockViewService, "count_stock", fake_count)
    monkeypatch.setattr(StockViewService, "summary", fake_summary)

    await list_stock_route(ctx=ctx, warehouse_id=wanted)
    await count_stock_route(ctx=ctx, warehouse_id=wanted)
    await stock_summary_route(ctx=ctx, warehouse_id=wanted)

    assert seen["list"]["warehouse_id"] == wanted
    assert seen["count"]["warehouse_id"] == wanted
    assert seen["summary"]["warehouse_id"] == wanted
