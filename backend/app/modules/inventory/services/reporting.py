"""Inventory Reporting Centre and Deterministic Analytics (D9, §4 Phase 6, 6.3).

Provides deterministic calculations for:
- Stock summary across conditions (on_hand, available, reserved, quarantined, in_transit)
- Valuation totals
- Dead stock detection (stock with no outward movement for N days)
- Stock turnover and days of supply
- Low stock and stockout risk alerts
- Apparel-specific cuts (size/color distribution and velocity)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryPolicy,
    InventoryTransfer,
    InventoryTransferLine,
    VariantStockSetting,
    Warehouse,
)
from app.modules.inventory.services.valuation import ValuationService


class InventoryReportingService:
    """Deterministic reporting and analytics computations."""

    @staticmethod
    async def stock_summary(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Aggregate stock summary across all operational positions."""
        q_bal = select(
            func.coalesce(func.sum(InventoryBalance.on_hand), 0).label("total_on_hand"),
            func.coalesce(func.sum(InventoryBalance.reserved), 0).label("total_reserved"),
            func.coalesce(func.sum(InventoryBalance.quarantined), 0).label("total_quarantined"),
        ).where(InventoryBalance.tenant_id == tenant_id)

        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

        bal_row = (await session.execute(q_bal)).one()
        on_hand = int(bal_row.total_on_hand)
        reserved = int(bal_row.total_reserved)
        quarantined = int(bal_row.total_quarantined)
        available = max(0, on_hand - quarantined - reserved)

        # In-transit stock from active transfers
        q_trans = (
            select(
                func.coalesce(
                    func.sum(
                        InventoryTransferLine.quantity_shipped
                        - InventoryTransferLine.quantity_received
                    ),
                    0,
                )
            )
            .join(
                InventoryTransfer,
                InventoryTransfer.id == InventoryTransferLine.transfer_id,
            )
            .where(
                InventoryTransferLine.tenant_id == tenant_id,
                InventoryTransfer.status == "in_transit",
            )
        )
        if warehouse_id:
            q_trans = q_trans.where(InventoryTransfer.to_warehouse_id == warehouse_id)

        in_transit = int((await session.execute(q_trans)).scalar() or 0)

        # Valuation on the SAME basis as /inventory/valuation and the inventory screen:
        # each variant at its moving average, with its FIFO layers only as a fallback.
        # Summing the layers here reported 10,026.00 on 622 pieces while the valuation
        # route and the screen both said 228,485.67 for the same stock (measured live on
        # fihrist.world) — two answers to one question on two screens of one shop.
        valuation = (
            await ValuationService.calculate_valuation(
                session, tenant_id, warehouse_id=warehouse_id
            )
        )["total_valuation"]
        valuation = Decimal(valuation).quantize(Decimal("0.0001"))

        return {
            "on_hand": on_hand,
            "sellable": max(0, on_hand - quarantined),
            "available": available,
            "reserved": reserved,
            "quarantined": quarantined,
            "in_transit": in_transit,
            "total_valuation": valuation,
        }

    @staticmethod
    async def dead_stock(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        days_inactive: int = 90,
        warehouse_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Identify variants with stock on hand but no sales in the last `days_inactive` days."""
        cutoff = datetime.now(UTC) - timedelta(days=days_inactive)

        # Active stock variants
        q_bal = select(
            InventoryBalance.variant_id,
            InventoryBalance.warehouse_id,
            InventoryBalance.on_hand,
        ).where(
            InventoryBalance.tenant_id == tenant_id,
            InventoryBalance.on_hand > 0,
        )
        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

        candidates = (await session.execute(q_bal)).all()

        dead = []
        for var_id, wh_id, on_hand_qty in candidates:
            # Check for sales since cutoff
            recent_moves = (
                await session.execute(
                    select(func.count(InventoryMovement.id)).where(
                        InventoryMovement.tenant_id == tenant_id,
                        InventoryMovement.variant_id == var_id,
                        InventoryMovement.warehouse_id == wh_id,
                        InventoryMovement.direction == "out",
                        InventoryMovement.reason == "sale",
                        InventoryMovement.created_at >= cutoff,
                    )
                )
            ).scalar() or 0

            if recent_moves == 0:
                dead.append(
                    {
                        "variant_id": str(var_id),
                        "warehouse_id": str(wh_id),
                        "on_hand": on_hand_qty,
                        "days_inactive": days_inactive,
                    }
                )

        return dead

    @staticmethod
    async def low_stock_alerts(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        """Find variants at or below their reorder level — the ONE low-stock definition.

        The level is the variant's stored ``reorder_level`` when the owner set one, else the
        shop-wide ``inventory.low_stock_threshold`` setting (settings map D22, phase 6); a
        stored 0 stays quiet. Sellable is on-hand minus quarantined, exactly as the inventory
        screen and the analytics card count it, so the three can no longer disagree. The
        replenishment policy's ``min_stock`` no longer drives the alert: it only plans how
        much a replenishment run suggests ordering (its ``max_stock`` still sizes the
        ``reorder_quantity`` below when a policy exists).
        """
        from app.modules.inventory.stock_view import (
            effective_level,
            shop_default_level,
            stock_status,
        )

        default_level = await shop_default_level(session, tenant_id)
        q_bal = select(InventoryBalance).where(InventoryBalance.tenant_id == tenant_id)
        if warehouse_id:
            q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)
        balances = list((await session.execute(q_bal)).scalars())

        settings = {
            row.variant_id: row.reorder_level
            for row in (
                await session.execute(
                    select(VariantStockSetting).where(VariantStockSetting.tenant_id == tenant_id)
                )
            ).scalars()
        }
        q_pol = select(InventoryPolicy).where(InventoryPolicy.tenant_id == tenant_id)
        if warehouse_id:
            q_pol = q_pol.where(InventoryPolicy.warehouse_id == warehouse_id)
        policies = {
            (pol.variant_id, pol.warehouse_id): pol
            for pol in (await session.execute(q_pol)).scalars()
        }

        alerts = []
        for bal in balances:
            stored = settings.get(bal.variant_id)
            level = effective_level(stored, default_level)
            sellable = max(0, bal.on_hand - bal.quarantined)
            if stock_status(sellable, level) == "in":
                continue
            pol = policies.get((bal.variant_id, bal.warehouse_id))
            # The alert is read by people, in a notification and on the
            # low-stock screen — it carries the names, not just the ids.
            # A notification that says "Variant <uuid> in warehouse
            # <uuid>" is noise nobody can act on.
            variant = (
                await session.execute(
                    select(ProductVariant).where(
                        ProductVariant.tenant_id == tenant_id,
                        ProductVariant.id == bal.variant_id,
                    )
                )
            ).scalar_one_or_none()
            product = None
            if variant is not None:
                product = (
                    await session.execute(
                        select(Product).where(
                            Product.tenant_id == tenant_id,
                            Product.id == variant.product_id,
                        )
                    )
                ).scalar_one_or_none()
            warehouse = (
                await session.execute(
                    select(Warehouse).where(
                        Warehouse.tenant_id == tenant_id,
                        Warehouse.id == bal.warehouse_id,
                    )
                )
            ).scalar_one_or_none()
            if product is not None:
                detail = variant.title
                if not detail and variant.option_values:
                    detail = ", ".join(f"{k} {v}" for k, v in sorted(variant.option_values.items()))
                variant_label = f"{product.title} — {detail}" if detail else product.title
            elif variant is not None:
                variant_label = variant.title or variant.sku or "صنف غير معروف"
            else:
                variant_label = "صنف غير معروف"
            alerts.append(
                {
                    "variant_id": str(bal.variant_id),
                    "warehouse_id": str(bal.warehouse_id),
                    "variant_label": variant_label,
                    "warehouse_name": (
                        warehouse.name if warehouse is not None else "مخزن غير معروف"
                    ),
                    "available": sellable,
                    "min_stock": level,
                    "reorder_level": level,
                    "threshold_source": ("variant" if stored is not None else "shop_default"),
                    "deficit": level - sellable,
                    "reorder_quantity": (
                        max(0, pol.max_stock - sellable)
                        if pol is not None and pol.max_stock
                        else max(0, level - sellable)
                    ),
                }
            )

        return alerts

    @staticmethod
    async def apparel_insights(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        warehouse_id: UUID | None = None,
        days: int = 30,
    ) -> dict[str, Any]:
        """Apparel-specific velocity, stockout risks, and branch rebalancing (§4 Phase 6, 6.3)."""
        cutoff = datetime.now(UTC) - timedelta(days=days)

        # 1. Top-selling variants by sales velocity
        q_sales = select(
            InventoryMovement.variant_id,
            func.sum(InventoryMovement.quantity).label("units_sold"),
        ).where(
            InventoryMovement.tenant_id == tenant_id,
            InventoryMovement.direction == "out",
            InventoryMovement.reason == "sale",
            InventoryMovement.created_at >= cutoff,
        )
        if warehouse_id:
            q_sales = q_sales.where(InventoryMovement.warehouse_id == warehouse_id)

        q_sales = (
            q_sales.group_by(InventoryMovement.variant_id)
            .order_by(func.sum(InventoryMovement.quantity).desc())
            .limit(10)
        )
        sales_rows = (await session.execute(q_sales)).all()
        top_selling = [
            {"variant_id": str(r.variant_id), "units_sold": int(r.units_sold)} for r in sales_rows
        ]

        # The shop's OWN definition of "running low". A hardcoded 5 meant a shop that sells eight
        # sizes of one dress was told nothing until the shelf was nearly empty, and a shop whose
        # level is 20 was told nothing until it was already too late. Level 0 means "no alert
        # configured" (the same rule as the stock grid), and such a piece is never reported as low:
        # the response says how many of the top sellers nobody has set a level for, so the screen
        # can ask for one instead of inventing a shortage.
        levels = await _reorder_levels(session, tenant_id, [r.variant_id for r in sales_rows])

        # 2. High-demand / low-stock variants (stockout risk)
        top_var_ids = [r.variant_id for r in sales_rows]
        stockout_risks = []
        unconfigured = 0
        if top_var_ids:
            q_bal = select(
                InventoryBalance.variant_id,
                InventoryBalance.warehouse_id,
                InventoryBalance.on_hand,
                InventoryBalance.quarantined,
                InventoryBalance.reserved,
            ).where(
                InventoryBalance.tenant_id == tenant_id,
                InventoryBalance.variant_id.in_(top_var_ids),
            )
            if warehouse_id:
                q_bal = q_bal.where(InventoryBalance.warehouse_id == warehouse_id)

            for b in (await session.execute(q_bal)).all():
                avail = max(0, b.on_hand - b.quarantined - b.reserved)
                level = levels.get(b.variant_id, 0)
                if level <= 0:
                    unconfigured += 1
                    continue
                if avail <= level:
                    stockout_risks.append(
                        {
                            "variant_id": str(b.variant_id),
                            "warehouse_id": str(b.warehouse_id),
                            "available": avail,
                            "on_hand": b.on_hand,
                            "reorder_level": level,
                            "shortfall": level - avail,
                        }
                    )

        # 3. Multi-branch rebalancing opportunities
        q_all_bals = select(
            InventoryBalance.variant_id,
            InventoryBalance.warehouse_id,
            InventoryBalance.on_hand,
            InventoryBalance.quarantined,
            InventoryBalance.reserved,
        ).where(InventoryBalance.tenant_id == tenant_id)

        all_bals = (await session.execute(q_all_bals)).all()
        bals_by_var: dict[UUID, list[Any]] = {}
        for b in all_bals:
            bals_by_var.setdefault(b.variant_id, []).append(b)

        # The same stored level decides who is short and who can spare: a branch is short when it
        # is at or below ITS level, and a branch can give only what it holds ABOVE its own level -
        # so a transfer never empties the branch it came from. The quantity tops the short branch
        # up to its level, capped by what the source can spare.
        rebalance_levels = await _reorder_levels(session, tenant_id, list(bals_by_var))
        rebalance_ops = []
        for var_id, var_bals in bals_by_var.items():
            if len(var_bals) < 2:
                continue
            level = rebalance_levels.get(var_id, 0)
            if level <= 0:
                continue  # nobody said what "low" is for this piece
            short = [b for b in var_bals if (b.on_hand - b.quarantined - b.reserved) <= level]
            spare = [b for b in var_bals if (b.on_hand - b.quarantined - b.reserved) > level]
            for s_wh in short:
                for src_wh in spare:
                    avail_src = src_wh.on_hand - src_wh.quarantined - src_wh.reserved
                    avail_tgt = s_wh.on_hand - s_wh.quarantined - s_wh.reserved
                    sugg_qty = min(level - avail_tgt, avail_src - level)
                    if sugg_qty <= 0:
                        continue
                    rebalance_ops.append(
                        {
                            "variant_id": str(var_id),
                            "from_warehouse_id": str(src_wh.warehouse_id),
                            "to_warehouse_id": str(s_wh.warehouse_id),
                            "source_available": avail_src,
                            "target_available": avail_tgt,
                            "reorder_level": level,
                            "suggested_transfer_quantity": sugg_qty,
                        }
                    )

        return {
            "top_selling_variants": top_selling,
            "stockout_risk_variants": stockout_risks,
            # How many of the top sellers have no level configured: the panel asks for one instead
            # of inventing a shortage threshold.
            "stockout_risk_unconfigured": unconfigured,
            "branch_rebalance_opportunities": rebalance_ops,
        }


async def _reorder_levels(
    session: AsyncSession, tenant_id: UUID, variant_ids: list[UUID]
) -> dict[UUID, int]:
    """The stored reorder level per variant (absent = 0 = "no alert configured")."""
    if not variant_ids:
        return {}
    rows = (
        await session.execute(
            select(VariantStockSetting.variant_id, VariantStockSetting.reorder_level).where(
                VariantStockSetting.tenant_id == tenant_id,
                VariantStockSetting.variant_id.in_(variant_ids),
            )
        )
    ).all()
    return {row.variant_id: int(row.reorder_level) for row in rows}
