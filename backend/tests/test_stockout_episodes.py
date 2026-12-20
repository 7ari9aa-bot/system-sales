"""Stockout episodes: recorded once at zero, closed on return, tenant-scoped.

The per-test ``db`` fixture is one transaction, so a test that needs a
prior committed state backdates ``opened_at`` and clears the pinned
stockout baselines (``_boundary``) — exactly the state a later request
would see. Episode timestamps are ``clock_timestamp()`` at the write;
the concurrency tests use committed connections.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.modules.catalog.service import CatalogService
from app.modules.inventory.models import StockoutEpisode
from app.modules.inventory.service import InventoryService
from app.modules.inventory.services.stockouts import clear_stockout_baselines
from tests.test_purchasing_concurrency import (  # noqa: F401  (fixtures by name)
    _in_tx,
    admin_url,
    committed_tenant,
)

pytestmark = pytest.mark.asyncio


async def _shelf(db: AsyncSession, tenant_id: uuid.UUID, stock: int = 3):
    product = await CatalogService.create_product(
        db, tenant_id, title="قميص", slug=f"so-{uuid.uuid4().hex[:8]}"
    )
    variant = await CatalogService.add_variant(db, tenant_id, product.id, price="100.00")
    warehouse = await InventoryService.get_default_warehouse(db, tenant_id)
    if stock:
        await InventoryService.move(
            db,
            tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=stock,
            reason="purchase",
        )
    _boundary(db)
    return variant, warehouse


def _boundary(db: AsyncSession) -> None:
    """Simulate a commit boundary inside the fixture's one transaction."""
    clear_stockout_baselines(db)


async def _episodes(db: AsyncSession, tenant_id: uuid.UUID) -> list[StockoutEpisode]:
    return list(
        (
            await db.execute(
                sa.select(StockoutEpisode)
                .where(StockoutEpisode.tenant_id == tenant_id)
                .order_by(StockoutEpisode.opened_at, StockoutEpisode.id)
            )
        )
        .scalars()
        .all()
    )


async def _sell(db, tenant_id, variant_id, warehouse_id, quantity: int) -> None:
    await InventoryService.move(
        db,
        tenant_id,
        variant_id,
        warehouse_id,
        direction="out",
        quantity=quantity,
        reason="sale",
    )


async def test_selling_the_last_unit_opens_one_episode(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=3)
    await _sell(db, tid, variant.id, warehouse.id, 2)
    assert await _episodes(db, tid) == []
    await _sell(db, tid, variant.id, warehouse.id, 1)
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None
    assert episodes[0].cause == "sale"
    assert episodes[0].variant_id == variant.id
    assert episodes[0].warehouse_id == warehouse.id
    assert episodes[0].opening_movement_id is not None


async def test_staying_at_zero_never_duplicates(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    # Adjust-to-zero and another zero-touching write while already out:
    # the shelf was already empty, so no second episode may appear.
    await InventoryService.move(
        db,
        tid,
        variant.id,
        warehouse.id,
        direction="adjust",
        quantity=0,
        reason="adjustment",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None


async def test_never_stocked_variant_has_no_episode(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=0)
    await InventoryService.move(
        db,
        tid,
        variant.id,
        warehouse.id,
        direction="adjust",
        quantity=0,
        reason="adjustment",
    )
    assert await _episodes(db, tid) == []


async def test_restock_closes_and_next_sellout_opens_a_new_episode(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    # Simulate the committed past: the episode opened two hours ago.
    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET opened_at = opened_at - interval '2 hours' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    await InventoryService.move(
        db,
        tid,
        variant.id,
        warehouse.id,
        direction="in",
        quantity=2,
        reason="purchase",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is not None
    assert episodes[0].closed_at - episodes[0].opened_at >= timedelta(hours=2)
    # The close committed in the past; the next sellout is a new stretch,
    # not the same-transaction reopen (damaged-receipt) case.
    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET closed_at = closed_at - interval '1 hour' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    await _sell(db, tid, variant.id, warehouse.id, 2)
    episodes = await _episodes(db, tid)
    assert len(episodes) == 2
    assert episodes[1].closed_at is None


async def test_quarantine_of_last_unit_opens_and_release_closes(db, tenant_ctx) -> None:
    from app.modules.inventory.services.quality import QualityInspectionService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=2)
    inspection = await QualityInspectionService.create(
        db,
        tid,
        source_type="goods_receipt",
        source_id=None,
        warehouse_id=warehouse.id,
    )
    await QualityInspectionService.record_result(
        db,
        tid,
        inspection_id=inspection.id,
        variant_id=variant.id,
        quantity=2,
        verdict="quarantine",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].cause == "quarantine"
    assert episodes[0].closed_at is None

    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET opened_at = opened_at - interval '1 hour' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    inspection2 = await QualityInspectionService.create(
        db,
        tid,
        source_type="goods_receipt",
        source_id=None,
        warehouse_id=warehouse.id,
    )
    await QualityInspectionService.record_result(
        db,
        tid,
        inspection_id=inspection2.id,
        variant_id=variant.id,
        quantity=2,
        verdict="pass",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is not None


async def test_episodes_are_tenant_isolated(db, tenant_ctx, make_tenant) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    assert len(await _episodes(db, tid)) == 1

    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}")
    await bind_tenant(db, other.id)
    # RLS: the other tenant sees none of this tenant's episodes even
    # asking for them by tenant_id.
    assert await _episodes(db, tid) == []
    await bind_tenant(db, tid)
    assert len(await _episodes(db, tid)) == 1


async def test_stockout_metric_counts_open_and_states_demand_unavailable(db, tenant_ctx) -> None:
    from app.modules.analytics import metric_service, registry

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    now = datetime.now(UTC)
    env = await metric_service.get_metric(
        db,
        tid,
        "stockout",
        since=now - timedelta(days=30),
        until=now + timedelta(minutes=1),
    )
    assert env["value"] == 1
    assert env["open_count"] == 1
    assert env["rows"][0]["variant_id"] == str(variant.id)
    assert env["freshness"]["as_of"]
    assert env["demand_during_stockout"] is None
    assert "غير مسجلة" in env["demand_unavailable_reason_ar"]
    # Registered, defined in fusha, and classified for the assistant.
    spec = registry.get_spec("stockout")
    assert "القابلة للبيع" in spec.definition_ar
    from app.modules.analytics.metric_tools import METRIC_PERMISSIONS

    assert METRIC_PERMISSIONS["stockout"] == "inventory:read"


async def test_parallel_sales_of_last_units_open_exactly_one_episode(
    committed_tenant,  # noqa: F811
) -> None:
    factory, tenant_id = committed_tenant

    async def setup(s):
        product = await CatalogService.create_product(
            s, tenant_id, title="سباق", slug=f"r-{uuid.uuid4().hex[:8]}"
        )
        variant = await CatalogService.add_variant(s, tenant_id, product.id, price="100.00")
        warehouse = await InventoryService.get_default_warehouse(s, tenant_id)
        await InventoryService.move(
            s,
            tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=4,
            reason="purchase",
        )
        return variant.id, warehouse.id

    variant_id, warehouse_id = await _in_tx(factory, tenant_id, setup)

    async def sell_one(s):
        await InventoryService.move(
            s,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="out",
            quantity=1,
            reason="sale",
        )

    await asyncio.gather(
        *[_in_tx(factory, tenant_id, sell_one) for _ in range(4)],
    )

    async def read(s):
        rows = (
            (
                await s.execute(
                    sa.select(StockoutEpisode).where(
                        StockoutEpisode.tenant_id == tenant_id,
                        StockoutEpisode.variant_id == variant_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        return [(row.closed_at, row.cause) for row in rows]

    episodes = await _in_tx(factory, tenant_id, read)
    assert len(episodes) == 1
    assert episodes[0][0] is None
    assert episodes[0][1] == "sale"


# ------------------------------------------------- composite transactions ----
# The commit boundary is the unit of truth: intermediate sellable counts
# inside one transaction are never observable, so they must neither open
# an episode nor reset one's clock.


async def test_in_then_out_inside_one_transaction_opens_nothing(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=0)
    await InventoryService.move(
        db, tid, variant.id, warehouse.id, direction="in", quantity=2, reason="purchase"
    )
    await _sell(db, tid, variant.id, warehouse.id, 2)
    assert await _episodes(db, tid) == []


async def test_restock_and_sellout_in_one_transaction_reopens_same_row(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET opened_at = opened_at - interval '3 hours' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    opened_before = (await _episodes(db, tid))[0].opened_at
    # One transaction: restock, then sell out again. The shelf was empty
    # at both commit boundaries, so the same episode continues.
    await InventoryService.move(
        db, tid, variant.id, warehouse.id, direction="in", quantity=1, reason="purchase"
    )
    await _sell(db, tid, variant.id, warehouse.id, 1)
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None
    assert episodes[0].opened_at == opened_before


async def test_damaged_pos_return_on_zero_shelf_invents_no_episode(db, tenant_ctx) -> None:
    from app.modules.pos.service import PosService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=0)
    await PosService._restock_returned(
        db,
        tid,
        {"variant_id": variant.id, "quantity": 1, "condition": "damaged"},
        warehouse.id,
        order_id=uuid.uuid4(),
        actor_user_id=None,
    )
    assert await _episodes(db, tid) == []


async def test_damaged_pos_return_continues_existing_episode(db, tenant_ctx) -> None:
    from app.modules.pos.service import PosService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET opened_at = opened_at - interval '5 hours' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    opened_before = (await _episodes(db, tid))[0].opened_at
    await PosService._restock_returned(
        db,
        tid,
        {"variant_id": variant.id, "quantity": 1, "condition": "damaged"},
        warehouse.id,
        order_id=uuid.uuid4(),
        actor_user_id=None,
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None
    assert episodes[0].opened_at == opened_before


async def _quarantine_receipt(db, tid, variant_id, qty: int = 3) -> None:
    from app.modules.purchasing.service import (
        GoodsReceiptService,
        PurchaseService,
        SupplierService,
    )

    supplier = await SupplierService.create(db, tid, name=f"مورد {uuid.uuid4().hex[:6]}")
    po = await PurchaseService.create(
        db,
        tid,
        supplier_id=supplier.id,
        lines=[{"variant_id": str(variant_id), "quantity": qty, "unit_cost": "10.00"}],
    )
    line = (await PurchaseService._lines_in(db, tid, po.id))[0]
    gr = await GoodsReceiptService.create(
        db,
        tid,
        purchase_order_id=po.id,
        lines=[
            {
                "purchase_order_line_id": str(line.id),
                "variant_id": str(variant_id),
                "quantity": qty,
                "unit_cost": "10.00",
                "condition": "quarantine",
            }
        ],
    )
    await GoodsReceiptService.post(db, tid, gr.id)


async def test_quarantine_receipt_on_zero_shelf_invents_no_episode(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, _warehouse = await _shelf(db, tid, stock=0)
    await _quarantine_receipt(db, tid, variant.id)
    assert await _episodes(db, tid) == []


async def test_quarantine_receipt_continues_existing_episode(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    await _sell(db, tid, variant.id, warehouse.id, 1)
    await db.execute(
        sa.text(
            "UPDATE stockout_episodes SET opened_at = opened_at - interval '2 hours' "
            "WHERE tenant_id = :t"
        ),
        {"t": str(tid)},
    )
    _boundary(db)
    opened_before = (await _episodes(db, tid))[0].opened_at
    await _quarantine_receipt(db, tid, variant.id)
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None
    assert episodes[0].opened_at == opened_before


async def test_quality_reject_on_quarantined_zero_shelf_invents_no_episode(db, tenant_ctx) -> None:
    from app.modules.inventory.services.quality import QualityInspectionService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=0)
    await _quarantine_receipt(db, tid, variant.id, qty=2)
    _boundary(db)
    inspection = await QualityInspectionService.create(
        db, tid, source_type="goods_receipt", source_id=None, warehouse_id=warehouse.id
    )
    await QualityInspectionService.record_result(
        db,
        tid,
        inspection_id=inspection.id,
        variant_id=variant.id,
        quantity=2,
        verdict="reject",
    )
    assert await _episodes(db, tid) == []


async def test_reservation_convert_of_last_unit_opens_episode(db, tenant_ctx) -> None:
    from app.modules.customers.service import CustomerService
    from app.modules.inventory.services.reservations import InventoryReservationService
    from app.modules.orders.service import OrderService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    # Only an active product sells; _shelf leaves it draft.
    await CatalogService.update_product(db, tid, variant.product_id, status="active")
    customer = await CustomerService.get_or_create_by_identity(
        db, tid, "whatsapp", f"wa-{uuid.uuid4().hex[:10]}", name="مشتري"
    )
    order = await OrderService.create_order(
        db,
        tid,
        customer.id,
        [{"variant_id": variant.id, "quantity": 1}],
        warehouse_id=warehouse.id,
    )
    _boundary(db)
    assert await InventoryReservationService.convert(db, tid, order.id) == 1
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None
    assert episodes[0].cause == "sale"


async def test_movement_staying_above_zero_issues_no_episode_query(db, tenant_ctx) -> None:
    """Hot path: no possible transition, no delete+update pair per move."""
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=5)
    statements: list[str] = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        if "stockout_episodes" in statement:
            statements.append(statement)

    engine = db.bind.sync_engine
    sa.event.listen(engine, "before_cursor_execute", _count)
    try:
        await InventoryService.move_many(
            db,
            tid,
            [
                {
                    "variant_id": variant.id,
                    "warehouse_id": warehouse.id,
                    "direction": "in",
                    "quantity": 1,
                    "reason": "purchase",
                }
                for _ in range(5)
            ],
        )
        await _sell(db, tid, variant.id, warehouse.id, 2)
    finally:
        sa.event.remove(engine, "before_cursor_execute", _count)
    assert statements == []
    assert await _episodes(db, tid) == []


async def test_quality_reject_beyond_on_hand_closes_episode(db, tenant_ctx) -> None:
    """on_hand=2, quarantined=2, open episode; reject qty=5 releases the
    quarantine (sellable 0 -> 2) but on_hand < quantity, so move()
    never runs. The reject itself must close the episode — syncing
    only through move() left it open forever on a sellable shelf."""
    from app.modules.inventory.services.quality import QualityInspectionService

    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=2)
    inspection = await QualityInspectionService.create(
        db, tid, source_type="goods_receipt", source_id=None, warehouse_id=warehouse.id
    )
    await QualityInspectionService.record_result(
        db,
        tid,
        inspection_id=inspection.id,
        variant_id=variant.id,
        quantity=2,
        verdict="quarantine",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1 and episodes[0].closed_at is None
    _boundary(db)
    inspection2 = await QualityInspectionService.create(
        db, tid, source_type="goods_receipt", source_id=None, warehouse_id=warehouse.id
    )
    await QualityInspectionService.record_result(
        db,
        tid,
        inspection_id=inspection2.id,
        variant_id=variant.id,
        quantity=5,
        verdict="reject",
    )
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is not None
    assert episodes[0].closed_at >= episodes[0].opened_at


async def _committed_shelf(factory, tenant_id, stock: int):
    async def setup(s):
        product = await CatalogService.create_product(
            s, tenant_id, title="تزامن", slug=f"c-{uuid.uuid4().hex[:8]}"
        )
        variant = await CatalogService.add_variant(s, tenant_id, product.id, price="100.00")
        warehouse = await InventoryService.get_default_warehouse(s, tenant_id)
        await InventoryService.move(
            s,
            tenant_id,
            variant.id,
            warehouse.id,
            direction="in",
            quantity=stock,
            reason="purchase",
        )
        return variant.id, warehouse.id

    result = await _in_tx(factory, tenant_id, setup)
    assert not isinstance(result, Exception), result
    return result


async def _committed_episodes(factory, tenant_id, variant_id):
    async def read(s):
        rows = (
            (
                await s.execute(
                    sa.select(StockoutEpisode)
                    .where(
                        StockoutEpisode.tenant_id == tenant_id,
                        StockoutEpisode.variant_id == variant_id,
                    )
                    .order_by(StockoutEpisode.opened_at, StockoutEpisode.id)
                )
            )
            .scalars()
            .all()
        )
        return [(row.opened_at, row.closed_at) for row in rows]

    result = await _in_tx(factory, tenant_id, read)
    assert not isinstance(result, Exception), result
    return result


async def test_refill_transaction_started_before_episode_opened_closes_it(
    committed_tenant,  # noqa: F811
) -> None:
    """B1: the receiving transaction BEGINs before the sale empties
    the shelf. With now() (transaction start) its close stamped
    closed_at < opened_at and the receipt aborted on the check
    constraint; clock_timestamp() closes it cleanly."""
    factory, tenant_id = committed_tenant
    variant_id, warehouse_id = await _committed_shelf(factory, tenant_id, stock=1)

    async with factory() as receiving:
        await bind_tenant(receiving, tenant_id)
        # Start the transaction (and its now()) before the episode opens.
        await receiving.execute(sa.text("SELECT 1"))
        await asyncio.sleep(0.05)

        async def sell(s):
            await InventoryService.move(
                s,
                tenant_id,
                variant_id,
                warehouse_id,
                direction="out",
                quantity=1,
                reason="sale",
            )

        result = await _in_tx(factory, tenant_id, sell)
        assert not isinstance(result, Exception), result

        await InventoryService.move(
            receiving,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="in",
            quantity=1,
            reason="purchase",
        )
        await receiving.commit()

    episodes = await _committed_episodes(factory, tenant_id, variant_id)
    assert len(episodes) == 1
    opened_at, closed_at = episodes[0]
    assert closed_at is not None
    assert closed_at >= opened_at


async def test_long_emptying_transaction_does_not_overlap_previous_episode(
    committed_tenant,  # noqa: F811
) -> None:
    """B1, other side: a transaction that began before the previous
    episode closed, then empties the shelf, must open its episode at
    the write — not backdated to its start, overlapping the last one."""
    factory, tenant_id = committed_tenant
    variant_id, warehouse_id = await _committed_shelf(factory, tenant_id, stock=2)

    async with factory() as long_tx:
        await bind_tenant(long_tx, tenant_id)
        await long_tx.execute(sa.text("SELECT 1"))
        await asyncio.sleep(0.05)

        async def sell_all(s):
            await InventoryService.move(
                s,
                tenant_id,
                variant_id,
                warehouse_id,
                direction="out",
                quantity=2,
                reason="sale",
            )

        async def restock(s):
            await InventoryService.move(
                s,
                tenant_id,
                variant_id,
                warehouse_id,
                direction="in",
                quantity=2,
                reason="purchase",
            )

        assert not isinstance(await _in_tx(factory, tenant_id, sell_all), Exception)
        assert not isinstance(await _in_tx(factory, tenant_id, restock), Exception)

        await InventoryService.move(
            long_tx,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="out",
            quantity=2,
            reason="sale",
        )
        await long_tx.commit()

    episodes = await _committed_episodes(factory, tenant_id, variant_id)
    assert len(episodes) == 2
    assert episodes[0][1] is not None
    assert episodes[1][1] is None
    assert episodes[1][0] >= episodes[0][1]


async def test_savepoint_rollback_reconciles_episode(db, tenant_ctx) -> None:
    """A savepoint rollback undoes the episode write; the next sync in
    the same transaction must reconcile against the database, not the
    stale flags — sell out inside a savepoint, roll it back, sell out
    for real: exactly one open episode."""
    tid = tenant_ctx.tenant_id
    variant, warehouse = await _shelf(db, tid, stock=1)
    savepoint = await db.begin_nested()
    await _sell(db, tid, variant.id, warehouse.id, 1)
    assert len(await _episodes(db, tid)) == 1
    await savepoint.rollback()
    assert await _episodes(db, tid) == []
    await _sell(db, tid, variant.id, warehouse.id, 1)
    episodes = await _episodes(db, tid)
    assert len(episodes) == 1
    assert episodes[0].closed_at is None


async def test_rolled_back_sellout_leaves_no_episode_or_baseline(
    committed_tenant,  # noqa: F811
) -> None:
    """Real rollback: the episode and the pinned baseline die with the
    transaction; the next committed sellout opens exactly one."""
    factory, tenant_id = committed_tenant
    variant_id, warehouse_id = await _committed_shelf(factory, tenant_id, stock=1)

    async with factory() as s:
        await bind_tenant(s, tenant_id)
        await InventoryService.move(
            s,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="out",
            quantity=1,
            reason="sale",
        )
        await s.rollback()

    assert await _committed_episodes(factory, tenant_id, variant_id) == []

    async def sell(s):
        await InventoryService.move(
            s,
            tenant_id,
            variant_id,
            warehouse_id,
            direction="out",
            quantity=1,
            reason="sale",
        )

    assert not isinstance(await _in_tx(factory, tenant_id, sell), Exception)
    episodes = await _committed_episodes(factory, tenant_id, variant_id)
    assert len(episodes) == 1
    assert episodes[0][1] is None
