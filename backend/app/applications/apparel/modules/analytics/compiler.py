"""Query compiler (spec §7) — metric + period → parameter-bound SQL.

THE TENANT BOUNDARY IS ASSERTED, NOT ASSUMED: every compiled statement
carries ``tenant_id = :tenant_id`` from the run context, ``_assert_scoped``
refuses to run anything that does not, and the tests try to bypass it.
No LLM ever writes or edits this SQL; the registry decides what a metric
means and this module decides how it is computed.

v1 dimensions: ``channel`` (orders.channel — the only dimension column that
exists on the compiled tables today). Any other filter or dimension raises
Unsupported — the honest answer, never a silent substitution (§4.3).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.analytics.contracts import (
    AnalysisPeriod,
    MaturityStatus,
    MetricDefinition,
    MetricFact,
    Relationship,
)
from app.applications.apparel.modules.analytics.maturity import maturity_status
from app.applications.apparel.modules.analytics.semantic import all_metrics, metric


class UnsupportedFilter(Exception):
    """The requested filter/dimension has no compiled path — answer with
    UNSUPPORTED, never with a substitute metric."""


def _assert_scoped(sql: str) -> None:
    if "tenant_id = :tenant_id" not in sql:
        raise RuntimeError("compiled SQL is not tenant-scoped — refusing to run")


# name → (statement, alias carrying the channel column or None)
_STATEMENTS: dict[str, tuple[str, str | None]] = {
    # orders_placed: COALESCE(placed_at, created_at) is the declared
    # attribution timestamp (placed_at is NULLABLE in the real schema).
    "orders_placed": (
        "SELECT COUNT(*) AS value, 0 AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end",
        "o",
    ),
    "delivered_revenue": (
        "SELECT COUNT(DISTINCT o.id) AS value, "
        "COALESCE(SUM(o.grand_total), 0) AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND o.id IN ("
        "  SELECT DISTINCT s.order_id FROM shipments s "
        "  WHERE s.tenant_id = :tenant_id AND s.status = 'delivered' "
        "  AND s.delivered_at >= :start AND s.delivered_at < :end"
        ")",
        "o",
    ),
    "shipped_orders": (
        "SELECT COUNT(*) AS value, 0 AS money_value "
        "FROM shipments s "
        "WHERE s.tenant_id = :tenant_id AND s.shipped_at IS NOT NULL "
        "AND s.status IN ('picked_up', 'in_transit', 'delivered') "
        "AND s.shipped_at >= :start AND s.shipped_at < :end",
        None,
    ),
    "collected_revenue": (
        "SELECT COUNT(*) AS value, COALESCE(SUM(p.amount), 0) AS money_value "
        "FROM order_payments p "
        "WHERE p.tenant_id = :tenant_id AND p.paid_at IS NOT NULL "
        "AND p.paid_at >= :start AND p.paid_at < :end",
        None,
    ),
    "refund_amount": (
        "SELECT COUNT(*) AS value, COALESCE(SUM(r.amount), 0) AS money_value "
        "FROM refunds r "
        "WHERE r.tenant_id = :tenant_id AND r.processed_at IS NOT NULL "
        "AND r.processed_at >= :start AND r.processed_at < :end",
        None,
    ),
    # Garments, not orders: one order of three shirts is three units, and a size
    # break-out that counted orders would call them one. The join is on the order
    # because the period belongs to the order, while the quantity belongs to the line.
    "units_sold": (
        "SELECT COALESCE(SUM(oi.quantity), 0) AS value, 0 AS money_value "
        "FROM order_items oi "
        "JOIN orders o ON o.id = oi.order_id AND o.tenant_id = oi.tenant_id "
        "WHERE oi.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end",
        "o",
    ),
}


#: Registered metrics that deliberately have no compiled statement yet, each with the
#: reason. They are declared because a screen, an answer or an agent names them — a
#: metric that silently cannot be computed is worse than one that is absent, because the
#: reader cannot tell "zero" from "never measured". Anything not here and not composite
#: must compile; ``tests/test_apparel_metric_sources.py`` enforces that.
DEFERRED: dict[str, str] = {
    "sell_through": (
        "needs units received per variant (inventory_movements direction='in') over the "
        "same window as units sold, and the received side has no per-line cost basis yet"
    ),
    "sell_through_by_size": "same as sell_through, with the size break-out on both sides",
    "sell_through_by_colour": "same as sell_through, with the colour break-out on both sides",
    "size_stockout_rate": (
        "a snapshot, and the compiler only compiles period-bounded statements: a "
        "stockout is true right now, not inside a window. Needs a snapshot path first"
    ),
    "season_aging": (
        "needs the receipt date of the units still on hand (FIFO layers), which "
        "inventory_cost_layers holds for costing but not yet as an age per variant"
    ),
    "return_rate_by_variant": (
        "refunds carry no line items, so a returned unit cannot be attributed to a "
        "variant or a size; the schema change comes before the metric"
    ),
    "variant_gross_margin": (
        "variant_costs holds a cost, but a sale must be priced at the cost in force on "
        "the day it happened; booking today's cost against an old sale is a wrong number "
        "that looks right"
    ),
}


def computable_metric_names() -> frozenset[str]:
    """Registered metrics that compile to a statement; composites (aov, net_revenue) do not.

    ``DEFERRED`` metrics are excluded by name, not by falling through: the set answers
    "what can I actually compute", and a metric that is merely declared must not appear
    in it.
    """
    return frozenset(
        name
        for name, definition in all_metrics().items()
        if definition.source != "composite" and name in _STATEMENTS and name not in DEFERRED
    )


def compile_metric(
    name: str,
    tenant_id: uuid.UUID,
    period: AnalysisPeriod,
    *,
    channel: str | None = None,
) -> tuple[str, dict]:
    """Compile one metric's statement; tenant-scoped or it does not compile."""
    definition: MetricDefinition = metric(name)
    if definition.source == "composite":
        raise UnsupportedFilter(f"{name} is composite — compute from its components")
    if name not in _STATEMENTS:
        raise UnsupportedFilter(f"metric {name} has no compiled path")
    sql, channel_alias = _STATEMENTS[name]
    if channel is not None:
        if "channel" not in definition.dimensions_allowed or channel_alias is None:
            raise UnsupportedFilter(f"metric {name} cannot filter by channel")
        sql += f" AND {channel_alias}.channel = :channel"
    _assert_scoped(sql)
    params: dict = {
        "tenant_id": str(tenant_id),
        "start": period.start,
        "end": period.end,
    }
    if channel is not None:
        params["channel"] = channel
    return sql, params


_BREAKDOWN_STATEMENTS: dict[str, tuple[str, str]] = {
    # name → (statement, dimension column) — v1: channel only.
    "orders_placed": (
        "SELECT COALESCE(o.channel, 'unknown') AS channel_key, "
        "COUNT(*) AS value, 0 AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end "
        "GROUP BY channel_key",
        "channel",
    ),
    "delivered_revenue": (
        "SELECT COALESCE(o.channel, 'unknown') AS channel_key, "
        "COUNT(DISTINCT o.id) AS value, "
        "COALESCE(SUM(o.grand_total), 0) AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND o.id IN ("
        "  SELECT DISTINCT s.order_id FROM shipments s "
        "  WHERE s.tenant_id = :tenant_id AND s.status = 'delivered' "
        "  AND s.delivered_at >= :start AND s.delivered_at < :end"
        ") "
        "GROUP BY channel_key",
        "channel",
    ),
}


def compile_breakdown(
    name: str,
    tenant_id: uuid.UUID,
    period: AnalysisPeriod,
    *,
    dimension: str,
) -> tuple[str, dict]:
    """Compile a GROUP-BY breakdown; unknown dimensions refuse loudly."""
    definition = metric(name)
    if dimension not in definition.dimensions_allowed:
        raise UnsupportedFilter(f"metric {name} cannot break down by {dimension}")
    if name not in _BREAKDOWN_STATEMENTS:
        raise UnsupportedFilter(f"metric {name} has no {dimension} breakdown path")
    sql, column = _BREAKDOWN_STATEMENTS[name]
    _assert_scoped(sql)
    params: dict = {
        "tenant_id": str(tenant_id),
        "start": period.start,
        "end": period.end,
    }
    return sql, params


async def compute_breakdown(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    name: str,
    period: AnalysisPeriod,
    *,
    dimension: str,
) -> list[tuple[str, Decimal, int]]:
    """(key, money_or_count_value, count) rows — values are money when the
    metric is money-valued, else raw counts."""
    definition = metric(name)
    sql, params = compile_breakdown(name, tenant_id, period, dimension=dimension)
    rows = (await session.execute(text(sql), params)).all()
    is_money = definition.semantic_type == "money"
    return [
        (
            row.channel_key,
            Decimal(str(row.money_value if is_money else row.value)),
            int(row.value),
        )
        for row in rows
    ]


def _maturity_for(definition: MetricDefinition) -> MaturityStatus:
    if definition.maturity_policy.kind == "immediate":
        return MaturityStatus.MATURE
    # Resolution curves (§6.6) need accumulated status history; until the
    # curves exist the honest status for a settling metric is PARTIAL.
    return maturity_status(None)


async def compute_fact(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    name: str,
    period: AnalysisPeriod,
    *,
    channel: str | None = None,
    fact_id: str,
) -> MetricFact:
    """Run the compiled statement and return the fact with its provenance."""
    definition = metric(name)
    sql, params = compile_metric(name, tenant_id, period, channel=channel)
    row = (await session.execute(text(sql), params)).one()
    is_money = definition.semantic_type == "money"
    value = Decimal(str(row.money_value if is_money else row.value))
    now = datetime.now(UTC)
    return MetricFact(
        id=fact_id,
        metric=name,
        value=value,
        unit="money" if is_money else "count",
        period=period,
        filters={"channel": channel} if channel else {},
        source=definition.source,
        computed_at=now,
        data_as_of=now,
        maturity_status=_maturity_for(definition),
        metric_version=definition.version,
        relationship=Relationship.OBSERVED,
    )
