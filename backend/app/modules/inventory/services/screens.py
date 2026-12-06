"""Which stock screens this shop shows: the owner's two switches.

Each switch only HIDES a screen. No data, route or code is removed, so turning one back on
brings the screen back exactly as it was. Both default to shown, so a shop that never
touched them behaves as it always has; the apparel preset is what turns them off for a
one-store, walk-in-only shop.

Transfers have a second condition that is not a switch: a transfer needs somewhere to go.
A shop with one warehouse never sees the transfers screen, whatever the switch says
(settings map D26, phase 6 — the safe alternative to building warehouse CRUD: hide
transfers as not available until a second warehouse exists). The switch still matters:
with two warehouses the owner can hide transfers on purpose, and turning it back on
brings the screen back.

The reply is the resolved answer per screen, never a rule, so no client works out what to show.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import Warehouse
from app.modules.settings.service import SettingsService

#: screen name -> the owner's switch for it. One table: a third screen is a row, not a branch.
#: inventory.show_units_of_measure used to be a third row here; it was removed with its
#: setting (settings map D13, phase 6) — it hid a screen for a units-of-measure feature
#: that was never built.
SCREEN_SWITCHES: dict[str, str] = {
    "warehouse_transfers": "inventory.show_warehouse_transfers",
    "channel_allocation": "inventory.show_channel_allocation",
}


def decide(values: dict[str, object], *, warehouse_count: int | None = None) -> dict[str, bool]:
    """Shown unless the owner set a real ``False``; a stray string or number never hides one.

    ``warehouse_count`` is the number of active warehouses the shop has. When it is given
    and below two, transfers are hidden whatever the switch says — there is nowhere to
    transfer to. ``None`` keeps the pure switch answer (callers that cannot count).
    """
    shown = {name: values.get(key) is not False for name, key in SCREEN_SWITCHES.items()}
    if warehouse_count is not None and warehouse_count < 2:
        shown["warehouse_transfers"] = False
    return shown


async def visible_screens(session: AsyncSession, tenant_id: UUID) -> dict[str, bool]:
    """Whether each optional stock screen is shown for this shop."""
    keys = list(SCREEN_SWITCHES.values())
    resolved = await SettingsService(session, tenant_id).resolve_many(keys)
    warehouses = (
        await session.execute(
            select(func.count())
            .select_from(Warehouse)
            .where(Warehouse.tenant_id == tenant_id, Warehouse.is_active.is_(True))
        )
    ).scalar_one()
    return decide(
        {key: resolved[key].value for key in keys},
        warehouse_count=int(warehouses),
    )


async def get_setting_value(session: AsyncSession, tenant_id: UUID, key: str) -> object:
    """Read one setting's effective value.

    A thin wrapper so other inventory services read a setting without each
    adding its own ``from app.modules.settings.service import SettingsService``
    — that import already lives at module scope here, and the module-boundary
    ratchet counts every import statement.
    """
    return await SettingsService(session, tenant_id).value(key)
