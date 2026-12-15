"""Stock age: how long the shelf has been holding what it holds, in money.

Dead stock answers "what has not sold for N days"; this answers the owner's other question --
"how old is the money sitting on my shelves" -- as age buckets (0-30, 31-60, 61-90, 91-180,
over 180 days) with the units and the value at cost in each, plus the oldest sizes by name.

* Age counts from the variant's FIRST stock-in movement, or from the day the variant was
  created when it has no movement: the same on-shelf-since rule the dead-stock report uses, so
  the two reports can never disagree about when a size arrived. It is the age of the SIZE on
  the shelf, not of each piece (pieces are not lot-tracked here), and the answer says so.
* Only sellable stock counts: on hand less what is held for inspection, never below zero.
* Value is ``variant_costs.avg_cost`` (the moving average the inventory screen shows). A size
  whose cost is not known is counted in ``variants_without_cost`` and kept out of the value,
  never priced at zero, and the totals say the value is incomplete.

Read-only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import column, func, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.profit_report import ProfitCtx
from app.modules.catalog.apparel.matrix import color_column, size_column
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import InventoryMovement

# Declared light, like the dead-stock report: this report reads three columns of each.
_InventoryBalance = table(
    "inventory_balances",
    column("tenant_id"),
    column("variant_id"),
    column("on_hand"),
    column("quarantined"),
)
_VariantCost = table(
    "variant_costs",
    column("tenant_id"),
    column("variant_id"),
    column("avg_cost"),
)

_CENT = Decimal("0.01")
_ZERO = Decimal("0")
#: (key, first day, last day or None for open-ended). A size exactly 30 days old is in 0-30;
#: day 31 opens the next bucket.
BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("0_30", 0, 30),
    ("31_60", 31, 60),
    ("61_90", 61, 90),
    ("91_180", 91, 180),
    ("over_180", 181, None),
)
#: The named oldest sizes. The buckets always cover everything; the list is capped and the cap
#: is declared (``rows_truncated``) instead of silently dropping the tail.
MAX_ROWS = 100


def bucket_of(days: int) -> str:
    """The age bucket a whole number of days on the shelf falls in."""
    for key, first, last in BUCKETS:
        if days >= first and (last is None or days <= last):
            return key
    return BUCKETS[0][0]  # a future-dated arrival reads as new, never as ancient


def _money(value: Decimal) -> str:
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))


class StockAgeReportService:
    """Read-only. Writes nothing."""

    @staticmethod
    async def report(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """``now`` is for tests; the shelf is always as of now, never a past period."""
        now = now or datetime.now(UTC)
        held = (
            select(
                _InventoryBalance.c.variant_id.label("variant_id"),
                func.sum(_InventoryBalance.c.on_hand - _InventoryBalance.c.quarantined).label(
                    "sellable"
                ),
            )
            .where(_InventoryBalance.c.tenant_id == tenant_id)
            .group_by(_InventoryBalance.c.variant_id)
            .subquery()
        )
        first_in = (
            select(
                InventoryMovement.variant_id.label("variant_id"),
                func.min(InventoryMovement.created_at).label("first_in_at"),
            )
            .where(
                InventoryMovement.tenant_id == tenant_id,
                InventoryMovement.direction == "in",
            )
            .group_by(InventoryMovement.variant_id)
            .subquery()
        )
        sellable = func.greatest(0, func.coalesce(held.c.sellable, 0))
        on_shelf_since = func.coalesce(first_in.c.first_in_at, ProductVariant.created_at)
        stmt = (
            select(
                ProductVariant.id.label("variant_id"),
                Product.title.label("model"),
                Product.season.label("season"),
                Product.material.label("material"),
                Product.brand_id.label("brand_id"),
                size_column(ProductVariant.option_values).label("size"),
                color_column(ProductVariant.option_values).label("colour"),
                sellable.label("on_hand"),
                on_shelf_since.label("on_shelf_since"),
                _VariantCost.c.avg_cost.label("avg_cost"),
            )
            .select_from(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .join(held, held.c.variant_id == ProductVariant.id)
            .outerjoin(first_in, first_in.c.variant_id == ProductVariant.id)
            .outerjoin(
                _VariantCost,
                (_VariantCost.c.variant_id == ProductVariant.id)
                & (_VariantCost.c.tenant_id == tenant_id),
            )
            .where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.is_active.is_(True),
                sellable > 0,
            )
        )
        found = (await session.execute(stmt)).all()

        buckets: dict[str, dict[str, Any]] = {
            key: {
                "bucket": key,
                "from_days": first,
                "to_days": last,
                "variants": 0,
                "units_on_hand": 0,
                "_value": _ZERO,
                "variants_without_cost": 0,
            }
            for key, first, last in BUCKETS
        }
        rows: list[dict[str, Any]] = []
        for r in found:
            units = int(r.on_hand)
            since = r.on_shelf_since
            days = max(0, (now - since).days) if since else 0
            cost = None if r.avg_cost is None else Decimal(r.avg_cost)
            value = None if cost is None else cost * units
            slot = buckets[bucket_of(days)]
            slot["variants"] += 1
            slot["units_on_hand"] += units
            if value is None:
                slot["variants_without_cost"] += 1
            else:
                slot["_value"] += value
            rows.append(
                {
                    "variant_id": str(r.variant_id),
                    "model": r.model,
                    "season": r.season,
                    "material": r.material,
                    "brand_id": str(r.brand_id) if r.brand_id else None,
                    "size": r.size,
                    "colour": r.colour,
                    "units_on_hand": units,
                    "on_shelf_since": since.isoformat() if since else None,
                    "days_on_shelf": days,
                    "bucket": bucket_of(days),
                    "cost_known": cost is not None,
                    "unit_cost": None if cost is None else _money(cost),
                    "stock_value_at_cost": None if value is None else _money(value),
                    "_value": value,
                }
            )
        # Oldest first; inside one age, the most money tied up first, unknown cost last.
        rows.sort(
            key=lambda x: (
                -x["days_on_shelf"],
                x["_value"] is None,
                -(x["_value"] or _ZERO),
                x["model"] or "",
                x["colour"] or "",
                x["size"] or "",
            )
        )
        truncated = max(0, len(rows) - MAX_ROWS)
        rows = rows[:MAX_ROWS]
        for x in rows:
            x.pop("_value")
        bucket_rows = []
        for key, _first, _last in BUCKETS:
            slot = buckets[key]
            bucket_rows.append(
                {
                    "bucket": key,
                    "from_days": slot["from_days"],
                    "to_days": slot["to_days"],
                    "variants": slot["variants"],
                    "units_on_hand": slot["units_on_hand"],
                    "stock_value_at_cost": _money(slot["_value"]),
                    "variants_without_cost": slot["variants_without_cost"],
                    "cost_is_complete": slot["variants_without_cost"] == 0,
                }
            )
        without_cost = sum(b["variants_without_cost"] for b in bucket_rows)
        return {
            "as_of": now.isoformat(),
            "buckets": bucket_rows,
            "rows": rows,
            "rows_truncated": truncated,
            "totals": {
                "variants": sum(b["variants"] for b in bucket_rows),
                "units_on_hand": sum(b["units_on_hand"] for b in bucket_rows),
                "stock_value_at_cost": _money(
                    sum((buckets[key]["_value"] for key, _f, _l in BUCKETS), _ZERO)
                ),
                "variants_without_cost": without_cost,
                "cost_is_complete": without_cost == 0,
            },
            "basis": (
                "age counts from the variant's first stock-in movement (or its creation when "
                "it has none): the age of the size on the shelf, not of each piece; sellable "
                "stock only (on hand less quarantined); value at the variant's moving-average "
                "cost, unknown cost counted and kept out of the value"
            ),
            "source": "inventory balances, stock-ledger in movements and variant costs",
        }


router = APIRouter(prefix="/reports/stock-age", tags=["stock-age"])


@router.get("")
async def stock_age(ctx: ProfitCtx) -> dict[str, Any]:
    """Age buckets of the shelf with their value at cost, and the oldest sizes by name."""
    return await StockAgeReportService.report(ctx.session, ctx.tenant_id)
