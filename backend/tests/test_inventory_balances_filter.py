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

    rows = await InventoryService.list_balances(db, tenant_ctx.tenant_id, warehouse_id=warehouse.id)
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


# ---------------------------------------------------------------------------
# The route: the query string a shop sends must reach the filter. The defect was
# a filter the route accepted and then dropped, so a service-only test would pass
# while the API kept answering with the whole catalogue.
# ---------------------------------------------------------------------------

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.idempotency import IdempotencyMiddleware  # noqa: E402
from app.core.middleware import RateLimitMiddleware  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.identity.deps import TenantContext, get_db, get_tenant_ctx  # noqa: E402
from tests._pos_helpers import entitle_retail_core  # noqa: E402

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    """The balances route is gated on the subscription, so the caller must own it."""
    await entitle_retail_core(db, tenant_ctx.tenant_id)


def _ctx(db, tenant_ctx) -> TenantContext:
    """A caller holding the owner role's real rights, as the auth dependency would build it."""
    return TenantContext(
        session=db,
        user=tenant_ctx.user,
        tenant_id=tenant_ctx.tenant_id,
        role_code="owner",
        permission_codes={"inventory:read", "inventory:write"},
    )


async def _get(db, tenant_ctx, path):
    ctx = _ctx(db, tenant_ctx)
    app = create_app()
    app.user_middleware = [
        m for m in app.user_middleware if m.cls not in {IdempotencyMiddleware, RateLimitMiddleware}
    ]
    app.middleware_stack = None

    async def _session():
        yield db

    app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    app.dependency_overrides[get_db] = _session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path)


async def test_the_query_string_reaches_the_filter_over_http(db, tenant_ctx) -> None:
    first, second, warehouse = await _two_stocked_variants(db, tenant_ctx)

    asked = await _get(db, tenant_ctx, f"/api/v1/inventory/balances?variant_id={first.id}")
    assert asked.status_code == 200, asked.text
    rows = asked.json()
    assert rows, "the item asked for has stock"
    assert {r["variant_id"] for r in rows} == {str(first.id)}

    by_branch = await _get(
        db, tenant_ctx, f"/api/v1/inventory/balances?warehouse_id={warehouse.id}"
    )
    assert by_branch.status_code == 200, by_branch.text
    assert {r["warehouse_id"] for r in by_branch.json()} == {str(warehouse.id)}


async def test_paging_over_http_returns_a_different_row_not_the_same_one(db, tenant_ctx) -> None:
    first, second, _ = await _two_stocked_variants(db, tenant_ctx)

    page_one = (await _get(db, tenant_ctx, "/api/v1/inventory/balances?limit=1")).json()
    page_two = (await _get(db, tenant_ctx, "/api/v1/inventory/balances?limit=1&offset=1")).json()

    assert len(page_one) == 1 and len(page_two) == 1
    assert page_one[0]["variant_id"] != page_two[0]["variant_id"], (
        "offset was ignored, so page two was page one again"
    )
