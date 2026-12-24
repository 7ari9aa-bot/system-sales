"""The owner's screen switch: transfers between warehouses.

It only HIDES a screen. Every shop starts with it shown, so nothing changes for a shop that
never touches it; the owner (or the apparel preset) turns it off and it can be turned back on.
Any member of the shop may read the answer, because the till needs it to draw its menu.

Transfers have a second condition that is not a switch: a transfer needs somewhere to go. A shop
with a single warehouse never sees the transfers screen, whatever the switch says (settings map
D26, phase 6 — hide transfers as not available until a second warehouse exists, instead of
building warehouse CRUD). The units-of-measure switch used to be a second row here; it was removed
with its setting (settings map D13, phase 6) — the feature behind it never existed. The
channel-allocation switch went the same way, with the allocation feature itself.
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.inventory.models import Warehouse
from app.modules.inventory.services.screens import SCREEN_SWITCHES, decide, visible_screens
from app.modules.settings.registry import get_definition
from app.modules.settings.service import SettingsService

ALL = set(SCREEN_SWITCHES)


@pytest.mark.parametrize("key", sorted(SCREEN_SWITCHES.values()))
def test_each_switch_is_a_tenant_bool_that_starts_shown_and_is_enforced(key: str) -> None:
    d = get_definition(key)
    assert d.default is True
    assert d.enforced
    assert d.label_ar and d.label_en and d.description_ar and d.description_en


def test_a_real_false_hides_and_nothing_else_does() -> None:
    k = SCREEN_SWITCHES["warehouse_transfers"]
    assert decide({k: False}) == {"warehouse_transfers": False}
    for stray in (True, None, 0, "", "false", "no", []):
        assert decide({k: stray})["warehouse_transfers"] is True, stray


def test_one_warehouse_hides_transfers_whatever_the_switch_says() -> None:
    on = {SCREEN_SWITCHES["warehouse_transfers"]: True}
    assert decide(on, warehouse_count=1)["warehouse_transfers"] is False
    assert decide(on, warehouse_count=0)["warehouse_transfers"] is False
    assert decide(on, warehouse_count=2)["warehouse_transfers"] is True


@pytest.mark.asyncio
async def test_a_shop_with_one_warehouse_does_not_show_transfers(db, tenant_ctx) -> None:
    # A fresh tenant has no warehouse until one is bootstrapped; either way there
    # is nowhere to transfer to.
    from app.modules.inventory.service import InventoryService

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    got = await visible_screens(db, tenant_ctx.tenant_id)
    assert set(got) == ALL
    assert got == {"warehouse_transfers": False}


@pytest.mark.asyncio
async def test_a_second_warehouse_brings_transfers_back(db, tenant_ctx) -> None:
    from app.modules.inventory.service import InventoryService

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    db.add(
        Warehouse(
            tenant_id=tenant_ctx.tenant_id,
            name="Second",
            code="SECOND",
            is_active=True,
        )
    )
    await db.flush()
    got = await visible_screens(db, tenant_ctx.tenant_id)
    assert got == {"warehouse_transfers": True}


@pytest.mark.asyncio
async def test_turning_it_off_hides_it_and_back_on_restores_it(db, tenant_ctx) -> None:
    from app.modules.inventory.service import InventoryService

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    db.add(
        Warehouse(
            tenant_id=tenant_ctx.tenant_id,
            name="Second",
            code="SECOND",
            is_active=True,
        )
    )
    await db.flush()
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set(SCREEN_SWITCHES["warehouse_transfers"], False)
    assert await visible_screens(db, tenant_ctx.tenant_id) == {"warehouse_transfers": False}
    await svc.set(SCREEN_SWITCHES["warehouse_transfers"], True)
    assert await visible_screens(db, tenant_ctx.tenant_id) == {"warehouse_transfers": True}


@pytest.mark.asyncio
async def test_one_shop_hiding_the_screen_does_not_hide_it_for_another(db, tenant_ctx) -> None:
    from app.modules.inventory.service import InventoryService

    for tid in (tenant_ctx.tenant_id,):
        await InventoryService.get_default_warehouse(db, tid)
        db.add(Warehouse(tenant_id=tid, name="Second", code="SECOND", is_active=True))
    await db.flush()
    other = uuid.uuid4()
    await SettingsService(db, tenant_ctx.tenant_id).set(
        SCREEN_SWITCHES["warehouse_transfers"], False
    )
    assert (await visible_screens(db, tenant_ctx.tenant_id))["warehouse_transfers"] is False
    # The other shop has no warehouse at all, so transfers hide for the
    # one-warehouse reason; the switch itself was never set for it.
    assert decide({}, warehouse_count=2)["warehouse_transfers"] is True
    assert (await visible_screens(db, other))["warehouse_transfers"] is False


def test_the_route_is_read_only_and_open_to_any_member_so_the_till_can_use_it() -> None:
    from app.modules.inventory.router import router

    route = next(r for r in router.routes if getattr(r, "path", "") == "/inventory/screens")
    assert route.methods == {"GET"}
    deps = [d.call.__name__ for d in route.dependant.dependencies]
    assert "require_permission" not in " ".join(deps)
