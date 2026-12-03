"""The stock view applies `size` and `color`, under either axis spelling, and never drops them.

I-01 (measured live on fihrist.world): `GET /pos/stock?size=M` answered 200 with the SAME five
rows as the unfiltered call, because the builder took term/category/brand/season/material/status/
warehouse and FastAPI ignores an unknown query parameter. In a clothing shop the size is the filter
that matters most, and a filter that is accepted but not applied is worse than a missing one: the
screen looks narrowed while showing every size.
"""

from __future__ import annotations

import uuid

from app.modules.catalog.service import CatalogService
from app.modules.inventory.service import InventoryService
from app.modules.pos.stock_view import StockViewService
from tests.test_pos_exchange import _warehouse


async def _variant(db, tenant_ctx, *, options: dict, price="25.00", stock=3):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="صنف", slug=f"sz-{uuid.uuid4().hex[:10]}"
    )
    product = await CatalogService.update_product(
        db, tenant_ctx.tenant_id, product.id, status="active"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, title="وحدة", price=price, option_values=options
    )
    warehouse = await _warehouse(db, tenant_ctx)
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


async def _three_sizes(db, tenant_ctx):
    medium = await _variant(db, tenant_ctx, options={"size": "M", "color": "أحمر"})
    large = await _variant(db, tenant_ctx, options={"size": "L", "color": "أزرق"})
    # an Arabic-typed axis: the shop typed «مقاس» and «لون», not `size`/`color`
    xl = await _variant(db, tenant_ctx, options={"مقاس": "XL", "لون": "أخضر"})
    return medium, large, xl


async def test_a_size_filter_answers_that_size_only(db, tenant_ctx) -> None:
    medium, large, _ = await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="M", limit=100)
    picked = {r["variant_id"] for r in rows}

    assert str(medium.id) in picked
    assert str(large.id) not in picked


async def test_the_size_filter_is_trimmed_and_caseless(db, tenant_ctx) -> None:
    medium, _, _ = await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="  m ", limit=100)
    assert {r["variant_id"] for r in rows} == {str(medium.id)}


async def test_a_size_typed_on_the_arabic_axis_is_found(db, tenant_ctx) -> None:
    _, _, xl = await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="XL", limit=100)
    assert {r["variant_id"] for r in rows} == {str(xl.id)}


async def test_a_color_filter_answers_that_color_only(db, tenant_ctx) -> None:
    medium, large, _ = await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, color="أزرق", limit=100)
    picked = {r["variant_id"] for r in rows}
    assert str(large.id) in picked
    assert str(medium.id) not in picked


async def test_a_size_that_does_not_exist_answers_nothing_not_everything(db, tenant_ctx) -> None:
    await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="ZZZ", limit=100)
    # the defect was exactly this: an empty answer became the whole catalogue
    assert rows == []


async def test_the_count_uses_the_same_filters_as_the_page(db, tenant_ctx) -> None:
    medium, _, _ = await _three_sizes(db, tenant_ctx)

    total = await StockViewService.count_stock(db, tenant_ctx.tenant_id, size="M")
    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, size="M", limit=100)
    assert total == len(rows) == 1
    assert str(medium.id) == rows[0]["variant_id"]


async def test_a_variant_filter_answers_that_variant_only(db, tenant_ctx) -> None:
    """The row link's filter used to be ignored: one variant answered the whole catalogue.

    Measured live on fihrist.world: `/pos/stock?variant_id=<one>` returned 104 rows. A filter
    the caller asked for and did not get reads exactly like "the stock changed".
    """
    medium, large, _ = await _three_sizes(db, tenant_ctx)

    rows = await StockViewService.list_stock(
        db, tenant_ctx.tenant_id, variant_id=medium.id, limit=100
    )

    assert {r["variant_id"] for r in rows} == {str(medium.id)}
    assert str(large.id) not in {r["variant_id"] for r in rows}
    # The count reads the same builder, so a filtered export cannot disagree with its grid.
    counted = await StockViewService.count_stock(db, tenant_ctx.tenant_id, variant_id=medium.id)
    assert counted == 1
