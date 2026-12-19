"""Branches, transfers and replenishment: one per-branch reorder truth.

The engines existed (warehouses, transfer lifecycle, replenishment policies)
but no screen could reach them, and the reorder level had two truths: the
variant-wide level drove the screen/alerts while the policy ``min_stock``
drove suggestions — a branch could alert low with no suggestion, or get a
suggestion with no alert. These tests pin the unified rule and the wiring:

  * per branch, the policy ``min_stock`` is the level; without a policy the
    variant level, then the shop default (one-branch shops unchanged)
  * the chain view sums branch policies
  * «وارد» (incoming) is in-transit transfers + open purchase orders, scoped
    to the branch they are travelling to, and replenishment projection
    counts it instead of double-ordering
  * a suggestion moves stock from a surplus branch before it buys, capped
    at the surplus; approving it creates the real document (draft transfer
    or draft purchase order), and generating again does not double-order
  * generating works without any policy, from the unified level
  * transfer views carry branch names, colour/size lines and in-transit
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import Warehouse
from app.modules.inventory.router import approve_reorder_suggestion
from app.modules.inventory.service import (
    InventoryReportingService,
    InventoryService,
    ReplenishmentService,
)
from app.modules.inventory.stock_view import StockLevelService, branch_level
from app.modules.pos.stock_view import StockViewService
from app.modules.purchasing.service import PurchaseService
from tests.test_inventory_stock_view import _variant

pytestmark = pytest.mark.asyncio


async def _branch(db: AsyncSession, tenant_ctx, name: str = "فرع مدينة نصر") -> Warehouse:
    warehouse = Warehouse(
        tenant_id=tenant_ctx.tenant_id,
        name=name,
        code=f"WH-{uuid.uuid4().hex[:6].upper()}",
    )
    db.add(warehouse)
    await db.flush()
    return warehouse


async def _move(db, tenant_ctx, variant_id, warehouse_id, quantity: int) -> None:
    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant_id,
        warehouse_id,
        direction="in",
        quantity=quantity,
        reason="purchase",
    )


async def _row(db, tenant_ctx, variant, warehouse_id=None) -> dict:
    rows = await StockViewService.list_stock(db, tenant_ctx.tenant_id, warehouse_id=warehouse_id)
    mine = [r for r in rows if r["variant_id"] == str(variant.id)]
    assert len(mine) == 1
    return mine[0]


def _ctx(db, tenant_ctx):
    return SimpleNamespace(
        session=db, tenant_id=tenant_ctx.tenant_id, user=SimpleNamespace(id=tenant_ctx.user.id)
    )


async def test_branch_level_precedence() -> None:
    assert branch_level(10, 2, 2) == 10  # branch policy wins
    assert branch_level(0, 2, 2) == 0  # a stored policy 0 stays quiet
    assert branch_level(None, 5, 2) == 5  # variant level next
    assert branch_level(None, None, 2) == 2  # shop default last


async def test_policy_min_is_the_branch_level_and_chain_sums_policies(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=8)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 8)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 2)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id, min_stock=10
    )
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=3
    )

    first_row = await _row(db, tenant_ctx, variant, first.id)
    assert first_row["reorder_level"] == 10
    assert first_row["status"] == "low"  # 8 <= the branch's own 10, not the variant's 2

    second_row = await _row(db, tenant_ctx, variant, second.id)
    assert second_row["reorder_level"] == 3
    assert second_row["status"] == "in"

    chain = await _row(db, tenant_ctx, variant)
    assert chain["reorder_level"] == 13  # 10 + 3: what the chain's branches need


async def test_branch_without_policy_falls_back_to_variant_level(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=8)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 8)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 2)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id, min_stock=10
    )

    assert (await _row(db, tenant_ctx, variant, second.id))["reorder_level"] == 2


async def test_incoming_counts_transfers_and_open_orders_for_the_destination(
    db, tenant_ctx
) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=20)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)

    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 6}],
    )
    await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)

    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    await SettingsService(db, tenant_ctx.tenant_id).set(
        "purchasing.approval_required", True, scope=Scope.TENANT
    )
    order = await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=None,
        warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 4, "unit_cost": "10.00"}],
        created_by=tenant_ctx.user.id,
    )
    # A draft order is not ordered yet: not incoming until approved.
    draft_row = await _row(db, tenant_ctx, variant, second.id)
    assert draft_row["incoming_transfers"] == 6
    assert draft_row["incoming_purchases"] == 0
    assert draft_row["incoming"] == 6

    await PurchaseService.approve(db, tenant_ctx.tenant_id, order.id, tenant_ctx.user.id)
    row = await _row(db, tenant_ctx, variant, second.id)
    assert row["incoming_purchases"] == 4
    assert row["incoming"] == 10
    assert row["on_hand"] == 1  # incoming never inflates the shelf

    # The source branch does not read the travelling goods as its incoming.
    assert (await _row(db, tenant_ctx, variant, first.id))["incoming"] == 0


async def test_replenishment_projection_counts_incoming(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 2)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=10
    )
    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 9}],
    )
    await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)

    # 2 on the shelf + 9 in transit covers the level of 10: no suggestion.
    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert sugg is None


async def test_surplus_branch_supplies_before_buying_and_approval_creates_transfer(
    db, tenant_ctx
) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 5)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=10
    )

    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert sugg is not None
    assert sugg.source == "transfer"
    # Surplus at the first branch: 30 - its level 5 = 25; need is 10 - 1 = 9.
    assert sugg.suggested_quantity == 9
    assert sugg.reason["from_warehouse_id"] == str(first.id)

    result = await approve_reorder_suggestion(sugg.id, _ctx(db, tenant_ctx), body=None)
    assert result["source"] == "transfer"
    assert result["transfer_status"] == "draft"

    views = await InventoryReportingService.transfer_views(
        db, tenant_ctx.tenant_id, transfer_id=uuid.UUID(result["transfer_id"])
    )
    assert views[0]["from_warehouse_id"] == str(first.id)
    assert views[0]["to_warehouse_id"] == str(second.id)
    assert views[0]["lines"][0]["quantity"] == 9
    assert views[0]["lines"][0]["color"] == "أسود"
    assert views[0]["lines"][0]["size"] == "L"

    # Generating again while the draft transfer is pending must not re-suggest.
    again = await ReplenishmentService.generate_suggestions(
        db, tenant_ctx.tenant_id, warehouse_id=second.id
    )
    assert [s for s in again if s.variant_id == variant.id] == []


async def test_generate_without_policy_and_purchase_approval_creates_draft_order(
    db, tenant_ctx
) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 6)

    suggestions = await ReplenishmentService.generate_suggestions(
        db, tenant_ctx.tenant_id, warehouse_id=first.id
    )
    mine = [s for s in suggestions if s.variant_id == variant.id]
    assert len(mine) == 1
    sugg = mine[0]
    assert sugg.source == "purchase"
    assert sugg.suggested_quantity == 5  # top back up to the level of 6
    assert sugg.reason["level_source"] == "variant"

    result = await approve_reorder_suggestion(sugg.id, _ctx(db, tenant_ctx), body=None)
    assert result["source"] == "purchase"
    assert result["purchase_order_id"]
    assert result["purchase_order_status"] in ("draft", "approved")

    again = await ReplenishmentService.generate_suggestions(
        db, tenant_ctx.tenant_id, warehouse_id=first.id
    )
    assert [s for s in again if s.variant_id == variant.id] == []


async def test_transfer_views_carry_in_transit_totals(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=20)
    second = await _branch(db, tenant_ctx)
    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 7}],
    )
    await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)
    await InventoryService.receive_transfer(
        db,
        tenant_ctx.tenant_id,
        transfer.id,
        lines=[{"variant_id": str(variant.id), "quantity": 3, "condition": "good"}],
    )

    views = await InventoryReportingService.transfer_views(
        db, tenant_ctx.tenant_id, status="partially_received"
    )
    mine = [v for v in views if v["id"] == str(transfer.id)]
    assert len(mine) == 1
    view = mine[0]
    assert view["total_quantity"] == 7
    assert view["total_shipped"] == 7
    assert view["total_received"] == 3
    assert view["total_in_transit"] == 4
    assert view["to_warehouse_name"] == "فرع مدينة نصر"


async def test_low_stock_alerts_read_the_branch_policy_level(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=8)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 2)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id, min_stock=10
    )

    alerts = await InventoryReportingService.low_stock_alerts(
        db, tenant_ctx.tenant_id, warehouse_id=first.id
    )
    mine = [a for a in alerts if a["variant_id"] == str(variant.id)]
    assert len(mine) == 1
    assert mine[0]["reorder_level"] == 10
    assert mine[0]["threshold_source"] == "branch_policy"


async def test_partially_shipped_transfer_remainder_is_not_suggested_twice(db, tenant_ctx) -> None:
    """The unshipped remainder of an open transfer is already promised.

    Counting only shipped-minus-received as spoken for suggested the
    remainder again, so the branch would receive it twice.
    """
    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=10
    )
    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 9}],
    )
    await InventoryService.ship_transfer(
        db,
        tenant_ctx.tenant_id,
        transfer.id,
        lines=[{"variant_id": str(variant.id), "quantity": 3}],
    )

    # 1 on the shelf + 3 in transit + 6 still to ship covers the level of 10.
    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert sugg is None
    incoming = await ReplenishmentService.incoming_quantity(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert incoming["transfers"] == 3
    assert incoming["pending_transfers"] == 6


async def test_draft_purchase_order_reduces_the_suggestion(db, tenant_ctx) -> None:
    """A draft order partially covering the gap shrinks, not duplicates."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 10)
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    # Without approval the order auto-approves and counts as incoming, not
    # pending; this test is about the DRAFT remainder.
    await SettingsService(db, tenant_ctx.tenant_id).set(
        "purchasing.approval_required", True, scope=Scope.TENANT
    )
    await PurchaseService.create(
        db,
        tenant_ctx.tenant_id,
        supplier_id=None,
        warehouse_id=first.id,
        lines=[{"variant_id": str(variant.id), "quantity": 6, "unit_cost": "10.00"}],
        created_by=tenant_ctx.user.id,
    )

    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id
    )
    assert sugg is not None
    assert sugg.suggested_quantity == 3  # 10 - 1 shelf - 6 draft, not 9 again
    assert sugg.reason["pending_purchases"] == 6


async def test_regeneration_closes_a_stale_open_suggestion(db, tenant_ctx) -> None:
    """After the shelf recovers, the old suggestion must not stay approvable."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 6)
    suggestions = await ReplenishmentService.generate_suggestions(
        db, tenant_ctx.tenant_id, warehouse_id=first.id
    )
    mine = [s for s in suggestions if s.variant_id == variant.id]
    assert len(mine) == 1

    await _move(db, tenant_ctx, variant.id, first.id, 20)
    again = await ReplenishmentService.generate_suggestions(
        db, tenant_ctx.tenant_id, warehouse_id=first.id
    )
    assert [s for s in again if s.variant_id == variant.id] == []
    open_views = await InventoryReportingService.suggestion_views(
        db, tenant_ctx.tenant_id, warehouse_id=first.id, status="open"
    )
    assert [v for v in open_views if v["variant_id"] == str(variant.id)] == []


async def test_generate_twice_keeps_one_open_suggestion(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 6)
    for _ in range(2):
        await ReplenishmentService.generate_suggestions(
            db, tenant_ctx.tenant_id, warehouse_id=first.id
        )
    open_views = await InventoryReportingService.suggestion_views(
        db, tenant_ctx.tenant_id, warehouse_id=first.id, status="open"
    )
    assert len([v for v in open_views if v["variant_id"] == str(variant.id)]) == 1


async def test_surplus_is_not_promised_to_two_branches(db, tenant_ctx) -> None:
    """One surplus, two needy branches: the second claim sees what is left."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=14)
    second = await _branch(db, tenant_ctx, "فرع الجيزة")
    third = await _branch(db, tenant_ctx, "فرع الإسكندرية")
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await _move(db, tenant_ctx, variant.id, third.id, 1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 5)
    for branch in (second, third):
        await ReplenishmentService.set_policy(
            db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=branch.id, min_stock=10
        )

    first_sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert first_sugg is not None
    assert first_sugg.source == "transfer"
    assert first_sugg.suggested_quantity == 9  # surplus 14 - level 5

    second_sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=third.id
    )
    assert second_sugg is not None
    # The whole surplus is claimed by the first suggestion: buy instead.
    assert second_sugg.source == "purchase"


async def test_approving_a_transfer_suggestion_rechecks_the_surplus(db, tenant_ctx) -> None:
    """A surplus that sold since generation refuses, suggestion stays open."""
    from app.modules.errors import ConflictError

    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 5)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=10
    )
    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id
    )
    assert sugg is not None and sugg.source == "transfer"

    await InventoryService.move(
        db,
        tenant_ctx.tenant_id,
        variant.id,
        first.id,
        direction="out",
        quantity=28,
        reason="sale",
    )
    with pytest.raises(ConflictError):
        await approve_reorder_suggestion(sugg.id, _ctx(db, tenant_ctx), body=None)
    still = await ReplenishmentService.get_suggestion(db, tenant_ctx.tenant_id, sugg.id)
    assert still.status == "open"


async def test_policy_refuses_a_supplier_the_tenant_does_not_own(db, tenant_ctx) -> None:
    from app.modules.errors import NotFoundError

    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    with pytest.raises(NotFoundError):
        await ReplenishmentService.set_policy(
            db,
            tenant_ctx.tenant_id,
            variant_id=variant.id,
            warehouse_id=first.id,
            min_stock=5,
            preferred_supplier_id=uuid.uuid4(),
        )


async def test_chain_level_counts_a_stocked_branch_without_a_policy(db, tenant_ctx) -> None:
    """Chain need = sum of branch levels, not sum of policies alone."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=8)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 8)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 4)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id, min_stock=10
    )

    chain = await _row(db, tenant_ctx, variant)
    assert chain["reorder_level"] == 14  # policy 10 + variant level 4 at the other branch


async def test_empty_ship_or_receive_lines_never_mean_everything(db, tenant_ctx) -> None:
    from app.modules.errors import ValidationError

    _product, variant, first = await _variant(db, tenant_ctx, stock=20)
    second = await _branch(db, tenant_ctx)
    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 7}],
    )
    with pytest.raises(ValidationError):
        await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id, lines=[])
    await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)
    with pytest.raises(ValidationError):
        await InventoryService.receive_transfer(db, tenant_ctx.tenant_id, transfer.id, lines=[])


async def test_rebalance_reads_each_branch_level(db, tenant_ctx) -> None:
    """Apparel insights: a branch policy of 10 is short at 1, variant level 2 aside."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 2)
    await ReplenishmentService.set_policy(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=second.id, min_stock=10
    )

    insights = await InventoryReportingService.apparel_insights(db, tenant_ctx.tenant_id)
    mine = [
        op
        for op in insights["branch_rebalance_opportunities"]
        if op["variant_id"] == str(variant.id)
    ]
    assert len(mine) == 1
    assert mine[0]["reorder_level"] == 10
    assert mine[0]["suggested_transfer_quantity"] == 9


async def test_concurrent_approval_cannot_create_a_second_document(db, tenant_ctx) -> None:
    """A copy read before the lock must not outvote the fresh row.

    The router preloads the suggestion, then approval locks it. Without
    populate_existing the identity map hands back the stale 'open' copy
    after a concurrent approval committed, and a second document is born.
    Simulated here by flipping the row under the preloaded object.
    """
    from sqlalchemy import text

    from app.modules.errors import ConflictError

    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 20)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 6)
    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id
    )
    assert sugg is not None and sugg.source == "transfer"
    # Preload exactly as the router does, then the "concurrent" approval lands.
    preloaded = await ReplenishmentService.get_suggestion(db, tenant_ctx.tenant_id, sugg.id)
    assert preloaded.status == "open"
    await db.execute(
        text("UPDATE reorder_suggestions SET status = 'accepted' WHERE id = :id"),
        {"id": sugg.id},
    )
    with pytest.raises(ConflictError):
        await ReplenishmentService.approve_transfer_suggestion(db, tenant_ctx.tenant_id, sugg.id)


async def test_one_open_suggestion_per_variant_and_branch_in_the_database(db, tenant_ctx) -> None:
    """The partial unique index refuses a second open row even bypassing the service."""
    from sqlalchemy.exc import IntegrityError

    from app.modules.inventory.models import ReorderSuggestion

    _product, variant, first = await _variant(db, tenant_ctx, stock=1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 6)
    sugg = await ReplenishmentService.evaluate_variant(
        db, tenant_ctx.tenant_id, variant_id=variant.id, warehouse_id=first.id
    )
    assert sugg is not None
    db.add(
        ReorderSuggestion(
            tenant_id=tenant_ctx.tenant_id,
            variant_id=variant.id,
            warehouse_id=first.id,
            suggested_quantity=1,
            source="purchase",
            reason={},
            status="open",
        )
    )
    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.flush()


async def test_transfer_list_paginates_without_losing_rows(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=30)
    second = await _branch(db, tenant_ctx)
    made = []
    for _ in range(3):
        transfer = await InventoryService.create_transfer(
            db,
            tenant_ctx.tenant_id,
            from_warehouse_id=first.id,
            to_warehouse_id=second.id,
            lines=[{"variant_id": str(variant.id), "quantity": 1}],
        )
        made.append(str(transfer.id))
    page_one = await InventoryReportingService.transfer_views(
        db, tenant_ctx.tenant_id, limit=2, offset=0
    )
    page_two = await InventoryReportingService.transfer_views(
        db, tenant_ctx.tenant_id, limit=2, offset=2
    )
    seen = [row["id"] for row in page_one + page_two]
    assert sorted(seen) == sorted(made)


async def test_branch_summaries_match_the_per_branch_summary(db, tenant_ctx) -> None:
    """One aggregate for every branch, same numbers as summary(warehouse)."""
    _product, variant, first = await _variant(db, tenant_ctx, stock=3)
    second = await _branch(db, tenant_ctx)
    await _move(db, tenant_ctx, variant.id, second.id, 1)
    await StockLevelService.set_reorder_level(db, tenant_ctx.tenant_id, variant.id, 5)

    summaries = await StockViewService.summaries_by_warehouse(db, tenant_ctx.tenant_id)
    by_id = {row["warehouse_id"]: row for row in summaries}
    for warehouse in (first, second):
        single = await StockViewService.summary(db, tenant_ctx.tenant_id, warehouse_id=warehouse.id)
        grouped = by_id[str(warehouse.id)]
        for key in ("variants", "pieces", "out", "low", "alerts", "incoming"):
            assert grouped[key] == single[key], (warehouse.id, key)


async def test_damaged_receipt_exception_names_the_size_in_arabic(db, tenant_ctx) -> None:
    _product, variant, first = await _variant(db, tenant_ctx, stock=10)
    second = await _branch(db, tenant_ctx)
    transfer = await InventoryService.create_transfer(
        db,
        tenant_ctx.tenant_id,
        from_warehouse_id=first.id,
        to_warehouse_id=second.id,
        lines=[{"variant_id": str(variant.id), "quantity": 4}],
    )
    await InventoryService.ship_transfer(db, tenant_ctx.tenant_id, transfer.id)
    await InventoryService.receive_transfer(
        db,
        tenant_ctx.tenant_id,
        transfer.id,
        lines=[
            {"variant_id": str(variant.id), "quantity": 3, "condition": "good"},
            {"variant_id": str(variant.id), "quantity": 1, "condition": "damaged"},
        ],
    )
    views = await InventoryReportingService.transfer_views(
        db, tenant_ctx.tenant_id, transfer_id=transfer.id
    )
    reason = views[0]["exception_reason"]
    assert reason is not None
    assert "تالف 1" in reason
    assert str(variant.id) not in reason
    assert "damaged" not in reason


async def test_generation_racing_approval_never_resuggests_the_ordered_goods(db_url: str) -> None:
    """Generation x approval, truly concurrent on separate connections.

    Approval used to lock only the suggestion row while generation took
    the per-variant advisory lock: generation computed its projection
    before the approval's document existed, then inserted a fresh open
    suggestion for goods already ordered. Both now take the advisory
    lock first, so whichever runs second sees the other's truth: one
    transfer, and no open suggestion left behind.
    """
    import asyncio

    import sqlalchemy as sa
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.db import bind_tenant
    from app.modules.catalog.service import CatalogService
    from app.modules.inventory.models import InventoryTransfer, ReorderSuggestion

    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id = uuid.uuid4()
    async with engine.connect() as boot:
        async with boot.begin():
            await boot.execute(
                sa.text(
                    "WITH ws AS (INSERT INTO workspaces (id, tenant_id, name, slug, "
                    "is_active, created_at, updated_at) VALUES (CAST(md5(:slug || '::ws') AS "
                    "UUID), NULL, 'WS', :slug || '-ws', true, now(), now())) INSERT INTO "
                    "tenants (id, slug, name, workspace_id) VALUES (:id, :slug, :name, "
                    "CAST(md5(:slug || '::ws') AS UUID))"
                ),
                {"id": tenant_id, "slug": f"race-{uuid.uuid4().hex[:10]}", "name": "Race Tenant"},
            )
    try:
        async with sessions() as seed:
            await bind_tenant(seed, tenant_id)
            dest = Warehouse(
                tenant_id=tenant_id, name="Dest", code=f"RW-{uuid.uuid4().hex[:6].upper()}"
            )
            source = Warehouse(
                tenant_id=tenant_id, name="Source", code=f"RW-{uuid.uuid4().hex[:6].upper()}"
            )
            seed.add_all([dest, source])
            await seed.flush()
            product = await CatalogService.create_product(
                seed, tenant_id, title="Race Product", slug=f"race-{uuid.uuid4().hex[:10]}"
            )
            await CatalogService.update_product(seed, tenant_id, product.id, status="active")
            variant = await CatalogService.add_variant(seed, tenant_id, product.id, price="10.00")
            for warehouse, qty in ((dest, 1), (source, 20)):
                await InventoryService.move(
                    seed,
                    tenant_id,
                    variant.id,
                    warehouse.id,
                    direction="in",
                    quantity=qty,
                    reason="purchase",
                )
            await StockLevelService.set_reorder_level(seed, tenant_id, variant.id, 6)
            sugg = await ReplenishmentService.evaluate_variant(
                seed, tenant_id, variant_id=variant.id, warehouse_id=dest.id
            )
            assert sugg is not None and sugg.source == "transfer"
            await seed.commit()
            sugg_id, variant_id, dest_id = sugg.id, variant.id, dest.id

        async def approve() -> None:
            async with sessions() as session:
                await bind_tenant(session, tenant_id)
                await ReplenishmentService.approve_transfer_suggestion(session, tenant_id, sugg_id)
                await session.commit()

        async def regenerate() -> None:
            async with sessions() as session:
                await bind_tenant(session, tenant_id)
                await ReplenishmentService.evaluate_variant(
                    session, tenant_id, variant_id=variant_id, warehouse_id=dest_id
                )
                await session.commit()

        await asyncio.gather(approve(), regenerate())

        async with sessions() as check:
            await bind_tenant(check, tenant_id)
            transfers = (
                (
                    await check.execute(
                        select(InventoryTransfer).where(InventoryTransfer.tenant_id == tenant_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(transfers) == 1
            open_suggestions = (
                (
                    await check.execute(
                        select(ReorderSuggestion).where(
                            ReorderSuggestion.tenant_id == tenant_id,
                            ReorderSuggestion.status == "open",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert open_suggestions == []
    finally:
        async with sessions() as cleanup:
            await bind_tenant(cleanup, tenant_id)
            await cleanup.execute(sa.text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})
            await cleanup.commit()
        await engine.dispose()


async def test_branch_summary_row_survives_a_shop_with_no_variants(db, tenant_ctx) -> None:
    """Zero variants: the branch still appears, with zeros.

    tenant_ctx seeds no warehouse, so the branch is created here — the
    summary must contain exactly its row, not vanish with the catalogue.
    """
    branch = await _branch(db, tenant_ctx)
    summaries = await StockViewService.summaries_by_warehouse(db, tenant_ctx.tenant_id)
    assert [row["warehouse_id"] for row in summaries] == [str(branch.id)]
    row = summaries[0]
    assert row["variants"] == 0
    assert row["pieces"] == 0
    assert row["out"] == 0
    assert row["low"] == 0
    assert row["alerts"] == 0
    assert row["incoming"] == 0
