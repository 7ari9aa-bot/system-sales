"""Apparel resilience: the collapse points that must fail loudly, not silently.

- A typed cost of 0 (the product form's untouched default) is UNKNOWN, not a
  known zero: recording it as the average poisoned profit and blocked the
  real cost the merchant typed later.
- A named serial that is unknown / already sold must refuse the sale, not be
  swallowed by an UPDATE that matched nothing (two tills, one serial).
- Warehouse distribution is ONE atomic batch: a failure halfway must not
  leave half the opening stock distributed.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.modules.catalog.service import CatalogService
from app.modules.errors import ConflictError, ValidationError
from app.modules.inventory.service import InventoryService, TraceabilityService
from app.modules.inventory.services.warehouses import WarehouseService
from app.modules.pos.service import PosService
from app.modules.purchasing.service import CostService

D = Decimal


async def _variant(db, tenant_ctx):
    product = await CatalogService.create_product(
        db, tenant_ctx.tenant_id, title="تيشيرت", slug=f"p-{uuid.uuid4().hex[:10]}"
    )
    return await CatalogService.add_variant(db, tenant_ctx.tenant_id, product.id, price="100.00")


# ------------------------------------------------------------ zero cost ----


async def test_a_typed_zero_cost_is_unknown_not_a_known_zero(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    var = await _variant(db, tenant_ctx)
    assert await CostService.set_opening(db, t, var.id, unit_cost=D("0")) is None
    assert await CostService.get(db, t, var.id) is None  # still unknown
    # The real cost typed later must land, not bounce off the poisoned zero.
    assert await CostService.set_opening(db, t, var.id, unit_cost=D("50")) == D("50")
    assert await CostService.get(db, t, var.id) == D("50.0000")


async def test_a_legacy_poisoned_zero_average_heals_on_the_next_typed_cost(db, tenant_ctx) -> None:
    """Rows written before the fix: avg=0 born from a typed opening (no receipt)."""
    t = tenant_ctx.tenant_id
    var = await _variant(db, tenant_ctx)
    await db.execute(
        text(
            "INSERT INTO variant_costs (id, tenant_id, variant_id, avg_cost) "
            "VALUES (:id, :t, :v, 0)"
        ),
        {"id": uuid.uuid4(), "t": t, "v": var.id},
    )
    await db.execute(
        text(
            "INSERT INTO variant_cost_history "
            "(id, tenant_id, variant_id, old_avg_cost, new_avg_cost, on_hand_before, "
            "received_quantity, unit_cost, purchase_order_id) "
            "VALUES (:id, :t, :v, NULL, 0, 0, 0, 0, NULL)"
        ),
        {"id": uuid.uuid4(), "t": t, "v": var.id},
    )
    await db.flush()
    assert await CostService.set_opening(db, t, var.id, unit_cost=D("50")) == D("50")
    assert await CostService.get(db, t, var.id) == D("50.0000")


# --------------------------------------------------------------- serials ----


async def _serial_variant(db, tenant_ctx, codes):
    t = tenant_ctx.tenant_id
    var = await _variant(db, tenant_ctx)
    await TraceabilityService.set_tracking_policy(db, t, variant_id=var.id, mode="serial")
    await TraceabilityService.register_serials(db, t, variant_id=var.id, serial_codes=codes)
    return var


async def test_selling_the_same_serial_twice_is_refused_not_swallowed(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    var = await _serial_variant(db, tenant_ctx, ["SN-1"])
    line = [{"variant_id": str(var.id), "quantity": 1, "serial_codes": ["SN-1"]}]
    await PosService._mark_sold_serials(db, t, line)
    # The second till validated while the unit was still in_stock; its UPDATE
    # must now refuse instead of silently matching nothing / re-selling.
    with pytest.raises(ConflictError):
        await PosService._mark_sold_serials(db, t, line)


async def test_an_unknown_serial_code_is_refused_not_swallowed(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    var = await _serial_variant(db, tenant_ctx, ["SN-1"])
    with pytest.raises(ConflictError):
        await PosService._mark_sold_serials(
            db, t, [{"variant_id": str(var.id), "quantity": 1, "serial_codes": ["SN-404"]}]
        )


async def test_serial_codes_on_a_malformed_line_are_refused_not_dropped(db, tenant_ctx) -> None:
    with pytest.raises(ValidationError):
        await PosService._mark_sold_serials(
            db,
            tenant_ctx.tenant_id,
            [{"variant_id": "not-a-uuid", "quantity": 1, "serial_codes": ["SN-1"]}],
        )


# ------------------------------------------------- atomic distribution ----


async def test_distribution_batch_is_atomic_and_lock_ordered(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    var = await _variant(db, tenant_ctx)
    wh1 = await InventoryService.get_default_warehouse(db, t)
    wh2 = await WarehouseService.create(db, t, name="فرع تاني", code=f"W-{uuid.uuid4().hex[:6]}")

    moves = [
        {
            "variant_id": var.id,
            "warehouse_id": wh2.id,
            "direction": "in",
            "quantity": 3,
            "reason": "adjustment",
        },
        {
            "variant_id": var.id,
            "warehouse_id": wh1.id,
            "direction": "in",
            "quantity": 7,
            "reason": "adjustment",
        },
    ]
    made = await InventoryService.move_many(db, t, moves)
    assert len(made) == 2
    assert await InventoryService.total_on_hand(db, t, var.id) == 10

    # One bad leg (selling what is not there) refuses the WHOLE batch.
    bad = [
        {
            "variant_id": var.id,
            "warehouse_id": wh1.id,
            "direction": "in",
            "quantity": 5,
            "reason": "adjustment",
        },
        {
            "variant_id": var.id,
            "warehouse_id": wh2.id,
            "direction": "out",
            "quantity": 99,
            "reason": "adjustment",
        },
    ]
    with pytest.raises(Exception):  # noqa: B017 - InsufficientStockError, asserted by state below
        async with db.begin_nested():
            await InventoryService.move_many(db, t, bad)
    assert await InventoryService.total_on_hand(db, t, var.id) == 10  # the +5 never landed


def test_the_batch_movement_route_is_idempotency_guarded() -> None:
    from app.core.idempotency import IDEMPOTENT_PATHS, should_guard
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/inventory/movements/batch" in paths
    assert "/api/v1/inventory/movements" in IDEMPOTENT_PATHS
    assert should_guard("POST", "/api/v1/inventory/movements/batch")
    assert should_guard("POST", "/api/v1/inventory/movements")


async def test_opening_stock_batch_is_atomic_and_records_opening_reason(db, tenant_ctx) -> None:
    t = tenant_ctx.tenant_id
    var = await _variant(db, tenant_ctx)
    wh1 = await InventoryService.get_default_warehouse(db, t)
    wh2 = await WarehouseService.create(db, t, name="مخزن تاني", code=f"W-{uuid.uuid4().hex[:6]}")

    # The distribution legs of a new product: opening_stock reason with the
    # stated cost on each movement, all-or-nothing in one batch.
    made = await InventoryService.move_many(
        db,
        t,
        [
            {
                "variant_id": var.id,
                "warehouse_id": wh2.id,
                "direction": "in",
                "quantity": 3,
                "reason": "opening_stock",
                "cost_value": Decimal("120.00"),
            },
            {
                "variant_id": var.id,
                "warehouse_id": wh1.id,
                "direction": "in",
                "quantity": 7,
                "reason": "opening_stock",
                "cost_value": Decimal("120.00"),
            },
        ],
    )
    assert [m.reason for m in made] == ["opening_stock", "opening_stock"]
    assert all(m.cost_value == Decimal("120.00") for m in made)
    assert await InventoryService.total_on_hand(db, t, var.id) == 10


def test_the_opening_stock_batch_route_is_idempotency_guarded() -> None:
    from app.core.idempotency import should_guard
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/inventory/opening-stock/batch" in paths
    assert should_guard("POST", "/api/v1/inventory/opening-stock/batch")
