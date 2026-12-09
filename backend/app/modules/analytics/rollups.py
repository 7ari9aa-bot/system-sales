"""Daily aggregates + inventory snapshot: incremental, idempotent, watermarked.

Rebuild semantics: a day range is DELETED and re-inserted from the
transactional tables in one transaction, so re-running any range (retry,
backfill, late return) converges to the same rows — no double counting,
no drift between runs. The watermark records how far finalisation has
reached; ``reconcile_day`` proves a rolled day still equals the live
transactional read, which is the drift alarm the design requires.

Days are merchant-local (tenant timezone, default Africa/Cairo) to match
the daily series the owner already sees. Caller owns the transaction
(services flush, never commit) and binds the tenant GUC for RLS.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.metric_service import envelope

DEFAULT_TIMEZONE = "Africa/Cairo"


async def rebuild_range(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    start_day: date,
    end_day: date,
    timezone: str = DEFAULT_TIMEZONE,
) -> dict:
    """Rebuild daily sales + variant rollups for [start_day, end_day]."""
    if end_day < start_day:
        raise ValueError("end_day must not precede start_day")
    params = {
        "tenant_id": str(tenant_id),
        "start_day": start_day,
        "end_day": end_day,
        "tz": timezone,
    }
    await session.execute(
        text("""DELETE FROM analytics_daily_sales
                 WHERE tenant_id = :tenant_id AND day BETWEEN :start_day AND :end_day"""),
        params,
    )
    await session.execute(
        text("""DELETE FROM analytics_daily_variant
                 WHERE tenant_id = :tenant_id AND day BETWEEN :start_day AND :end_day"""),
        params,
    )
    sales = await session.execute(
        text("""
            INSERT INTO analytics_daily_sales
                (id, tenant_id, day, channel, orders_count, units,
                 net_item_revenue, discount_total)
            SELECT gen_random_uuid(), :tenant_id,
                   (o.placed_at AT TIME ZONE :tz)::date,
                   COALESCE(NULLIF(TRIM(o.channel), ''), 'unrecorded'),
                   COUNT(DISTINCT o.id), COALESCE(SUM(i.quantity), 0),
                   COALESCE(SUM(i.total), 0), COALESCE(SUM(o.discount_total), 0)
              FROM orders o
              LEFT JOIN order_items i ON i.order_id = o.id AND i.tenant_id = o.tenant_id
             WHERE o.tenant_id = :tenant_id
               AND o.status NOT IN ('cancelled', 'draft') AND o.deleted_at IS NULL
               AND (o.placed_at AT TIME ZONE :tz)::date BETWEEN :start_day AND :end_day
             GROUP BY 3, 4
        """),
        params,
    )
    variant = await session.execute(
        text("""
            INSERT INTO analytics_daily_variant
                (id, tenant_id, day, variant_id, units_sold, units_returned,
                 net_revenue, cost, units_without_cost)
            SELECT gen_random_uuid(), :tenant_id, d.day, d.variant_id,
                   SUM(d.units_sold), SUM(d.units_returned), SUM(d.net_revenue),
                   SUM(d.cost), SUM(d.units_without_cost)
              FROM (
                SELECT (o.placed_at AT TIME ZONE :tz)::date AS day, i.variant_id,
                       SUM(i.quantity) AS units_sold, 0 AS units_returned,
                       SUM(i.total) AS net_revenue, 0 AS cost, 0 AS units_without_cost
                  FROM order_items i JOIN orders o ON o.id = i.order_id
                 WHERE i.tenant_id = :tenant_id
                   AND o.status NOT IN ('cancelled', 'draft') AND o.deleted_at IS NULL
                   AND (o.placed_at AT TIME ZONE :tz)::date BETWEEN :start_day AND :end_day
                 GROUP BY 1, 2
                UNION ALL
                SELECT (o.placed_at AT TIME ZONE :tz)::date, m.variant_id,
                       0, 0, 0,
                       SUM(COALESCE(m.cost_value, vc.avg_cost * m.quantity, 0)),
                       SUM(CASE WHEN m.cost_value IS NULL AND vc.avg_cost IS NULL
                                THEN m.quantity ELSE 0 END)
                  FROM inventory_movements m
                  JOIN orders o ON o.id = m.reference_id AND o.tenant_id = m.tenant_id
                  LEFT JOIN variant_costs vc
                    ON vc.tenant_id = m.tenant_id AND vc.variant_id = m.variant_id
                 WHERE m.tenant_id = :tenant_id AND m.reason = 'sale'
                   AND m.direction = 'out' AND m.reference_type = 'order'
                   AND o.status NOT IN ('cancelled', 'draft') AND o.deleted_at IS NULL
                   AND (o.placed_at AT TIME ZONE :tz)::date BETWEEN :start_day AND :end_day
                 GROUP BY 1, 2
                UNION ALL
                SELECT (r.issued_at AT TIME ZONE :tz)::date, rl.variant_id,
                       0, SUM(rl.quantity), -SUM(rl.refund_total), 0, 0
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                   AND (r.issued_at AT TIME ZONE :tz)::date BETWEEN :start_day AND :end_day
                 GROUP BY 1, 2
              ) d
             GROUP BY d.day, d.variant_id
        """),
        params,
    )
    await session.execute(
        text("""
            INSERT INTO analytics_rollup_watermarks (tenant_id, rolled_through)
            VALUES (:tenant_id, :end_day)
            ON CONFLICT (tenant_id) DO UPDATE
               SET rolled_through = GREATEST(
                   COALESCE(analytics_rollup_watermarks.rolled_through, :end_day), :end_day)
        """),
        params,
    )
    await session.flush()
    return {
        "sales_rows": sales.rowcount,
        "variant_rows": variant.rowcount,
        "start_day": start_day.isoformat(),
        "end_day": end_day.isoformat(),
    }


async def take_snapshot(
    session: AsyncSession, tenant_id: uuid.UUID, *, day: date | None = None
) -> dict:
    """Snapshot current on-hand per variant/warehouse for ``day`` (default today UTC).

    Backfill-safe in the honest sense: a snapshot can only record the
    stock that exists when it runs, so re-running for a past day rewrites
    that day with today's stock — callers must only snapshot today (the
    scheduler does). Past days are never fabricated from movements here.
    """
    day = day or datetime.now(UTC).date()
    params = {"tenant_id": str(tenant_id), "day": day}
    await session.execute(
        text("""DELETE FROM analytics_inventory_snapshot_daily
                 WHERE tenant_id = :tenant_id AND day = :day"""),
        params,
    )
    result = await session.execute(
        text("""
            INSERT INTO analytics_inventory_snapshot_daily
                (id, tenant_id, day, variant_id, warehouse_id, on_hand, value_at_cost)
            SELECT gen_random_uuid(), :tenant_id, :day, b.variant_id, b.warehouse_id,
                   GREATEST(b.on_hand - b.quarantined, 0),
                   CASE WHEN vc.avg_cost IS NULL THEN NULL
                        ELSE GREATEST(b.on_hand - b.quarantined, 0) * vc.avg_cost END
              FROM inventory_balances b
              LEFT JOIN variant_costs vc
                ON vc.tenant_id = b.tenant_id AND vc.variant_id = b.variant_id
             WHERE b.tenant_id = :tenant_id
        """),
        params,
    )
    await session.execute(
        text("""
            INSERT INTO analytics_rollup_watermarks (tenant_id, snapshot_through)
            VALUES (:tenant_id, :day)
            ON CONFLICT (tenant_id) DO UPDATE
               SET snapshot_through = GREATEST(
                   COALESCE(analytics_rollup_watermarks.snapshot_through, :day), :day)
        """),
        params,
    )
    await session.flush()
    return {"snapshot_rows": result.rowcount, "day": day.isoformat()}


async def run_daily(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    timezone: str = DEFAULT_TIMEZONE,
    lookback_days: int = 3,
    now: datetime | None = None,
) -> dict:
    """Scheduler entry: finalise the last ``lookback_days`` + snapshot today.

    The lookback window absorbs late returns/cancellations; rebuild is
    idempotent so overlapping runs are harmless.
    """
    today = (now or datetime.now(UTC)).date()
    rolled = await rebuild_range(
        session,
        tenant_id,
        start_day=today - timedelta(days=lookback_days),
        end_day=today,
        timezone=timezone,
    )
    snapped = await take_snapshot(session, tenant_id, day=today)
    return {**rolled, **snapped}


async def latest_snapshot_summary(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> dict:
    result = await session.execute(
        text("""
            SELECT day, SUM(on_hand) AS units, SUM(value_at_cost) AS value,
                   COUNT(*) FILTER (WHERE value_at_cost IS NULL) AS uncosted_rows
              FROM analytics_inventory_snapshot_daily
             WHERE tenant_id = :tenant_id
             GROUP BY day ORDER BY day DESC LIMIT 1
        """),
        {"tenant_id": str(tenant_id)},
    )
    row = result.mappings().first()
    if row is None:
        return envelope(
            "inventory_snapshot",
            since=since,
            until=until,
            status="insufficient_data",
            warnings=["لقطة المخزون اليومية لسه ما اتاخدتش؛ هتتاخد مع أول تشغيل يومي."],
        )
    return envelope(
        "inventory_snapshot",
        since=since,
        until=until,
        value=str(Decimal(str(row["value"] or 0)).quantize(Decimal("0.01"))),
        n=int(row["units"] or 0),
        extra={
            "snapshot_day": row["day"].isoformat(),
            "uncosted_rows": int(row["uncosted_rows"] or 0),
        },
    )


async def reconcile_day(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    day: date,
    timezone: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    """Rolled day vs live transactional read — drift must be exactly zero."""
    params = {"tenant_id": str(tenant_id), "day": day, "tz": timezone}
    rolled = await session.execute(
        text("""SELECT COALESCE(SUM(net_item_revenue), 0) AS revenue,
                       COALESCE(SUM(units), 0) AS units
                  FROM analytics_daily_sales
                 WHERE tenant_id = :tenant_id AND day = :day"""),
        params,
    )
    live = await session.execute(
        text("""
            SELECT COALESCE(SUM(i.total), 0) AS revenue,
                   COALESCE(SUM(i.quantity), 0) AS units
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id
               AND o.status NOT IN ('cancelled', 'draft') AND o.deleted_at IS NULL
               AND (o.placed_at AT TIME ZONE :tz)::date = :day
        """),
        params,
    )
    r, live_row = rolled.mappings().one(), live.mappings().one()
    revenue_diff = Decimal(str(r["revenue"])) - Decimal(str(live_row["revenue"]))
    units_diff = int(r["units"]) - int(live_row["units"])
    return {
        "day": day.isoformat(),
        "revenue_diff": str(revenue_diff),
        "units_diff": units_diff,
        "ok": revenue_diff == 0 and units_diff == 0,
    }
