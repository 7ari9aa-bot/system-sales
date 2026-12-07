"""G13 (round 2): size charts are managed rows, not a spreadsheet on the side.

A chart names the size system its sizes are numbered in (EU/US/UK), links
to one of the shop's size sets, and carries one measurement row per size.
Each test fails on the base (no such routes) and passes with them.
"""

from __future__ import annotations

import pytest

from app.modules.catalog.apparel.size_charts import SizeChartService
from tests.test_settings_phase6 import _TestClient

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def test_a_chart_is_created_listed_and_read(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    read = {"products:read"}
    write = {"products:read", "products:write"}
    url = "/api/v1/apparel/size-charts"

    assert (await call("GET", url, perms=read)).json() == []
    created = await call(
        "POST",
        url,
        perms=write,
        body={
            "name": "قمصان رجالي",
            "size_system": "EU",
            "rows": [
                {"size": "M", "measures": {"chest_cm": 104, "length_cm": 70}},
                {"size": "L", "measures": {"chest_cm": 108}},
            ],
        },
    )
    assert created.status_code == 201, created.text
    chart = created.json()
    assert chart["size_system"] == "EU"
    assert chart["rows"][0] == {"size": "M", "measures": {"chest_cm": 104, "length_cm": 70}}
    assert chart["size_set_id"] is None

    got = await call("GET", f"{url}/{chart['id']}", perms=read)
    assert got.status_code == 200 and got.json()["name"] == "قمصان رجالي"
    assert len((await call("GET", url, perms=read)).json()) == 1


async def test_chart_names_are_unique_case_insensitively(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    write = {"products:read", "products:write"}
    url = "/api/v1/apparel/size-charts"
    assert (await call("POST", url, perms=write, body={"name": "قمصان"})).status_code == 201
    dup = await call("POST", url, perms=write, body={"name": "قمصان"})
    assert dup.status_code == 409, dup.text


async def test_only_eu_us_uk_are_size_systems(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    write = {"products:read", "products:write"}
    bad = await call(
        "POST", "/api/v1/apparel/size-charts", perms=write, body={"name": "x", "size_system": "JP"}
    )
    assert bad.status_code == 422, bad.text


async def test_chart_rows_are_validated(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    write = {"products:read", "products:write"}
    url = "/api/v1/apparel/size-charts"
    # The same size twice is a typo, not two rows.
    dup = await call(
        "POST",
        url,
        perms=write,
        body={"name": "x", "rows": [{"size": "M"}, {"size": "m"}]},
    )
    assert dup.status_code == 422, dup.text
    # A measure is a number or short text, never a nested object.
    nested = await call(
        "POST",
        url,
        perms=write,
        body={"name": "x", "rows": [{"size": "M", "measures": {"chest": {"cm": 104}}}]},
    )
    assert nested.status_code == 422, nested.text


async def test_a_chart_links_to_a_size_set_and_unlinks_when_it_is_deleted(db, tenant_ctx) -> None:
    from sqlalchemy import delete, select

    from app.modules.catalog.apparel.options import ShopOptionsService
    from app.modules.catalog.models import ShopSizeSet

    await ShopOptionsService.save_size_sets(db, tenant_ctx.tenant_id, {"رجالي": ["S", "M", "L"]})
    size_set_id = (
        await db.execute(
            select(ShopSizeSet.id).where(
                ShopSizeSet.tenant_id == tenant_ctx.tenant_id,
                ShopSizeSet.name == "رجالي",
            )
        )
    ).scalar_one()
    chart = await SizeChartService.create(
        db,
        tenant_ctx.tenant_id,
        name="قمصان",
        size_system="EU",
        size_set_id=size_set_id,
        rows=[{"size": "M", "measures": {"chest_cm": 104}}],
    )
    assert chart["size_set_id"] == str(size_set_id)
    # Deleting the set unlinks the chart instead of deleting it.
    await db.execute(delete(ShopSizeSet).where(ShopSizeSet.id == size_set_id))
    await db.flush()
    got = await SizeChartService.get(db, tenant_ctx.tenant_id, chart["id"])
    assert got["size_set_id"] is None
    assert got["rows"] == [{"size": "M", "measures": {"chest_cm": 104}}]


async def test_a_chart_can_be_renamed_remeasured_and_retired(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    write = {"products:read", "products:write"}
    url = "/api/v1/apparel/size-charts"
    created = await call("POST", url, perms=write, body={"name": "قديم", "size_system": "EU"})
    chart_id = created.json()["id"]
    renamed = await call(
        "PATCH", f"{url}/{chart_id}", perms=write, body={"name": "جديد", "is_active": False}
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "جديد"
    assert renamed.json()["is_active"] is False
    remeasured = await call(
        "PATCH",
        f"{url}/{chart_id}",
        perms=write,
        body={"rows": [{"size": "M", "measures": {"chest_cm": 106}}]},
    )
    assert remeasured.status_code == 200, remeasured.text
    assert remeasured.json()["rows"] == [{"size": "M", "measures": {"chest_cm": 106}}]
    assert (await call("DELETE", f"{url}/{chart_id}", perms=write)).status_code == 204
    assert (await call("GET", f"{url}/{chart_id}", perms=write)).status_code == 404


async def test_a_reader_cannot_create_a_chart(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    assert (
        await call(
            "POST",
            "/api/v1/apparel/size-charts",
            perms={"products:read"},
            body={"name": "x"},
        )
    ).status_code == 403
