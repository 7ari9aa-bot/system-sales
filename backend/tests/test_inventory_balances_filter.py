"""`GET /inventory/balances` applies the filters it accepts, and pages in a stable order.

U-06 (measured live on fihrist.world): the route took only ``limit``, so ``?variant_id=<one item>``
answered 200 with the WHOLE balance list — the reader silently got another product's row. A shop
with thousands of items could not read one item's balance from the API at all.
"""

from __future__ import annotations

import uuid

from app.modules.inventory.service import InventoryService
from tests.test_pos_exchange import _sellable_variant, _warehouse


async def _two_stocked_variants(db, tenant_ctx):
    first = await _sellable_variant(db, tenant_ctx, stock=4)
    second = await _sellable_variant(db, tenant_ctx, stock=7)
    warehouse = await _warehouse(db, tenant_ctx)
    return first, second, warehouse


async def test_a_variant_filter_answers_that_item_only(db, tenant_ctx) -> None:
    first, second, warehouse = await _two_stocked_variants(db, tenant_ctx)

    rows = await InventoryService.list_balances(db, tenant_ctx.tenant_id, variant_id=first.id)

    assert rows, "the item that was asked for has stock"
    assert {r.variant_id for r in rows} == {first.id}
    assert second.id not in {r.variant_id for r in rows}


async def test_an_unknown_variant_answers_nothing_not_everything(db, tenant_ctx) -> None:
    await _two_stocked_variants(db, tenant_ctx)

    rows = await InventoryService.list_balances(db, tenant_ctx.tenant_id, variant_id=uuid.uuid4())

    # the defect was exactly this: an empty answer became the whole catalogue
    assert rows == []


async def test_a_warehouse_filter_answers_that_branch_only(db, tenant_ctx) -> None:
    first, _, warehouse = await _two_stocked_variants(db, tenant_ctx)

    rows = await InventoryService.list_balances(
        db, tenant_ctx.tenant_id, warehouse_id=warehouse.id
    )
    assert {r.warehouse_id for r in rows} == {warehouse.id}

    other = await InventoryService.list_balances(
        db, tenant_ctx.tenant_id, warehouse_id=uuid.uuid4()
    )
    assert other == []


async def test_paging_is_ordered_so_a_row_never_repeats_or_vanishes(db, tenant_ctx) -> None:
    await _two_stocked_variants(db, tenant_ctx)

    everything = await InventoryService.list_balances(db, tenant_ctx.tenant_id, limit=500)
    assert len(everything) >= 2

    walked = []
    for offset in range(len(everything)):
        page = await InventoryService.list_balances(
            db, tenant_ctx.tenant_id, limit=1, offset=offset
        )
        assert len(page) == 1
        walked.append((page[0].variant_id, page[0].warehouse_id))

    assert walked == [(r.variant_id, r.warehouse_id) for r in everything]
    assert len(set(walked)) == len(walked), "no row is repeated across pages"
