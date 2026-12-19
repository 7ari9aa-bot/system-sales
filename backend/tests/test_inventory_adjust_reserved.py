"""An absolute count cannot leave the shop promising more than it has.

`out` has always refused to move stock below the reserved units. `adjust` (a manual "the shelf
holds N now") skipped that check, so setting a balance under the reserved figure left
`available = on_hand - reserved` negative: the books claimed stock that was already sold and
waiting, and every later reservation was refused for a shortage that was never real.
"""

from __future__ import annotations

import pytest

from app.modules.inventory.service import InventoryService
from app.modules.inventory.services import InsufficientStockError
from tests.test_inventory_stock_view import _variant

pytestmark = pytest.mark.asyncio


async def test_an_adjust_below_the_reserved_units_is_refused(db, tenant_ctx) -> None:
    _, variant, wh = await _variant(db, tenant_ctx, stock=10)
    await InventoryService.reserve(db, tenant_ctx.tenant_id, variant.id, wh.id, 5)

    with pytest.raises(InsufficientStockError, match="reserved for orders") as caught:
        await InventoryService.move(
            db,
            tenant_ctx.tenant_id,
            variant.id,
            wh.id,
            direction="adjust",
            quantity=2,
            reason="adjustment",
        )

    assert caught.value.details["reserved"] == 5
    balance = await InventoryService.get_balance(db, tenant_ctx.tenant_id, variant.id, wh.id)
    assert balance.on_hand == 10  # nothing moved
    assert balance.reserved == 5


async def test_an_adjust_down_to_the_reserved_units_is_allowed(db, tenant_ctx) -> None:
    """Equal to the reserved figure is the floor: available 0, not negative."""
    _, variant, wh = await _variant(db, tenant_ctx, stock=10)
    await InventoryService.reserve(db, tenant_ctx.tenant_id, variant.id, wh.id, 5)

    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        wh.id,
        direction="adjust",
        quantity=5,
        reason="adjustment",
    )

    balance = await InventoryService.get_balance(db, tenant_ctx.tenant_id, variant.id, wh.id)
    assert balance.on_hand == 5
    assert balance.reserved == 5


async def test_an_adjust_up_is_unaffected(db, tenant_ctx) -> None:
    _, variant, wh = await _variant(db, tenant_ctx, stock=10)
    await InventoryService.reserve(db, tenant_ctx.tenant_id, variant.id, wh.id, 5)

    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        wh.id,
        direction="adjust",
        quantity=12,
        reason="adjustment",
    )

    balance = await InventoryService.get_balance(db, tenant_ctx.tenant_id, variant.id, wh.id)
    assert balance.on_hand == 12
