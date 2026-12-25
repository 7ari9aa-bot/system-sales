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

from app.modules.analytics.contracts import (
    AnalysisPeriod,
    MaturityStatus,
    MetricDefinition,
    MetricFact,
    Relationship,
)
from app.modules.analytics.maturity import maturity_status
from app.modules.analytics.semantic import all_metrics, metric


class UnsupportedFilter(Exception):
    """The requested filter/dimension has no compiled path — answer with
    UNSUPPORTED, never with a substitute metric."""


def _assert_scoped(sql: str) -> None:
    if "tenant_id = :tenant_id" not in sql:
        raise RuntimeError("compiled SQL is not tenant-scoped — refusing to run")


# name → (statement, alias carrying the channel column or None, alias carrying workspace_id)
#
# The third element exists because a shop can run more than one business under one account
# (a clothing shop and a distribution arm), and every one of these tables is workspace-scoped.
# Reading without it answers "the whole account" to a question asked inside one business, which
# is how both-06 measured 3.0 where the active business had 1.0. The alias is recorded here,
# next to the statement, so a new metric cannot be added without saying which row's workspace
# decides it.
# "Delivered" for a shop is not only a courier event. A till sale is handed over at the counter, so
# it is delivered the moment its receipt is issued; reading ``shipments`` alone made every POS sale
# invisible to the revenue metrics (measured live: 72 receipts / 18,360.85 answered as zero). The
# two arms are an OR over the SAME orders, so an order that is both a till sale and a courier
# delivery is still counted once.
_DELIVERED_ORDERS = (
    "(o.id IN ("
    "  SELECT DISTINCT s.order_id FROM shipments s "
    "  WHERE s.tenant_id = :tenant_id AND s.status = 'delivered' "
    "  AND s.delivered_at >= :start AND s.delivered_at < :end"
    ") OR (o.id IN ("
    "  SELECT DISTINCT pr.order_id FROM pos_receipts pr "
    "  WHERE pr.tenant_id = :tenant_id AND pr.kind = 'sale' "
    "  AND pr.issued_at >= :start AND pr.issued_at < :end"
    ") AND NOT EXISTS ("
    # A voided sale is not revenue: its receipt still exists (the audit trail needs it) but the
    # sale never happened, so counting it would overstate the day by the voided amount.
    "  SELECT 1 FROM pos_receipts pv "
    "  WHERE pv.tenant_id = :tenant_id AND pv.order_id = o.id AND pv.kind = 'void'"
    "))) "
)

_STATEMENTS: dict[str, tuple[str, str | None, str]] = {
    # orders_placed: COALESCE(placed_at, created_at) is the declared
    # attribution timestamp (placed_at is NULLABLE in the real schema).
    "orders_placed": (
        "SELECT COUNT(*) AS value, 0 AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        # A cancelled order is not a sale the shop made: a voided till receipt keeps its order
        # row for the audit trail, so counting it made «آخر 3 أيام: 72 فاتورة» against the till's
        # own 63. Same rule the shift close and the day report already use.
        "AND o.status <> 'cancelled' "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end",
        "o",
        "o",
    ),
    "delivered_revenue": (
        "SELECT COUNT(DISTINCT o.id) AS value, "
        "COALESCE(SUM(o.grand_total), 0) AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND " + _DELIVERED_ORDERS,
        "o",
        "o",
    ),
    "shipped_orders": (
        "SELECT COUNT(*) AS value, 0 AS money_value "
        "FROM shipments s "
        "WHERE s.tenant_id = :tenant_id AND s.shipped_at IS NOT NULL "
        "AND s.status IN ('picked_up', 'in_transit', 'delivered') "
        "AND s.shipped_at >= :start AND s.shipped_at < :end",
        None,
        "s",
    ),
    "collected_revenue": (
        "SELECT COUNT(*) AS value, COALESCE(SUM(p.amount), 0) AS money_value "
        "FROM order_payments p "
        "WHERE p.tenant_id = :tenant_id AND p.paid_at IS NOT NULL "
        "AND p.provider IS DISTINCT FROM 'exchange_credit' "
        "AND p.provider IS DISTINCT FROM 'refusal_fee' "
        "AND p.paid_at >= :start AND p.paid_at < :end",
        None,
        "p",
    ),
    # A clothing shop discounts constantly (season clearance, second piece), and the column has
    # been on the order all along while nothing read it, so «الخصومات كام؟» had no answer.
    "discount_amount": (
        "SELECT COUNT(*) AS value, COALESCE(SUM(o.discount_total), 0) AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end",
        "o",
        "o",
    ),
    "refund_amount": (
        "SELECT COUNT(*) AS value, COALESCE(SUM(r.amount), 0) AS money_value "
        "FROM refunds r "
        "WHERE r.tenant_id = :tenant_id AND r.processed_at IS NOT NULL "
        "AND COALESCE(r.external_reference, '') NOT LIKE 'exchange_credit:%' "
        "AND r.processed_at >= :start AND r.processed_at < :end",
        None,
        "r",
    ),
}


def computable_metric_names() -> frozenset[str]:
    """Registered metrics that compile to a statement; composites (aov, net_revenue) do not."""
    return frozenset(
        name
        for name, definition in all_metrics().items()
        if definition.source != "composite" and name in _STATEMENTS
    )


def compile_metric(
    name: str,
    tenant_id: uuid.UUID,
    period: AnalysisPeriod,
    *,
    channel: str | None = None,
    workspace_id: uuid.UUID | None = None,
) -> tuple[str, dict]:
    """Compile one metric's statement; tenant-scoped or it does not compile."""
    definition: MetricDefinition = metric(name)
    if definition.source == "composite":
        raise UnsupportedFilter(f"{name} is composite — compute from its components")
    if name not in _STATEMENTS:
        raise UnsupportedFilter(f"metric {name} has no compiled path")
    sql, channel_alias, workspace_alias = _STATEMENTS[name]
    if channel is not None:
        if "channel" not in definition.dimensions_allowed or channel_alias is None:
            raise UnsupportedFilter(f"metric {name} cannot filter by channel")
        sql += f" AND {channel_alias}.channel = :channel"
    params: dict = {
        "tenant_id": str(tenant_id),
        "start": period.start,
        "end": period.end,
    }
    if channel is not None:
        params["channel"] = channel
    if workspace_id is not None:
        sql += f" AND {workspace_alias}.workspace_id = :workspace_id"
        params["workspace_id"] = str(workspace_id)
    _assert_scoped(sql)
    return sql, params


def _garment_breakdown(option: str) -> str:
    """delivered_revenue split by one garment option (size or colour).

    A clothing shop's first question is "which size sells", and until this existed the only
    dimensions the compiler could group by were channel, product, governorate and carrier — none
    of which is a size. The option lives on the variant (`product_variants.option_values`), so the
    split reads the delivered orders' lines and joins the variant.

    Two honest limits, both in the returned rows rather than in a footnote:
      * money is the LINE net (`order_items.total`), so the sizes add up to the goods sold and not
        to `delivered_revenue`, which is the order grand total including shipping;
      * a variant whose option was never filled in lands in `unspecified` instead of being dropped,
        so the buckets always account for every line.
    """
    return (
        "SELECT COALESCE(NULLIF(TRIM(v.option_values->>'" + option + "'), ''), 'unspecified') "
        "AS dimension_key, "
        "COALESCE(SUM(oi.quantity), 0) AS value, "
        "COALESCE(SUM(oi.total), 0) AS money_value "
        "FROM order_items oi "
        "JOIN orders o ON o.id = oi.order_id AND o.tenant_id = :tenant_id "
        "AND o.deleted_at IS NULL "
        "JOIN product_variants v ON v.id = oi.variant_id AND v.tenant_id = :tenant_id "
        "WHERE oi.tenant_id = :tenant_id AND " + _DELIVERED_ORDERS + "GROUP BY dimension_key"
    )


# (metric, dimension) → (statement, dimension column, alias carrying workspace_id). Keyed by the
# pair because one metric can legitimately have more than one breakdown path, and keying by the
# metric alone meant the second path silently overwrote the first. The workspace alias is here for
# the same reason as in _STATEMENTS: a breakdown read inside one business must not count another.
_BREAKDOWN_STATEMENTS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("orders_placed", "channel"): (
        "SELECT COALESCE(o.channel, 'unknown') AS dimension_key, "
        "COUNT(*) AS value, 0 AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND COALESCE(o.placed_at, o.created_at) >= :start "
        "AND COALESCE(o.placed_at, o.created_at) < :end "
        "GROUP BY dimension_key",
        "channel",
        "o",
    ),
    ("delivered_revenue", "channel"): (
        "SELECT COALESCE(o.channel, 'unknown') AS dimension_key, "
        "COUNT(DISTINCT o.id) AS value, "
        "COALESCE(SUM(o.grand_total), 0) AS money_value "
        "FROM orders o "
        "WHERE o.tenant_id = :tenant_id AND o.deleted_at IS NULL "
        "AND " + _DELIVERED_ORDERS + "GROUP BY dimension_key",
        "channel",
        "o",
    ),
    # The clothing dimensions: which size and which colour actually sold.
    ("delivered_revenue", "size"): (_garment_breakdown("size"), "size", "o"),
    ("delivered_revenue", "color"): (_garment_breakdown("color"), "color", "o"),
}


def compile_breakdown(
    name: str,
    tenant_id: uuid.UUID,
    period: AnalysisPeriod,
    *,
    dimension: str,
    workspace_id: uuid.UUID | None = None,
) -> tuple[str, dict]:
    """Compile a GROUP-BY breakdown; unknown dimensions refuse loudly."""
    definition = metric(name)
    if dimension not in definition.dimensions_allowed:
        raise UnsupportedFilter(f"metric {name} cannot break down by {dimension}")
    if (name, dimension) not in _BREAKDOWN_STATEMENTS:
        raise UnsupportedFilter(f"metric {name} has no {dimension} breakdown path")
    sql, column, workspace_alias = _BREAKDOWN_STATEMENTS[(name, dimension)]
    params: dict = {
        "tenant_id": str(tenant_id),
        "start": period.start,
        "end": period.end,
    }
    if workspace_id is not None:
        # A split's statement ends in GROUP BY, so the predicate goes into the WHERE — appending it
        # after the grouping is a syntax error, and "it compiled" is not a property this module
        # gets to assume (the first version of this line did exactly that and only the split test
        # caught it).
        predicate = f" AND {workspace_alias}.workspace_id = :workspace_id"
        if "GROUP BY" in sql:
            head, tail = sql.split("GROUP BY", 1)
            sql = head + predicate + " GROUP BY" + tail
        else:
            sql += predicate
        params["workspace_id"] = str(workspace_id)
    _assert_scoped(sql)
    return sql, params


async def compute_breakdown(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    name: str,
    period: AnalysisPeriod,
    *,
    dimension: str,
    workspace_id: uuid.UUID | None = None,
) -> list[tuple[str, Decimal, int]]:
    """(key, money_or_count_value, count) rows — values are money when the
    metric is money-valued, else raw counts."""
    definition = metric(name)
    sql, params = compile_breakdown(
        name, tenant_id, period, dimension=dimension, workspace_id=workspace_id
    )
    rows = (await session.execute(text(sql), params)).all()
    is_money = definition.semantic_type == "money"
    return [
        (
            row.dimension_key,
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
    workspace_id: uuid.UUID | None = None,
    fact_id: str,
) -> MetricFact:
    """Run the compiled statement and return the fact with its provenance."""
    definition = metric(name)
    sql, params = compile_metric(
        name, tenant_id, period, channel=channel, workspace_id=workspace_id
    )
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
