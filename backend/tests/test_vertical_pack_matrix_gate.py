"""The matrix gate at the service layer: a restaurant must not be able to create size sets.

``capability_enabled`` alone never stopped the write — the apparel services never asked it.
These tests prove the write itself refuses: size sets, colours, matrix generation, and size
charts all go through the one gate in ``catalog/apparel/gate.py``. Reads stay open (seeing
the built-in lists never creates a size set), and a vertical that may use the matrix — or an
owner who switched it on where it is allowed — still can.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import ValidationError
from app.modules.catalog.apparel.options import ShopOptionsService
from app.modules.catalog.apparel.service import ApparelMatrixService
from app.modules.catalog.apparel.size_charts import SizeChartService
from app.modules.catalog.service import CatalogService
from app.modules.settings.service import SettingsService

pytestmark = pytest.mark.asyncio


async def _set_vertical(db, tid, vertical: str) -> None:
    await SettingsService(db, tid).set("business.vertical", vertical)


async def _product(db, tid):
    product = await CatalogService.create_product(
        db, tid, title="تيشيرت", slug=f"t-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.update_product(db, tid, product.id, status="active")


@pytest.mark.parametrize("vertical", ["restaurant"])
async def test_a_restaurant_cannot_create_size_sets(db, tenant_ctx, vertical) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, vertical)
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await ShopOptionsService.save_size_sets(db, tid, {"clothing": ["S", "M", "L"]})
    assert (await ShopOptionsService.get(db, tid))["customised"] is False


@pytest.mark.parametrize("vertical", ["restaurant"])
async def test_a_restaurant_cannot_create_colours(db, tenant_ctx, vertical) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, vertical)
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await ShopOptionsService.save_colours(db, tid, [{"name": "أحمر", "hex": "#B91C1C"}])
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await ShopOptionsService.add_colour(db, tid, {"name": "أحمر", "hex": "#B91C1C"})


@pytest.mark.parametrize("vertical", ["restaurant"])
async def test_a_restaurant_cannot_generate_a_matrix(db, tenant_ctx, vertical) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, vertical)
    product = await _product(db, tid)
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await ApparelMatrixService.generate(
            db,
            tid,
            product.id,
            sizes=["S", "M"],
            colors=["أسود"],
            price="100.00",
            sku_prefix="T",
        )


@pytest.mark.parametrize("vertical", ["restaurant"])
async def test_a_restaurant_cannot_create_a_size_chart(db, tenant_ctx, vertical) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, vertical)
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await SizeChartService.create(db, tid, name="مقاسات", rows=[])


async def test_reading_the_lists_stays_open_for_every_vertical(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, "restaurant")
    options = await ShopOptionsService.get(db, tid)
    assert options["size_sets"]["clothing"] == ["S", "M", "L", "XL", "XXL"]
    assert options["customised"] is False


@pytest.mark.parametrize("vertical", ["apparel", "general"])
async def test_a_shop_that_may_use_the_matrix_still_can(db, tenant_ctx, vertical) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, vertical)
    await ShopOptionsService.save_size_sets(db, tid, {"clothing": ["S", "M", "L"]})
    assert (await ShopOptionsService.get(db, tid))["size_sets"]["clothing"] == ["S", "M", "L"]


async def test_a_general_shop_that_turns_the_matrix_on_may_use_it(db, tenant_ctx) -> None:
    """``general`` starts with no capability on (``defaults_for`` is all off — pinned by
    ``test_capabilities.py``), so the plain shop opts in through its own switch, exactly
    like the pharmacy above. What ``general`` keeps from before the gate is being
    *allowed* the matrix: unlike a restaurant, its switch is honoured."""
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, "general")
    await SettingsService(db, tid).set("capability.variant_matrix", True)
    await ShopOptionsService.save_size_sets(db, tid, {"clothing": ["S", "M", "L"]})
    assert (await ShopOptionsService.get(db, tid))["customised"] is True


async def test_a_pharmacy_that_turns_the_matrix_on_may_use_it(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, "pharmacy")
    await SettingsService(db, tid).set("capability.variant_matrix", True)
    await ShopOptionsService.save_size_sets(db, tid, {"clothing": ["S", "M", "L"]})
    assert (await ShopOptionsService.get(db, tid))["customised"] is True


async def test_a_pharmacy_that_did_not_turn_it_on_may_not(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await _set_vertical(db, tid, "pharmacy")
    with pytest.raises(ValidationError, match="cannot use the size-and-colour matrix"):
        await ShopOptionsService.save_size_sets(db, tid, {"clothing": ["S", "M", "L"]})
