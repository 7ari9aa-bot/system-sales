"""Profit by model, colour and size, from the books the shop already keeps.

Nothing is priced again here. Revenue is the order's own net line (less its share of any
invoice-level discount), cost is the ``cost_value`` the stock ledger booked on the sale movement,
and a return gives back its refund. Three things the books cannot say are said out loud instead of
being folded into a flattering number:

* a sale whose cost the layers could not cover carries no cost, so it is counted in
  ``units_without_cost`` and the totals say the cost is not complete;
* the cost a return gives back is an ESTIMATE (the sale's average cost per unit times the units
  that went back on the shelf), because the ledger books no cost on a return;
* a return that did not go back on the shelf gives back no cost: the piece is gone.

Each source table is summed on its own, by (order, variant), before anything is joined, so a line
that appears twice in an order, or a return of part of it, can never multiply another figure.
It lives in ``app/core`` because it reads orders, stock, returns, expenses and the catalog, and
placing it in any one of those modules would add an edge to each of the others.

The same figures roll up by product, size, colour and branch (``rollups``): the first three are
exact sums of the variant rows, and a branch is the warehouse the sale movement left, with an
order's money shared across branches by the units each branch actually shipped. A sale with no
stock movement lands in a named "unknown branch" row instead of being dropped or guessed. A row
built on fewer than ``MIN_SAMPLE_UNITS`` costed pieces is flagged ``small_sample``: its margin is
real arithmetic on too little evidence to steer by, and the screen says so.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDeniedError
from app.modules.catalog.apparel.matrix import color_column, size_column
from app.modules.catalog.models import Product, ProductVariant
from app.modules.errors import ValidationError
from app.modules.expenses.models import Expense
from app.modules.identity.deps import TenantContext, require_permission
from app.modules.inventory.models import InventoryMovement, Warehouse
from app.modules.orders.models import Order, OrderItem
from app.modules.pos.models import PosReturnLine
from app.modules.purchasing.models import VariantCost

_CENT = Decimal("0.01")
_ZERO = Decimal("0")
#: An order in one of these states is not a sale.
_NOT_A_SALE = ("cancelled", "draft")
#: Fewer costed pieces than this and a margin is arithmetic on too little evidence: the row is
#: flagged ``small_sample`` instead of reading like a settled rate. One number, shared by the
#: sell-through and reorder reports so "too little to judge" means the same thing everywhere.
MIN_SAMPLE_UNITS = 5
#: The cost basis, declared in every answer so no reader has to guess what "cost" means here.
COST_BASIS = (
    "COGS is the cost_value the stock ledger booked on each sale movement (the moving-average "
    "purchase cost at the time of sale); a movement booked with no cost is priced from the "
    "variant's current average cost and counted in units_cost_estimated; a unit with no cost "
    "anywhere is counted in units_without_cost and its revenue is kept out of the margin"
)


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _s(value: Decimal) -> str:
    return str(_q(value))


def _bounds(start: date | datetime, end: date | datetime) -> tuple[datetime, datetime]:
    """[start, end) as instants. A plain date means that day's midnight UTC."""

    def _at(value: date | datetime) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=UTC)
        return datetime.combine(value, time.min, tzinfo=UTC)

    lo, hi = _at(start), _at(end)
    if hi <= lo:
        raise ValidationError("the period must end after it starts")
    return lo, hi


def _sale_parts(tenant_id: UUID, lo: datetime, hi: datetime, channel: str | None) -> dict[str, Any]:
    """The summed sources every profit cut reads, built once so the variant rows and the branch
    rows can never be two different answers to "what did this order earn"."""
    order_ok = [
        Order.tenant_id == tenant_id,
        Order.status.not_in(_NOT_A_SALE),
        Order.placed_at >= lo,
        Order.placed_at < hi,
    ]
    if channel is not None:
        order_ok.append(Order.channel == channel)

    # 1. Net line revenue and units, per (order, variant).
    lines = (
        select(
            OrderItem.order_id.label("order_id"),
            OrderItem.variant_id.label("variant_id"),
            func.sum(OrderItem.quantity).label("units"),
            func.sum(OrderItem.total).label("net"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(OrderItem.tenant_id == tenant_id, *order_ok)
        .group_by(OrderItem.order_id, OrderItem.variant_id)
        .subquery()
    )
    # 2. The order's net lines and its invoice-level discount, to share the discount out.
    order_net = (
        select(
            lines.c.order_id.label("order_id"),
            func.sum(lines.c.net).label("net_all"),
        )
        .group_by(lines.c.order_id)
        .subquery()
    )
    # 3. Cost booked on the sale movements, per (order, variant). A movement booked before
    # the variant had a cost carries no cost of its own; the cost the shop knows for that
    # variant today is the best evidence there is, so it is used and COUNTED AS AN ESTIMATE.
    # Only a variant with no cost at all leaves its units uncosted, and those are named.
    # A group whose movements all booked no cost sums to NULL, so the booked part is
    # coalesced on its own: otherwise NULL + the estimate would wipe the estimate out.
    booked = func.coalesce(func.sum(InventoryMovement.cost_value), 0)
    estimated = func.sum(
        case(
            (
                and_(
                    InventoryMovement.cost_value.is_(None),
                    VariantCost.avg_cost.is_not(None),
                ),
                VariantCost.avg_cost * InventoryMovement.quantity,
            ),
            else_=0,
        )
    )
    costs = (
        select(
            InventoryMovement.reference_id.label("order_id"),
            InventoryMovement.variant_id.label("variant_id"),
            (booked + estimated).label("cost"),
            func.sum(
                case(
                    (
                        and_(
                            InventoryMovement.cost_value.is_(None),
                            VariantCost.avg_cost.is_(None),
                        ),
                        InventoryMovement.quantity,
                    ),
                    else_=0,
                )
            ).label("units_without_cost"),
            func.sum(
                case(
                    (
                        and_(
                            InventoryMovement.cost_value.is_(None),
                            VariantCost.avg_cost.is_not(None),
                        ),
                        InventoryMovement.quantity,
                    ),
                    else_=0,
                )
            ).label("units_cost_estimated"),
        )
        .select_from(InventoryMovement)
        .outerjoin(
            VariantCost,
            and_(
                VariantCost.tenant_id == InventoryMovement.tenant_id,
                VariantCost.variant_id == InventoryMovement.variant_id,
            ),
        )
        .where(
            InventoryMovement.tenant_id == tenant_id,
            InventoryMovement.reason == "sale",
            InventoryMovement.direction == "out",
            InventoryMovement.reference_type == "order",
        )
        .group_by(InventoryMovement.reference_id, InventoryMovement.variant_id)
        .subquery()
    )
    # 4. What came back: refund and units from the return lines...
    returns = (
        select(
            PosReturnLine.order_id.label("order_id"),
            PosReturnLine.variant_id.label("variant_id"),
            func.sum(PosReturnLine.quantity).label("units_returned"),
            func.sum(PosReturnLine.refund_total).label("refund"),
        )
        .where(PosReturnLine.tenant_id == tenant_id)
        .group_by(PosReturnLine.order_id, PosReturnLine.variant_id)
        .subquery()
    )
    # ...and how many of those units went back on the shelf (a return movement in).
    shelved = (
        select(
            InventoryMovement.reference_id.label("order_id"),
            InventoryMovement.variant_id.label("variant_id"),
            func.sum(InventoryMovement.quantity).label("units_shelved"),
        )
        .where(
            InventoryMovement.tenant_id == tenant_id,
            InventoryMovement.reason == "return",
            InventoryMovement.direction == "in",
            InventoryMovement.reference_type == "order",
        )
        .group_by(InventoryMovement.reference_id, InventoryMovement.variant_id)
        .subquery()
    )

    share = case(
        (
            order_net.c.net_all > 0,
            lines.c.net
            * func.least(Order.discount_total, order_net.c.net_all)
            / order_net.c.net_all,
        ),
        else_=0,
    )
    return {
        "order_ok": order_ok,
        "lines": lines,
        "order_net": order_net,
        "costs": costs,
        "returns": returns,
        "shelved": shelved,
        "share": share,
    }


def _product_ok(season: str | None, material: str | None, brand_id: UUID | None) -> list[Any]:
    """The season / fabric / brand narrowing, one rule for every profit cut."""
    product_ok: list[Any] = []
    if season is not None:
        # Same rule as the product list: SS26, ss26 and ' SS26' are one season.
        product_ok.append(func.lower(Product.season) == season.strip().lower())
    wanted_material = (material or "").strip()
    if wanted_material:
        # Same rule again: قطن,  قطن and ' COTTON ' are one fabric. A box left empty is no
        # filter at all, not a filter for products with an empty fabric.
        product_ok.append(func.lower(Product.material) == wanted_material.lower())
    if brand_id is not None:
        product_ok.append(Product.brand_id == brand_id)
    return product_ok


def _units_out(value: Decimal) -> int | str:
    """Whole pieces as an int; a branch-shared fraction keeps its decimals instead of rounding
    a returned piece into a whole one nobody returned."""
    if value == value.to_integral_value():
        return int(value)
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _finish_rollup(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rollup slots (Decimal internals) as answer rows, most profitable first."""
    rows: list[dict[str, Any]] = []
    for slot in slots:
        revenue, cost = slot["_revenue"], slot["_cost"]
        revenue_costed = slot["_revenue_costed"]
        profit = revenue - cost
        costed_units = slot["_units"] - slot["_without_cost"]
        rows.append(
            {
                "key": slot["key"],
                "label": slot["label"],
                "units_sold": _units_out(slot["_units"]),
                "units_returned": _units_out(slot["_returned"]),
                "revenue": _s(revenue),
                "cost": _s(cost),
                "gross_profit": _s(profit),
                "margin_pct": (
                    _s((revenue_costed - cost) / revenue_costed * 100)
                    if revenue_costed > 0
                    else None
                ),
                "margin_pct_basis": "known_cost_revenue",
                "small_sample": costed_units < MIN_SAMPLE_UNITS,
                "units_without_cost": _units_out(slot["_without_cost"]),
                "units_cost_estimated": _units_out(slot["_estimated"]),
                "revenue_with_known_cost": _s(revenue_costed),
                "revenue_without_cost": _s(revenue - revenue_costed),
                "_profit": profit,
            }
        )
    rows.sort(key=lambda r: (-r["_profit"], r["label"] or ""))
    for r in rows:
        r.pop("_profit")
    return rows


def _rollup(rows: list[dict[str, Any]], key_of: Any) -> list[dict[str, Any]]:
    """Exact sums of the variant rows under one cut (product / size / colour). A missing size or
    colour is its own named-by-emptiness row (label ""), never folded into another size."""
    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        key, label = key_of(r)
        slot = buckets.setdefault(
            key,
            {
                "key": key or None,
                "label": label,
                "_units": _ZERO,
                "_returned": _ZERO,
                "_revenue": _ZERO,
                "_cost": _ZERO,
                "_revenue_costed": _ZERO,
                "_without_cost": _ZERO,
                "_estimated": _ZERO,
            },
        )
        slot["_units"] += Decimal(r["units_sold"])
        slot["_returned"] += Decimal(r["units_returned"])
        slot["_revenue"] += r["_revenue"]
        slot["_cost"] += r["_cost"]
        slot["_revenue_costed"] += r["_revenue_costed"]
        slot["_without_cost"] += Decimal(r["units_without_cost"])
        slot["_estimated"] += Decimal(r["units_cost_estimated"])
    return _finish_rollup(list(buckets.values()))


class ProfitReportService:
    """Read-only profit figures. Writes nothing."""

    @staticmethod
    async def _by_variant(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        start: date | datetime,
        end: date | datetime,
        channel: str | None = None,
        season: str | None = None,
        material: str | None = None,
        brand_id: UUID | None = None,
    ) -> dict[str, Any]:
        """One row per model, colour and size. ``season``, ``material`` and ``brand_id`` narrow it
        to one season, one fabric or one brand. A season and a material are the owner's own
        labels: case and outer spaces do not matter. Left out, every sale is in, exactly as
        before."""
        lo, hi = _bounds(start, end)
        parts = _sale_parts(tenant_id, lo, hi, channel)
        order_ok = parts["order_ok"]
        lines, order_net, costs = parts["lines"], parts["order_net"], parts["costs"]
        returns, shelved, share = parts["returns"], parts["shelved"], parts["share"]

        product_ok = _product_ok(season, material, brand_id)
        # Discount already inside the line nets (a per-line percentage) is not taken off twice:
        # only the invoice-level part, the discount beyond what the line nets already reflect.
        # What came back, split by the STATE the garment came back in, aggregated per variant so
        # it rides along with the rows below instead of costing its own round trip.
        cond_units = (
            select(
                PosReturnLine.variant_id.label("variant_id"),
                func.coalesce(PosReturnLine.condition, "unstated").label("cond"),
                func.sum(PosReturnLine.quantity).label("units"),
            )
            .join(Order, Order.id == PosReturnLine.order_id)
            .where(PosReturnLine.tenant_id == tenant_id, *order_ok)
            .group_by(PosReturnLine.variant_id, PosReturnLine.condition)
            .subquery()
        )
        conds = (
            select(
                cond_units.c.variant_id,
                func.array_agg(cond_units.c.cond).label("conds"),
                func.array_agg(cond_units.c.units).label("cond_units"),
            )
            .group_by(cond_units.c.variant_id)
            .subquery()
        )

        stmt = (
            select(
                ProductVariant.id.label("variant_id"),
                Product.id.label("product_id"),
                Product.title.label("model"),
                Product.season.label("season"),
                Product.material.label("material"),
                Product.brand_id.label("brand_id"),
                size_column(ProductVariant.option_values).label("size"),
                color_column(ProductVariant.option_values).label("colour"),
                func.sum(lines.c.units).label("units_sold"),
                func.sum(lines.c.net - share).label("sales_net"),
                func.coalesce(func.sum(costs.c.cost), 0).label("cost"),
                func.coalesce(func.sum(costs.c.units_without_cost), 0).label("units_without_cost"),
                func.coalesce(func.sum(costs.c.units_cost_estimated), 0).label(
                    "units_cost_estimated"
                ),
                func.coalesce(func.sum(returns.c.units_returned), 0).label("units_returned"),
                func.coalesce(func.sum(returns.c.refund), 0).label("refund"),
                func.coalesce(func.sum(shelved.c.units_shelved), 0).label("units_shelved"),
                # What came back, split by the state it came back in, in the SAME statement: the
                # second round trip this used to need was a whole query for data that belongs to
                # these rows.
                conds.c.conds.label("conds"),
                conds.c.cond_units.label("cond_units"),
            )
            .select_from(lines)
            .join(Order, Order.id == lines.c.order_id)
            .join(order_net, order_net.c.order_id == lines.c.order_id)
            .join(ProductVariant, ProductVariant.id == lines.c.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(
                costs,
                and_(
                    costs.c.order_id == lines.c.order_id, costs.c.variant_id == lines.c.variant_id
                ),
            )
            .outerjoin(
                returns,
                and_(
                    returns.c.order_id == lines.c.order_id,
                    returns.c.variant_id == lines.c.variant_id,
                ),
            )
            .outerjoin(
                shelved,
                and_(
                    shelved.c.order_id == lines.c.order_id,
                    shelved.c.variant_id == lines.c.variant_id,
                ),
            )
            .outerjoin(conds, conds.c.variant_id == ProductVariant.id)
            .where(*product_ok)
            .group_by(
                ProductVariant.id,
                Product.id,
                Product.title,
                Product.season,
                Product.material,
                Product.brand_id,
                size_column(ProductVariant.option_values),
                color_column(ProductVariant.option_values),
                # One row per variant, so these are constant within the group; Postgres needs them
                # named here to allow the join's columns in the SELECT.
                conds.c.conds,
                conds.c.cond_units,
            )
        )
        result = (await session.execute(stmt)).all()

        # 5. What came back, split by the STATE the garment came back in. The cost a return gives
        # back is an estimate either way, but which estimate is only defensible when the reader can
        # see what came back: a sellable piece returns to the shelf and gives its cost back, a
        # damaged or written-off one is gone, and a piece going back to the supplier is not stock at
        # all. Lumping them into one "returned" number hid that.
        # The rows are per MODEL, COLOUR and SIZE, so the split is keyed the same way: one row
        # aggregates every order that sold that size in the window.
        by_condition: dict[Any, dict[str, int]] = {}
        for r in result:
            # Paired arrays from the joined CTE, in the order they were aggregated.
            for state, units in zip(r.conds or [], r.cond_units or [], strict=False):
                slot = by_condition.setdefault(r.variant_id, {})
                slot[str(state or "unstated")] = int(units or 0)

        rows: list[dict[str, Any]] = []
        for r in result:
            units = int(r.units_sold or 0)
            returned = int(r.units_returned or 0)
            shelved_units = min(int(r.units_shelved or 0), returned)
            sales_net = Decimal(r.sales_net or 0)
            booked_cost = Decimal(r.cost or 0)
            without_cost = int(r.units_without_cost or 0)
            estimated_units = int(r.units_cost_estimated or 0)
            costed_units = units - without_cost
            # The ledger books no cost on a return, so what goes back is estimated from the cost
            # of the units that WERE costed. A shop with nothing costed has nothing to give back.
            unit_cost = booked_cost / costed_units if costed_units > 0 else _ZERO
            cost_back = unit_cost * shelved_units
            conditions = by_condition.get(r.variant_id, {})
            revenue = sales_net - Decimal(r.refund or 0)
            cost = booked_cost - cost_back
            profit = revenue - cost
            # The revenue of the units whose cost nobody knows. It is real money taken, but it
            # cannot sit in the margin: with no cost against it, it reads as pure profit and the
            # shop is told it makes 93% when it does not. It is carried apart and named.
            revenue_costed = (
                revenue * Decimal(costed_units) / Decimal(units) if units > 0 else revenue
            )
            rows.append(
                {
                    "variant_id": str(r.variant_id),
                    "product_id": str(r.product_id),
                    "model": r.model,
                    "season": r.season,
                    "material": r.material,
                    "brand_id": str(r.brand_id) if r.brand_id else None,
                    "size": r.size,
                    "colour": r.colour,
                    "units_sold": units,
                    "units_returned": returned,
                    "revenue": _s(revenue),
                    "cost": _s(cost),
                    "gross_profit": _s(profit),
                    # The row margin follows the totals rule: profit over the revenue whose
                    # cost is known only. Dividing the whole profit by the whole revenue
                    # counted every uncosted piece as pure profit on this row while the
                    # totals below refused to -- two margins for one sale.
                    "margin_pct": (
                        _s((revenue_costed - cost) / revenue_costed * 100)
                        if revenue_costed > 0
                        else None
                    ),
                    "margin_pct_basis": "known_cost_revenue",
                    # Too few costed pieces to steer by: the margin is shown, and named as
                    # a small sample instead of reading like a settled rate.
                    "small_sample": costed_units < MIN_SAMPLE_UNITS,
                    "units_without_cost": without_cost,
                    # Costed from the variant's own cost, not from what the movement booked:
                    # a real number, but an estimate of what this sale cost that day.
                    "units_cost_estimated": estimated_units,
                    # What came back, by the state it came back in, and how many of those pieces
                    # actually returned to the shelf (the only ones that give cost back).
                    "returned_by_condition": conditions,
                    "units_returned_to_shelf": shelved_units,
                    "cost_returned": _s(cost_back),
                    "cost_returned_is_estimate": bool(returned and shelved_units),
                    "revenue_with_known_cost": _s(revenue_costed),
                    "revenue_without_cost": _s(revenue - revenue_costed),
                    "_profit": profit,
                    "_revenue": revenue,
                    "_cost": cost,
                    "_revenue_costed": revenue_costed,
                    "_profit_costed": revenue_costed - cost,
                }
            )
        rows.sort(key=lambda row: (-row["_profit"], row["model"] or "", row["size"] or ""))

        tot_rev = sum((r["_revenue"] for r in rows), _ZERO)
        tot_cost = sum((r["_cost"] for r in rows), _ZERO)
        tot_profit = tot_rev - tot_cost
        tot_rev_costed = sum((r["_revenue_costed"] for r in rows), _ZERO)
        tot_profit_costed = sum((r["_profit_costed"] for r in rows), _ZERO)
        # Profit over the revenue that carries a cost, and the profit of that revenue only: the
        # units nobody priced are counted and shown, never averaged in as if they were free.
        # (Dividing the whole profit by the costed revenue alone reads as 301% — the uncosted
        # revenue is still profit in the numerator, which is the same lie with a new divisor.)
        margin_pct = _s(tot_profit_costed / tot_rev_costed * 100) if tot_rev_costed > 0 else None
        no_cost = sum(r["units_without_cost"] for r in rows)
        tot_conditions: dict[str, int] = {}
        for r in rows:
            for state, units in r["returned_by_condition"].items():
                tot_conditions[state] = tot_conditions.get(state, 0) + units
        return {
            "period": {"start": lo.isoformat(), "end": hi.isoformat()},
            # When these figures were computed — every merchant number
            # states its as_of, like the dead-stock/reorder reports do.
            "as_of": datetime.now(UTC).isoformat(),
            "rows": rows,
            "totals": {
                "units_sold": sum(r["units_sold"] for r in rows),
                "revenue": _s(tot_rev),
                "cost": _s(tot_cost),
                "gross_profit": _s(tot_profit),
                "margin_pct": margin_pct,
                "profit_with_known_cost": _s(tot_profit_costed),
                # The margin is profit over the revenue whose cost is known. The rest is named
                # here so nobody reads it as profit.
                "margin_pct_basis": "known_cost_revenue",
                "cost_basis": COST_BASIS,
                "min_sample_units": MIN_SAMPLE_UNITS,
                "source": "orders, stock-ledger sale movements and POS return lines",
                "revenue_with_known_cost": _s(tot_rev_costed),
                "revenue_without_cost": _s(tot_rev - tot_rev_costed),
                "units_without_cost": no_cost,
                # Units priced from the variant's cost because the sale movement booked none.
                "units_cost_estimated": sum(r["units_cost_estimated"] for r in rows),
                "cost_is_complete": no_cost == 0,
                "units_returned": sum(r["units_returned"] for r in rows),
                "units_returned_to_shelf": sum(r["units_returned_to_shelf"] for r in rows),
                "returned_by_condition": tot_conditions,
                # The rule the numbers follow, spelled once for the screen.
                "cost_returned_basis": (
                    "estimate: the sale's average cost per unit for the pieces that went back on "
                    "the shelf; a damaged, written-off or supplier-bound piece gives back nothing"
                ),
            },
        }

    @staticmethod
    async def by_variant(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        start: date | datetime,
        end: date | datetime,
        channel: str | None = None,
        season: str | None = None,
        material: str | None = None,
        brand_id: UUID | None = None,
    ) -> dict[str, Any]:
        """One row per model, colour and size (see ``_by_variant`` for the rules)."""
        report = await ProfitReportService._by_variant(
            session,
            tenant_id,
            start=start,
            end=end,
            channel=channel,
            season=season,
            material=material,
            brand_id=brand_id,
        )
        for r in report["rows"]:
            for k in ("_profit", "_revenue", "_cost", "_revenue_costed", "_profit_costed"):
                r.pop(k, None)
        return report

    @staticmethod
    async def rollups(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        start: date | datetime,
        end: date | datetime,
        channel: str | None = None,
        season: str | None = None,
        material: str | None = None,
        brand_id: UUID | None = None,
    ) -> dict[str, Any]:
        """The same profit, cut by product, size, colour and branch.

        Product / size / colour are exact sums of the variant rows above, so they reconcile to
        the totals to the cent. A branch is the warehouse the sale movement left: an order's
        revenue, refund and cost are shared across branches by the units each branch shipped,
        and a sale the ledger never moved stock for is named "unknown branch" rather than
        dropped. Every cut carries the known-cost margin rule and the small-sample flag.
        """
        report = await ProfitReportService._by_variant(
            session,
            tenant_id,
            start=start,
            end=end,
            channel=channel,
            season=season,
            material=material,
            brand_id=brand_id,
        )
        rows = report["rows"]
        branch = await ProfitReportService._by_branch(
            session,
            tenant_id,
            start=start,
            end=end,
            channel=channel,
            season=season,
            material=material,
            brand_id=brand_id,
        )
        return {
            "period": report["period"],
            "as_of": report["as_of"],
            "by_product": _rollup(rows, lambda r: (r["product_id"], r["model"] or "")),
            "by_size": _rollup(rows, lambda r: (r["size"] or "", r["size"] or "")),
            "by_colour": _rollup(rows, lambda r: (r["colour"] or "", r["colour"] or "")),
            "by_branch": branch,
            "totals": report["totals"],
            "branch_basis": (
                "branch is the warehouse the sale movement left; an order's revenue, refund "
                "and cost are shared across branches by the units each branch shipped; a sale "
                "with no stock movement is shown as unknown branch"
            ),
        }

    @staticmethod
    async def _by_branch(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        start: date | datetime,
        end: date | datetime,
        channel: str | None = None,
        season: str | None = None,
        material: str | None = None,
        brand_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        lo, hi = _bounds(start, end)
        parts = _sale_parts(tenant_id, lo, hi, channel)
        lines, order_net, costs = parts["lines"], parts["order_net"], parts["costs"]
        returns, shelved, share = parts["returns"], parts["shelved"], parts["share"]
        # Which warehouse shipped how many of this (order, variant).
        shipped = (
            select(
                InventoryMovement.reference_id.label("order_id"),
                InventoryMovement.variant_id.label("variant_id"),
                InventoryMovement.warehouse_id.label("warehouse_id"),
                func.sum(InventoryMovement.quantity).label("units"),
            )
            .where(
                InventoryMovement.tenant_id == tenant_id,
                InventoryMovement.reason == "sale",
                InventoryMovement.direction == "out",
                InventoryMovement.reference_type == "order",
            )
            .group_by(
                InventoryMovement.reference_id,
                InventoryMovement.variant_id,
                InventoryMovement.warehouse_id,
            )
            .subquery()
        )
        stmt = (
            select(
                lines.c.order_id.label("order_id"),
                lines.c.variant_id.label("variant_id"),
                shipped.c.warehouse_id.label("warehouse_id"),
                Warehouse.name.label("branch"),
                lines.c.units.label("units"),
                (lines.c.net - share).label("sales_net"),
                func.coalesce(costs.c.cost, 0).label("cost"),
                func.coalesce(costs.c.units_without_cost, 0).label("units_without_cost"),
                func.coalesce(costs.c.units_cost_estimated, 0).label("units_cost_estimated"),
                func.coalesce(returns.c.units_returned, 0).label("units_returned"),
                func.coalesce(returns.c.refund, 0).label("refund"),
                func.coalesce(shelved.c.units_shelved, 0).label("units_shelved"),
                shipped.c.units.label("shipped_units"),
            )
            .select_from(lines)
            .join(Order, Order.id == lines.c.order_id)
            .join(order_net, order_net.c.order_id == lines.c.order_id)
            .join(ProductVariant, ProductVariant.id == lines.c.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(
                costs,
                and_(
                    costs.c.order_id == lines.c.order_id, costs.c.variant_id == lines.c.variant_id
                ),
            )
            .outerjoin(
                returns,
                and_(
                    returns.c.order_id == lines.c.order_id,
                    returns.c.variant_id == lines.c.variant_id,
                ),
            )
            .outerjoin(
                shelved,
                and_(
                    shelved.c.order_id == lines.c.order_id,
                    shelved.c.variant_id == lines.c.variant_id,
                ),
            )
            .outerjoin(
                shipped,
                and_(
                    shipped.c.order_id == lines.c.order_id,
                    shipped.c.variant_id == lines.c.variant_id,
                ),
            )
            .outerjoin(Warehouse, Warehouse.id == shipped.c.warehouse_id)
            .where(*_product_ok(season, material, brand_id))
        )
        found = (await session.execute(stmt)).all()
        # Total shipped per (order, variant), so each branch takes its unit share of the money.
        shipped_total: dict[tuple[Any, Any], int] = {}
        for r in found:
            if r.warehouse_id is not None:
                key = (r.order_id, r.variant_id)
                shipped_total[key] = shipped_total.get(key, 0) + int(r.shipped_units or 0)
        buckets: dict[str, dict[str, Any]] = {}
        for r in found:
            units = int(r.units or 0)
            returned = int(r.units_returned or 0)
            shelved_units = min(int(r.units_shelved or 0), returned)
            booked_cost = Decimal(r.cost or 0)
            without_cost = int(r.units_without_cost or 0)
            costed_units = units - without_cost
            unit_cost = booked_cost / costed_units if costed_units > 0 else _ZERO
            revenue = Decimal(r.sales_net or 0) - Decimal(r.refund or 0)
            cost = booked_cost - unit_cost * shelved_units
            revenue_costed = (
                revenue * Decimal(costed_units) / Decimal(units) if units > 0 else revenue
            )
            if r.warehouse_id is None:
                factor = Decimal(1)
                branch_key, branch_name = "", None
                share_units = units
            else:
                total_shipped = shipped_total.get((r.order_id, r.variant_id), 0)
                share_units = int(r.shipped_units or 0)
                factor = (
                    Decimal(share_units) / Decimal(total_shipped)
                    if total_shipped > 0
                    else Decimal(0)
                )
                branch_key, branch_name = str(r.warehouse_id), r.branch
            slot = buckets.setdefault(
                branch_key,
                {
                    "key": branch_key or None,
                    "label": branch_name,
                    "_units": _ZERO,
                    "_returned": _ZERO,
                    "_revenue": _ZERO,
                    "_cost": _ZERO,
                    "_revenue_costed": _ZERO,
                    "_without_cost": _ZERO,
                    "_estimated": _ZERO,
                },
            )
            slot["_units"] += Decimal(share_units) if r.warehouse_id is not None else Decimal(units)
            slot["_returned"] += Decimal(returned) * factor
            slot["_revenue"] += revenue * factor
            slot["_cost"] += cost * factor
            slot["_revenue_costed"] += revenue_costed * factor
            slot["_without_cost"] += Decimal(without_cost) * factor
            slot["_estimated"] += Decimal(int(r.units_cost_estimated or 0)) * factor
        return _finish_rollup(list(buckets.values()))

    @staticmethod
    async def summary(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        start: date | datetime,
        end: date | datetime,
        channel: str | None = None,
    ) -> dict[str, Any]:
        """Gross profit, expenses, net profit, and the stock still on the shelf at cost."""
        report = await ProfitReportService.by_variant(
            session, tenant_id, start=start, end=end, channel=channel
        )
        lo, hi = _bounds(start, end)
        expenses = (
            await session.execute(
                select(func.coalesce(func.sum(Expense.amount), 0)).where(
                    Expense.tenant_id == tenant_id,
                    Expense.status == "posted",
                    Expense.expense_date >= lo.date(),
                    Expense.expense_date
                    < hi.date() + (timedelta(days=1) if hi.time() != time.min else timedelta(0)),
                )
            )
        ).scalar_one()
        # The shelf is reported at the shop's own basis — the moving average its inventory
        # screen shows — not the FIFO purchase layers, which only cover stock that arrived by
        # a receipt. Reading layers here made this report say 10,026.00 for a shelf the screen
        # valued at 205,205.67. Imported locally to keep core free of a module-level cycle.
        from app.modules.inventory.services.valuation import ValuationService

        valuation = await ValuationService.calculate_valuation(session, tenant_id)
        gross = Decimal(report["totals"]["gross_profit"])
        spent = Decimal(expenses)
        return {
            **report["totals"],
            "period": report["period"],
            "as_of": report["as_of"],
            "expenses": _s(spent),
            "net_profit": _s(gross - spent),
            "stock_value_at_cost": _s(Decimal(valuation["total_valuation"])),
            "stock_units": int(valuation["total_quantity"]),
            "stock_unpriced_units": int(valuation.get("unpriced_quantity", 0) or 0),
        }


# ── HTTP ───────────────────────────────────────────────────────────────────────────────────────


router = APIRouter(prefix="/reports/profit", tags=["profit"])
PROFIT_SETTING = "reports.managers_see_profit"


class _ProfitGate:
    """Who may read what the shop paid for its stock and what it earns on it, or reprice a season.

    Never a till operator: without ``pos:override`` the answer is no, whatever the shop set. The
    shop owner (the holder of ``settings:write``) always may. A manager may while the OWNER leaves
    ``reports.managers_see_profit`` on, which is how every shop behaved before the setting existed,
    so it defaults to on. The owner is found by what the role can do, not by the name of the role.
    """

    async def __call__(
        self, ctx: Annotated[TenantContext, Depends(require_permission("pos:override"))]
    ) -> TenantContext:
        if "settings:write" in ctx.permission_codes:
            return ctx
        # Imported here, like dead_stock_report: a module-level import would add one more edge.
        from app.modules.settings.service import SettingsService

        allowed = (await SettingsService(ctx.session, ctx.tenant_id).resolve(PROFIT_SETTING)).value
        if allowed is not True:
            raise PermissionDeniedError("the shop owner keeps the profit reports to themselves")
        return ctx


ProfitCtx = Annotated[TenantContext, Depends(_ProfitGate())]


async def _shop_zone(session: AsyncSession, tenant_id: UUID) -> ZoneInfo:
    """The zone this merchant counts its days in (``tenants.timezone``).

    A bare report date is a SHOP day, never a UTC day: a sale at 00:30 in
    Cairo belongs to that Cairo day even though UTC still says yesterday
    (the sales-by-day report already reads it this way, so profit and
    sell-through must agree with it). An unset zone falls back to UTC; a
    stored zone that no longer resolves fails loudly, never as UTC.
    """
    from app.modules.identity.models import Tenant

    tz = (
        await session.execute(select(Tenant.timezone).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    name = (tz or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(f"unknown shop timezone {name!r}") from exc


def _parse(value: str, what: str, zone: ZoneInfo | None = None) -> datetime:
    text = value.strip()
    if len(text) == 10:
        # A bare date is the start of that shop day.
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise ValidationError(f"{what} must be an ISO date or datetime") from None
        return datetime.combine(day, time.min, tzinfo=zone or UTC)
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"{what} must be an ISO date or datetime") from None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _parse_end(value: str, zone: ZoneInfo | None = None) -> datetime:
    """The exclusive upper bound for an ``end`` the owner picked.

    A date means the whole of that day: the owner who asks for 1 December to 3 December means
    the 3rd too, so a bare date ends at the next SHOP midnight. Shopify and every merchant report
    reads a picked end date the same way (Shopify: a selected range is inclusive of the current
    period). An explicit datetime keeps its exact instant, so a caller that already computed an
    exclusive bound still gets one.
    """
    if len(value.strip()) == 10:
        try:
            day = date.fromisoformat(value.strip())
        except ValueError:
            raise ValidationError("end must be an ISO date or datetime") from None
        return datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone or UTC)
    return _parse(value, "end", zone)


@router.get("")
async def profit_summary(
    ctx: ProfitCtx, start: str, end: str, channel: str | None = None
) -> dict[str, Any]:
    """Gross profit, expenses, net profit and stock at cost over [start, end)."""
    zone = await _shop_zone(ctx.session, ctx.tenant_id)
    return await ProfitReportService.summary(
        ctx.session,
        ctx.tenant_id,
        start=_parse(start, "start", zone),
        end=_parse_end(end, zone),
        channel=channel,
    )


@router.get("/by-variant")
async def profit_by_variant(
    ctx: ProfitCtx,
    start: str,
    end: str,
    channel: str | None = None,
    season: str | None = None,
    material: str | None = None,
    brand_id: UUID | None = None,
) -> dict[str, Any]:
    """One row per model, colour and size, most profitable first; optionally one season, fabric or
    brand."""
    zone = await _shop_zone(ctx.session, ctx.tenant_id)
    return await ProfitReportService.by_variant(
        ctx.session,
        ctx.tenant_id,
        start=_parse(start, "start", zone),
        end=_parse_end(end, zone),
        channel=channel,
        season=season,
        material=material,
        brand_id=brand_id,
    )


@router.get("/rollups")
async def profit_rollups(
    ctx: ProfitCtx,
    start: str,
    end: str,
    channel: str | None = None,
    season: str | None = None,
    material: str | None = None,
    brand_id: UUID | None = None,
) -> dict[str, Any]:
    """The same profit cut by product, size, colour and branch, reconciling to the variant rows."""
    zone = await _shop_zone(ctx.session, ctx.tenant_id)
    return await ProfitReportService.rollups(
        ctx.session,
        ctx.tenant_id,
        start=_parse(start, "start", zone),
        end=_parse_end(end, zone),
        channel=channel,
        season=season,
        material=material,
        brand_id=brand_id,
    )
