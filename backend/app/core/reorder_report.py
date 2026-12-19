"""Reorder alert: sizes at or under the shop's own level, with how fast they are leaving.

The level is not invented here: it is the ONE low-stock definition the inventory screen and
the dashboard already read (``inventory.stock_view`` -- the variant's stored ``reorder_level``,
else the shop default ``inventory.low_stock_threshold``, a stored 0 meaning "stay quiet").
What this report adds is the shopkeeper's next question: how fast is it selling, and how many
days does what is left cover?

* Velocity is net units that left the shelf in the last ``WINDOW_DAYS`` days, per branch, from
  the stock ledger: sale movements out minus return movements back in. It is declared as a
  ledger figure, not re-derived from orders, so it matches the shelf it describes.
* Fewer than ``MIN_SAMPLE_UNITS`` net pieces in the window is too little to judge: the row is
  flagged ``small_sample`` and ``days_of_cover`` is null. One lucky sale must not read as
  "covers 3 days, order now", and a size that sold nothing gets no invented velocity.
* ``suggested_quantity`` only tops the shelf back up to the shop's own level (the deficit).
  How much beyond that to order is the owner's call, made with the velocity beside it; no
  lead time or cover target is made up here.

Read-only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.profit_report import MIN_SAMPLE_UNITS, ProfitCtx
from app.modules.catalog.apparel.matrix import color_column, size_column
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import (
    InventoryBalance,
    InventoryMovement,
    InventoryPolicy,
    VariantStockSetting,
    Warehouse,
)
from app.modules.inventory.stock_view import branch_level, shop_default_level, stock_status

#: The velocity window: four whole weeks, so a weekday pattern cannot skew the rate.
WINDOW_DAYS = 28
_TENTH = Decimal("0.1")
_HUNDREDTH = Decimal("0.01")


def cover_days(sellable: int, net_units: int, window_days: int = WINDOW_DAYS) -> str | None:
    """Days the shelf covers at the window's selling rate, or None when the sample is too
    small to judge (including no sales at all: no rate, no guess)."""
    if net_units < MIN_SAMPLE_UNITS:
        return None
    if sellable <= 0:
        return "0.0"
    days = Decimal(sellable) * Decimal(window_days) / Decimal(net_units)
    return str(days.quantize(_TENTH, rounding=ROUND_HALF_UP))


def velocity_per_day(net_units: int, window_days: int = WINDOW_DAYS) -> str | None:
    """Net pieces per day over the window, or None on a small sample."""
    if net_units < MIN_SAMPLE_UNITS:
        return None
    rate = Decimal(net_units) / Decimal(window_days)
    return str(rate.quantize(_HUNDREDTH, rounding=ROUND_HALF_UP))


class ReorderReportService:
    """Read-only. Writes nothing."""

    @staticmethod
    async def report(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """``now`` is for tests; the shelf and the window are always as of now."""
        now = now or datetime.now(UTC)
        window_start = now - timedelta(days=WINDOW_DAYS)
        default_level = await shop_default_level(session, tenant_id)

        # Net units that left each branch's shelf in the window: sales out, returns back in.
        moved = (
            select(
                InventoryMovement.variant_id.label("variant_id"),
                InventoryMovement.warehouse_id.label("warehouse_id"),
                func.sum(
                    case(
                        (
                            (InventoryMovement.reason == "sale")
                            & (InventoryMovement.direction == "out"),
                            InventoryMovement.quantity,
                        ),
                        (
                            (InventoryMovement.reason == "return")
                            & (InventoryMovement.direction == "in"),
                            -InventoryMovement.quantity,
                        ),
                        else_=0,
                    )
                ).label("net_units"),
            )
            .where(
                InventoryMovement.tenant_id == tenant_id,
                InventoryMovement.created_at >= window_start,
                InventoryMovement.created_at < now,
                (
                    ((InventoryMovement.reason == "sale") & (InventoryMovement.direction == "out"))
                    | (
                        (InventoryMovement.reason == "return")
                        & (InventoryMovement.direction == "in")
                    )
                ),
            )
            .group_by(InventoryMovement.variant_id, InventoryMovement.warehouse_id)
            .subquery()
        )
        stmt = (
            select(
                InventoryBalance.variant_id.label("variant_id"),
                InventoryBalance.warehouse_id.label("warehouse_id"),
                Warehouse.name.label("branch"),
                InventoryBalance.on_hand.label("on_hand"),
                InventoryBalance.quarantined.label("quarantined"),
                VariantStockSetting.reorder_level.label("stored_level"),
                InventoryPolicy.min_stock.label("policy_min"),
                Product.title.label("model"),
                Product.season.label("season"),
                Product.material.label("material"),
                size_column(ProductVariant.option_values).label("size"),
                color_column(ProductVariant.option_values).label("colour"),
                func.coalesce(moved.c.net_units, 0).label("net_units"),
            )
            .select_from(InventoryBalance)
            .join(ProductVariant, ProductVariant.id == InventoryBalance.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(Warehouse, Warehouse.id == InventoryBalance.warehouse_id)
            .outerjoin(
                VariantStockSetting,
                (VariantStockSetting.tenant_id == tenant_id)
                & (VariantStockSetting.variant_id == InventoryBalance.variant_id),
            )
            .outerjoin(
                InventoryPolicy,
                (InventoryPolicy.tenant_id == tenant_id)
                & (InventoryPolicy.variant_id == InventoryBalance.variant_id)
                & (InventoryPolicy.warehouse_id == InventoryBalance.warehouse_id),
            )
            .outerjoin(
                moved,
                (moved.c.variant_id == InventoryBalance.variant_id)
                & (moved.c.warehouse_id == InventoryBalance.warehouse_id),
            )
            .where(
                InventoryBalance.tenant_id == tenant_id,
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.is_active.is_(True),
            )
        )
        found = (await session.execute(stmt)).all()

        rows: list[dict[str, Any]] = []
        quiet = 0
        for r in found:
            stored = None if r.stored_level is None else int(r.stored_level)
            policy_min = None if r.policy_min is None else int(r.policy_min)
            level = branch_level(policy_min, stored, default_level)
            sellable = max(0, int(r.on_hand or 0) - int(r.quarantined or 0))
            status = stock_status(sellable, level)
            if level == 0 and sellable > 0:
                # Stored 0 is the owner saying "stay quiet" for this size; it is counted, so
                # the silence is visible, but it is not an alert. (Sellable 0 is "out" and
                # still alerts below: an empty shelf is a fact, not a threshold.)
                quiet += 1
                continue
            if status == "in":
                continue
            net_units = int(r.net_units or 0)
            rows.append(
                {
                    "variant_id": str(r.variant_id),
                    "warehouse_id": str(r.warehouse_id),
                    "branch": r.branch,
                    "model": r.model,
                    "season": r.season,
                    "material": r.material,
                    "size": r.size,
                    "colour": r.colour,
                    "units_on_hand": sellable,
                    "reorder_level": level,
                    "level_source": (
                        "branch_policy"
                        if policy_min is not None
                        else ("variant" if stored is not None else "shop_default")
                    ),
                    "status": status,
                    "deficit": max(0, level - sellable),
                    # Only back up to the shop's own level; ordering beyond it is the
                    # owner's call with the velocity beside it.
                    "suggested_quantity": max(0, level - sellable),
                    "net_units_sold_window": net_units,
                    "velocity_per_day": velocity_per_day(net_units),
                    "days_of_cover": cover_days(sellable, net_units),
                    "small_sample": net_units < MIN_SAMPLE_UNITS,
                }
            )
        # Out of stock first, then the fewest days of cover (unknown cover last), then the
        # biggest deficit: the order the owner should act in.
        rows.sort(
            key=lambda x: (
                x["status"] != "out",
                x["days_of_cover"] is None,
                Decimal(x["days_of_cover"]) if x["days_of_cover"] is not None else Decimal(0),
                -x["deficit"],
                x["model"] or "",
                x["colour"] or "",
                x["size"] or "",
            )
        )
        return {
            "as_of": now.isoformat(),
            "window_days": WINDOW_DAYS,
            "window_start": window_start.isoformat(),
            "min_sample_units": MIN_SAMPLE_UNITS,
            "rows": rows,
            "totals": {
                "alerts": len(rows),
                "out_of_stock": sum(1 for r in rows if r["status"] == "out"),
                "low": sum(1 for r in rows if r["status"] == "low"),
                "suggested_units": sum(r["suggested_quantity"] for r in rows),
                "small_sample": sum(1 for r in rows if r["small_sample"]),
                "quiet_variants": quiet,
            },
            "basis": (
                "alert at or under the branch's own reorder level (the branch policy's min_stock, "
                "else the variant's stored level, "
                "else the shop default; a stored 0 stays quiet while stock remains); velocity "
                "is net ledger units (sales out minus returns in) per branch over the window; "
                "days of cover is refused on a small sample; suggested quantity only tops "
                "back up to the level"
            ),
            "source": "inventory balances, variant stock settings and stock-ledger movements",
        }


router = APIRouter(prefix="/reports/reorder", tags=["reorder"])


@router.get("")
async def reorder(ctx: ProfitCtx) -> dict[str, Any]:
    """Sizes at or under the shop's reorder level, with selling rate and days of cover."""
    return await ReorderReportService.report(ctx.session, ctx.tenant_id)
