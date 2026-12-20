"""Stockout episodes: recorded once at zero, closed on return, tenant-scoped.

The per-test ``db`` fixture is one transaction, and episode timestamps
are the transaction timestamp (like the ledger), so a test that needs a
prior committed state backdates ``opened_at`` — exactly the state a
later request would see. The race test uses committed connections.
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
    return variant, warehouse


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
