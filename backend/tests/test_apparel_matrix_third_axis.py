"""G12 (round 2): the variant matrix grows a third axis (length, fit, pack).

Shopify allows three product options; the matrix was size x colour only.
A merchant who sells trousers in two lengths, or a shirt in two fits,
can now generate the full cube — and the grid, the label and the receipt
still read every axis. Each test fails on the base (no third_axis param)
and passes with it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.modules.catalog.apparel.service import ApparelMatrixService as M
from app.modules.catalog.models import ProductVariant, ProductVariantOptionValue
from app.modules.catalog.service import CatalogService
from tests.test_settings_phase6 import _TestClient

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def _garment(db, tenant_ctx):
    import uuid

    return await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="بنطلون", slug=f"p-{uuid.uuid4().hex[:10]}"
    )


async def test_generate_writes_the_cube_and_the_option_graph(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    product = await _garment(db, tenant_ctx)
    result = await M.generate(
        db,
        t,
        product.id,
        sizes=["M"],
        colors=["أسود"],
        price="300.00",
        sku_prefix="PN",
        third_axis="الطول",
        third_values=["30", "32"],
    )
    assert len(result.created) == 2 and result.skipped == []
    assert {v.sku for v in result.created} == {"PN-أسو-M-30", "PN-أسو-M-32"}
    # The relational graph carries the third axis too: one link per axis
    # per variant, through the same sync the first two axes use.
    links = (
        await db.execute(
            select(func.count())
            .select_from(ProductVariantOptionValue)
            .where(ProductVariantOptionValue.tenant_id == t)
        )
    ).scalar_one()
    assert links == 2 * 3
    # Generating again skips the combinations that already exist.
    again = await M.generate(
        db,
        t,
        product.id,
        sizes=["M"],
        colors=["أسود"],
        price="300.00",
        sku_prefix="PN",
        third_axis="الطول",
        third_values=["30", "32"],
    )
    assert again.created == [] and len(again.skipped) == 2


async def test_the_grid_keeps_length_rows_apart(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    product = await _garment(db, tenant_ctx)
    await M.generate(
        db,
        t,
        product.id,
        sizes=["M", "L"],
        colors=["أسود"],
        price="300.00",
        sku_prefix="PN",
        third_axis="الطول",
        third_values=["30", "32"],
    )
    view = await M.view(db, t, product.id)
    assert view["third_axis"] == "الطول"
    assert view["third_values"] == ["30", "32"]
    # Rows are colour, or colour with length: the two lengths never
    # collapse into one cell.
    assert set(view["cells"]) == {"أسود / 30", "أسود / 32"}
    assert set(view["cells"]["أسود / 30"]) == {"M", "L"}
    assert view["total_available"] == 0


async def test_a_two_axis_garment_reads_exactly_as_before(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    product = await _garment(db, tenant_ctx)
    await M.generate(
        db, t, product.id, sizes=["M"], colors=["أسود"], price="300.00", sku_prefix="PN"
    )
    view = await M.view(db, t, product.id)
    assert view["third_axis"] is None
    assert view["third_values"] == []
    assert set(view["cells"]) == {"أسود"}


async def test_the_matrix_route_accepts_a_third_axis(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    product = await _garment(db, tenant_ctx)
    write = {"products:read", "products:write"}
    created = await call(
        "POST",
        f"/api/v1/products/{product.id}/matrix",
        perms=write,
        body={
            "sizes": ["M"],
            "colors": ["أسود"],
            "price": "300.00",
            "sku_prefix": "PN",
            "third_axis": "الطول",
            "third_values": ["30", "32"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["created"] == 2
    got = await call("GET", f"/api/v1/products/{product.id}/matrix", perms={"products:read"})
    assert got.status_code == 200, got.text
    assert got.json()["third_axis"] == "الطول"
    count = (
        await db.execute(
            select(func.count())
            .select_from(ProductVariant)
            .where(ProductVariant.product_id == product.id)
        )
    ).scalar_one()
    assert count == 2
