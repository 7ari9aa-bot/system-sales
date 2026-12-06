"""The owner's two screen switches: transfers between warehouses, online allocation.

They only HIDE a screen. Every shop starts with both shown, so nothing changes for a shop that
never touches them; the owner (or the apparel preset) turns one off and it can be turned back on.
Any member of the shop may read the answer, because the till needs it to draw its menu.

Transfers have a second condition that is not a switch: a transfer needs somewhere to go. A shop
with a single warehouse never sees the transfers screen, whatever the switch says (settings map
D26, phase 6 — hide transfers as not available until a second warehouse exists, instead of
building warehouse CRUD). The units-of-measure switch used to be a third row here; it was removed
with its setting (settings map D13, phase 6) — the feature behind it never existed.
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
    assert decide({k: False})["warehouse_transfers"] is False
    for stray in (True, None, 0, "", "false", "no", []):
        assert decide({k: stray})["warehouse_transfers"] is True, stray


def test_the_two_screens_decide_independently() -> None:
    off = {SCREEN_SWITCHES["channel_allocation"]: False}
    assert decide(off) == {
        "warehouse_transfers": True,
        "channel_allocation": False,
    }


def test_one_warehouse_hides_transfers_whatever_the_switch_says() -> None:
    on = {SCREEN_SWITCHES["warehouse_transfers"]: True}
    assert decide(on, warehouse_count=1)["warehouse_transfers"] is False
    assert decide(on, warehouse_count=0)["warehouse_transfers"] is False
    assert decide(on, warehouse_count=2)["warehouse_transfers"] is True


@pytest.mark.asyncio
async def test_a_shop_with_one_warehouse_shows_allocation_but_not_transfers(db, tenant_ctx) -> None:
    # A fresh tenant has no warehouse until one is bootstrapped; either way there
    # is nowhere to transfer to.
    from app.modules.inventory.service import InventoryService

    await InventoryService.get_default_warehouse(db, tenant_ctx.tenant_id)
    got = await visible_screens(db, tenant_ctx.tenant_id)
    assert set(got) == ALL
    assert got["channel_allocation"] is True
    assert got["warehouse_transfers"] is False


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
    assert got == {
        "warehouse_transfers": True,
        "channel_allocation": True,
    }


@pytest.mark.asyncio
async def test_turning_one_off_hides_only_that_one_and_back_on_restores_it(db, tenant_ctx) -> None:
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set(SCREEN_SWITCHES["channel_allocation"], False)
    got = await visible_screens(db, tenant_ctx.tenant_id)
    assert got == {
        "warehouse_transfers": False,
        "channel_allocation": False,
    }
    await svc.set(SCREEN_SWITCHES["channel_allocation"], True)
    got = await visible_screens(db, tenant_ctx.tenant_id)
    assert got["channel_allocation"] is True


@pytest.mark.asyncio
async def test_one_shop_hiding_a_screen_does_not_hide_it_for_another(db, tenant_ctx) -> None:
    other = uuid.uuid4()
    await SettingsService(db, tenant_ctx.tenant_id).set(
        SCREEN_SWITCHES["channel_allocation"], False
    )
    assert (await visible_screens(db, tenant_ctx.tenant_id))["channel_allocation"] is False
    assert (await visible_screens(db, other))["channel_allocation"] is True


def test_the_route_is_read_only_and_open_to_any_member_so_the_till_can_use_it() -> None:
    from app.modules.inventory.router import router

    route = next(r for r in router.routes if getattr(r, "path", "") == "/inventory/screens")
    assert route.methods == {"GET"}
    deps = [d.call.__name__ for d in route.dependant.dependencies]
    assert "require_permission" not in " ".join(deps)
