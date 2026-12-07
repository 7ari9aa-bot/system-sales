"""Round 2 (W1, D26): a second warehouse can be created through the product.

Until now the model supported many warehouses but no route created one —
only ``POST /warehouses/ensure-default`` bootstrapped a single "Main".
Transfers, per-warehouse policies and locations all assumed several
warehouses, so a shop with two stockrooms could not represent its stock.
Each test fails on the base (no POST route) and passes with the CRUD.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.service import InventoryService
from tests.test_settings_phase6 import _TestClient


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


def _client(db, tenant_ctx):
    return _TestClient(db, tenant_ctx)


@pytest.mark.asyncio
async def test_a_second_warehouse_can_be_created_listed_and_read(
    db: AsyncSession, tenant_ctx
) -> None:
    call = _client(db, tenant_ctx)
    read = {"inventory:read"}
    write = {"settings:write"}
    url = "/api/v1/inventory/warehouses"

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    assert len((await call("GET", url, perms=read)).json()) == 1

    created = await call(
        "POST", url, perms=write, body={"name": "مخزن المعادي", "address": "شارع 9"}
    )
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["name"] == "مخزن المعادي"
    assert row["code"]  # a code is derived when none is given
    assert row["address"] == "شارع 9"
    assert row["is_active"] is True

    listed = (await call("GET", url, perms=read)).json()
    assert len(listed) == 2
    assert {w["name"] for w in listed} == {"Main", "مخزن المعادي"}

    got = await call("GET", f"{url}/{row['id']}", perms=read)
    assert got.status_code == 200, got.text
    assert got.json()["name"] == "مخزن المعادي"


@pytest.mark.asyncio
async def test_warehouse_code_is_unique_and_a_reader_cannot_create(
    db: AsyncSession, tenant_ctx
) -> None:
    call = _client(db, tenant_ctx)
    write = {"settings:write"}
    url = "/api/v1/inventory/warehouses"

    first = await call("POST", url, perms=write, body={"name": "A", "code": "WH-A"})
    assert first.status_code == 201, first.text
    dup = await call("POST", url, perms=write, body={"name": "B", "code": "wh-a"})
    assert dup.status_code == 409, dup.text
    assert (
        await call("POST", url, perms={"inventory:read"}, body={"name": "C"})
    ).status_code == 403


@pytest.mark.asyncio
async def test_a_warehouse_can_be_renamed_and_deactivated(db: AsyncSession, tenant_ctx) -> None:
    call = _client(db, tenant_ctx)
    write = {"settings:write"}
    url = "/api/v1/inventory/warehouses"

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    created = await call("POST", url, perms=write, body={"name": "Second"})
    row_id = created.json()["id"]

    renamed = await call("PATCH", f"{url}/{row_id}", perms=write, body={"name": "Second 2"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Second 2"

    off = await call("PATCH", f"{url}/{row_id}", perms=write, body={"is_active": False})
    assert off.status_code == 200, off.text
    assert off.json()["is_active"] is False
    # Deactivated rows leave the list: the till only ever sells from active stock.
    assert len((await call("GET", url, perms={"inventory:read"})).json()) == 1
    # ... but the row itself is still readable, so it can be reactivated.
    back = await call("PATCH", f"{url}/{row_id}", perms=write, body={"is_active": True})
    assert back.status_code == 200, back.text
    assert back.json()["is_active"] is True


@pytest.mark.asyncio
async def test_the_last_active_warehouse_cannot_be_deactivated(
    db: AsyncSession, tenant_ctx
) -> None:
    call = _client(db, tenant_ctx)
    write = {"settings:write"}
    url = "/api/v1/inventory/warehouses"

    main = await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    refused = await call("PATCH", f"{url}/{main.id}", perms=write, body={"is_active": False})
    assert refused.status_code == 409, refused.text


@pytest.mark.asyncio
async def test_a_warehouse_holding_stock_cannot_be_deactivated(
    db: AsyncSession, tenant_ctx
) -> None:
    """Deactivating a stocked warehouse would strand its stock: the till
    sells from active warehouses only, so the units would vanish from every
    screen while still sitting in the ledger. Move the stock first."""
    from app.modules.catalog.service import CatalogService

    call = _client(db, tenant_ctx)
    write = {"settings:write"}
    url = "/api/v1/inventory/warehouses"

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    second = (await call("POST", url, perms=write, body={"name": "Second"})).json()
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="قميص", slug="shirt-wh"
    )
    variant = await CatalogService.add_variant(
        db, tenant_ctx.tenant_id, product.id, title="M", price="10.00"
    )
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        second["id"],
        direction="in",
        quantity=3,
        reason="purchase",
    )
    refused = await call("PATCH", f"{url}/{second['id']}", perms=write, body={"is_active": False})
    assert refused.status_code == 409, refused.text


async def test_the_list_hides_retired_rows_unless_settings_asks_for_them(db, tenant_ctx) -> None:
    """The settings page needs retired rows (to reactivate one); every other
    caller must never be offered a retired warehouse as a place for stock.
    """
    call = _TestClient(db, tenant_ctx)
    read = {"inventory:read"}
    write = {"inventory:read", "settings:write"}
    url = "/api/v1/inventory/warehouses"
    first = (await call("POST", url, perms=write, body={"name": "الأول"})).json()
    second = (await call("POST", url, perms=write, body={"name": "الثاني"})).json()
    assert (
        await call("PATCH", f"{url}/{second['id']}", perms=write, body={"is_active": False})
    ).status_code == 200
    assert [w["id"] for w in (await call("GET", url, perms=read)).json()] == [first["id"]]
    listed = (await call("GET", f"{url}?include_inactive=true", perms=read)).json()
    assert [w["id"] for w in listed] == [first["id"], second["id"]]
    assert listed[1]["is_active"] is False
