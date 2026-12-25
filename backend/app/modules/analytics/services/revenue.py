"""Revenue, order counts, refunds, and daily series analytics readers."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.timekit import ResolvedTimezone, resolve_timezone


async def _resolve_tenant_currency(session, tenant_id):
    from app.modules.analytics import service as analytics_service

    return await analytics_service.resolve_tenant_currency(session, tenant_id)


from ._common import (  # noqa: E402
    _GROSS_PAYMENT_STATUSES,
    _REFUND_STATUSES,
    _UNPLACED_ORDER_STATUSES,
    ZERO,
    _aov,
    _money,
    bind_window,
    net_of,
)

# One definition of "the money the shop took in", shared by the single-row
# reader and the combined summary below — the same rule as
# ``_REFUNDED_MONEY_SQL``: the gross and refunded families drifted apart once
# already, and a fragment copied in two places is how it happens again.
# The fragment returns ``(at, amount, order_id, channel, currency, source)``
# rows; the caller aggregates them. ``order_id``/``channel`` ride along so
# the homepage can split the SAME money by channel and name it on the
# timeline without a second copy of these predicates drifting from the
# summary's. ``currency``/``source`` ride along for the same reason: the
# hero summed till invoices and captured payments across currencies
# into one "net sales" figure — a USD payment added to EGP sales as if
# it were pounds, and a deposit on an undelivered parcel read as a
# sale. The split is stated, never re-derived.
_GROSS_MONEY_SQL = f"""
                SELECT r.issued_at AS at, o.grand_total AS amount,
                       o.id AS order_id, o.channel AS channel,
                       o.currency AS currency, 'till' AS source
                  FROM pos_receipts r
                  JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
                 WHERE r.tenant_id = :tenant_id
                   AND r.kind = 'sale'
                   AND o.status <> 'cancelled'
                   AND o.deleted_at IS NULL
                   AND r.issued_at >= :since
                   AND r.issued_at < :until
                UNION ALL
                SELECT p.paid_at AS at, p.amount AS amount,
                       o.id AS order_id, o.channel AS channel,
                       p.currency AS currency, 'captured' AS source
                  FROM order_payments p
                  JOIN orders o ON o.id = p.order_id AND o.tenant_id = p.tenant_id
                 WHERE p.tenant_id = :tenant_id
                   -- A captured payment on an order later cancelled (or
                   -- soft-deleted) is not a sale until/unless it is kept;
                   -- the till branch already excludes cancelled orders,
                   -- this branch used to count them (review2).
                   AND o.status NOT IN ('cancelled', 'draft')
                   AND o.deleted_at IS NULL
                   AND p.status IN {_GROSS_PAYMENT_STATUSES}
                   -- Exchange credit is value moved between invoices
                   -- (counted when the original tender captured) and a
                   -- refusal fee is not goods revenue: counting either
                   -- here fabricated sales on the exchange/fee day.
                   AND p.provider IS DISTINCT FROM 'exchange_credit'
                   AND p.provider IS DISTINCT FROM 'refusal_fee'
                   AND p.paid_at >= :since
                   AND p.paid_at < :until
                   AND NOT EXISTS (
                       SELECT 1 FROM pos_receipts pr
                        WHERE pr.tenant_id = p.tenant_id
                          AND pr.order_id = p.order_id
                          AND pr.kind = 'sale'
                   )
"""

# One definition of "the money the shop gave back", shared by the summary and the day
# series. They drifted apart once already: the summary guarded a till-sold order on its
# SALE receipt while the series guarded on the RETURN receipt, and because the till's card
# reversal writes a refund row hanging off the original sale's payment (while the return
# receipt carries an order of its own), the series counted those returns twice and the
# dashboard's day card read 5,198.91 against the till's own 4,007.43 — measured live.
# One fragment is what stops the two readers from disagreeing again.
_REFUNDED_MONEY_SQL = f"""
        SELECT r.issued_at AS at, rl.refund_total AS amount,
               rl.order_id AS order_id, o.channel AS channel,
               COALESCE(o.currency, 'EGP') AS currency, 'till' AS source
          FROM pos_return_lines rl
          JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
          LEFT JOIN orders o ON o.id = rl.order_id AND o.tenant_id = rl.tenant_id
         WHERE rl.tenant_id = :tenant_id
           AND r.kind = 'return'
           AND r.issued_at >= :since
           AND r.issued_at < :until
        UNION ALL
        SELECT COALESCE(f.processed_at, f.created_at) AS at, f.amount AS amount,
               p.order_id AS order_id, o.channel AS channel,
               p.currency AS currency, 'captured' AS source
          FROM refunds f
          JOIN order_payments p ON p.id = f.payment_id AND p.tenant_id = f.tenant_id
          JOIN orders o ON o.id = p.order_id AND o.tenant_id = p.tenant_id
         WHERE f.tenant_id = :tenant_id
           AND f.status IN {_REFUND_STATUSES}
           -- The exchange transfer leg (marked exchange_credit:...)
           -- moved value onto the replacement; it is not money given
           -- back. A later refund OF the credit payment is real and
           -- still counts (its marker is absent).
           AND COALESCE(f.external_reference, '') NOT LIKE 'exchange_credit:%'
           AND p.provider IS DISTINCT FROM 'refusal_fee'
           AND COALESCE(f.processed_at, f.created_at) >= :since
           AND COALESCE(f.processed_at, f.created_at) < :until
           -- An order SOLD at the till is counted entirely by the till: its return lines
           -- already carry the money that came back, and the refund row the till writes for
           -- a card reversal hangs off the SALE's payment while the return receipt has an
           -- order of its own. Guarding on the return receipt therefore missed it.
           AND NOT EXISTS (
               SELECT 1 FROM pos_receipts pr
                WHERE pr.tenant_id = p.tenant_id
                  AND pr.order_id = p.order_id
                  AND pr.kind = 'sale'
           )
"""


async def revenue(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> Decimal:
    """§55: gross sales in the window (refunds NOT subtracted) — till and web alike.

    A cashier sale never writes an ``order_payments`` row: its money lives on the
    invoice (``orders.grand_total``) and is only ever read back through the receipt.
    Reading ``order_payments`` alone therefore under-counted every shop that sells at
    the till — measured live on fihrist.world, 7,697.30 against the 16,211.93 the
    till itself reports for the same 63 invoices. The receipts are the shop's own
    record of what it sold, so they are read as the primary source here, and an order
    that never reached the till still counts once through its captured payment.
    A voided invoice is not a sale: the till's own day report already excludes it.
    """
    since, until = bind_window(since, until)
    result = await session.execute(
        text(
            f"""
            SELECT COALESCE(SUM(amount), 0)
              FROM (
                    {_GROSS_MONEY_SQL}
                   ) sold
            """
        ),
        {"tenant_id": str(tenant_id), "since": since, "until": until},
    )
    return _money(result.scalar_one() or 0)


async def net_revenue(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> Decimal:
    """§55: revenue minus refunded_amount in the same window (may be negative)."""
    from app.modules.analytics import service as analytics_service

    gross = await analytics_service.revenue(session, tenant_id, since=since, until=until)
    refunded = await analytics_service.refunded_amount(session, tenant_id, since=since, until=until)
    net, _excess = net_of(gross, refunded)
    return net


async def orders_count(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> int:
    """§55: count of orders placed in the window (draft/cancelled excluded)."""
    since, until = bind_window(since, until)
    result = await session.execute(
        text(
            f"""
            SELECT COUNT(*)
              FROM orders
             WHERE tenant_id = :tenant_id
               AND status NOT IN {_UNPLACED_ORDER_STATUSES}
               AND deleted_at IS NULL
               AND placed_at >= :since
               AND placed_at < :until
            """
        ),
        {"tenant_id": str(tenant_id), "since": since, "until": until},
    )
    return int(result.scalar_one() or 0)


async def refunded_amount(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> Decimal:
    """§55: total refunded money in the window — till returns and web refunds.

    A till return is priced on its own return receipt (``pos_return_lines.refund_total``,
    the original line price minus that line's share of the order discount) and its refund
    row is excluded by the SALE-receipt guard, so a return is counted exactly once no matter
    which way the money went back. Measured live on fihrist.world: 4,007.43, matching the
    till's own sales report to the piastre.
    """
    since, until = bind_window(since, until)
    result = await session.execute(
        text(
            f"""
            SELECT COALESCE(SUM(amount), 0)
              FROM ({_REFUNDED_MONEY_SQL}
                   ) refunded
            """
        ),
        {"tenant_id": str(tenant_id), "since": since, "until": until},
    )
    return _money(result.scalar_one())


async def aov(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> Decimal:
    """§55: AVERAGE ORDER VALUE = GROSS revenue / orders_count."""
    from app.modules.analytics import service as analytics_service

    count = await analytics_service.orders_count(session, tenant_id, since=since, until=until)
    gross = await analytics_service.revenue(session, tenant_id, since=since, until=until)
    return _aov(gross, count)


async def _summary_aggregates(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
) -> tuple[Decimal, Decimal, int]:
    """Gross, refunded and order count for one window in ONE statement.

    ``revenue_summary`` used to await the three readers one after another —
    three round trips that all scan the same window, each paying its own
    latency (and, across regions, its own network hop). The three aggregates
    are scalar subqueries over the SAME fragments the single readers use
    (``_GROSS_MONEY_SQL`` / ``_REFUNDED_MONEY_SQL`` / the placed-orders
    predicate), so the numbers cannot drift from the ones the standalone
    readers return — ``test_analytics_correctness`` pins both paths to the
    same fixtures. One statement, one round trip, same arithmetic.
    """
    since, until = bind_window(since, until)
    row = (
        await session.execute(
            text(
                f"""
                SELECT
                  (SELECT COALESCE(SUM(amount), 0)
                     FROM ({_GROSS_MONEY_SQL}) sold) AS gross,
                  (SELECT COALESCE(SUM(amount), 0)
                     FROM ({_REFUNDED_MONEY_SQL}) refunded) AS refunded,
                  (SELECT COUNT(*)
                     FROM orders
                    WHERE tenant_id = :tenant_id
                      AND status NOT IN {_UNPLACED_ORDER_STATUSES}
                      AND deleted_at IS NULL
                      AND placed_at >= :since
                      AND placed_at < :until) AS orders_count
                """
            ),
            {"tenant_id": str(tenant_id), "since": since, "until": until},
        )
    ).one()
    return _money(row[0]), _money(row[1]), int(row[2] or 0)


async def revenue_summary(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str | None = None,
    zone: ResolvedTimezone | str | None = None,
    currency: str | None = None,
) -> dict:
    """Every money figure for one window, each labelled with its own family.

    Two statements, not five: the aggregates come from
    :func:`_summary_aggregates` in one round trip, and the tenant row (zone +
    currency) is read once via ``tenant_locale`` — or not at all when the
    caller already resolved it and passes ``zone``/``currency`` (the overview
    route resolves once and shares it with the daily series instead of every
    reader re-querying the same row).

    Pre-resolved inputs are normalised, not trusted blindly: a bare-string
    zone carries no provenance, so it is read as the caller's own choice
    (source ``param`` — the same rule ``resolve_timezone`` applies to a
    ``?timezone=`` value), and a currency is stripped and upper-cased the way
    ``resolve_locale`` upper-cases the tenant row's. Passing a plain string
    used to raise ``AttributeError`` on ``zone.source``; a lowercase currency
    used to reach the wire as-is.
    """
    from app.modules.analytics import service as analytics_service

    since, until = bind_window(since, until)
    if isinstance(zone, str) and not isinstance(zone, ResolvedTimezone):
        zone = resolve_timezone(zone)
    if isinstance(currency, str):
        currency = currency.strip().upper() or None
    gross, refunded, count = await _summary_aggregates(session, tenant_id, since=since, until=until)
    net, excess = net_of(gross, refunded)
    if zone is None or currency is None:
        resolved_zone, resolved_currency = await analytics_service.resolve_locale(
            session, tenant_id, timezone
        )
        zone = resolved_zone if zone is None else zone
        currency = resolved_currency if currency is None else currency
    return {
        "currency": currency,
        "timezone": str(zone),
        "timezone_source": zone.source,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "gross_revenue": gross,
        "refunded_amount": refunded,
        "net_revenue": net,
        "refund_excess": excess,
        "orders_count": count,
        "gross_aov": _aov(gross, count),
        "net_aov": _aov(net, count),
    }


async def daily_revenue_series(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str | None = None,
    zone=None,
) -> list[dict]:
    """Gross/net revenue, refunds and order counts per MERCHANT day (gap M10).

    Days with no sales are returned as ZERO rows, not omitted: a 30-day
    chart over sparse data used to render a single point (the dashboard tour
    saw exactly one point, 2026-12-03) because the series only listed days
    that had a bucket. A chart with one point reads as broken; a flat line
    reads as no sales. The numbers are unchanged — only the empty days are
    made explicit. ``zone`` lets the overview route resolve the merchant zone
    once and share it with the summary instead of each reader re-querying
    the tenant row.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from app.modules.analytics import service as analytics_service

    since, until = bind_window(since, until)
    if since >= until:
        # An empty window is empty: the old sparse series returned [] here
        # (no bucket could exist), but the zero-fill loop below turns
        # ``since == until`` at a non-midnight instant into one zero row for
        # the day both edges sit in. Refuse before resolving the zone, so an
        # empty window costs no query at all.
        return []
    if zone is None:
        zone = await analytics_service.resolve_report_timezone(session, tenant_id, timezone)
    zone_name = str(zone)
    tz = ZoneInfo(zone_name)
    common = {"tenant_id": str(tenant_id), "since": since, "until": until, "tz": zone_name}

    gross = await analytics_service._sum_by_bucket(
        session,
        f"""
        SELECT date_trunc('day', money.at AT TIME ZONE CAST(:tz AS text)) AS day,
               COALESCE(SUM(money.amount), 0) AS value
          FROM (
                {_GROSS_MONEY_SQL}
               ) money
         GROUP BY 1
        """,
        common,
    )
    refunded = await analytics_service._sum_by_bucket(
        session,
        f"""
        SELECT date_trunc('day', money.at AT TIME ZONE CAST(:tz AS text)) AS day,
               COALESCE(SUM(money.amount), 0) AS value
          FROM ({_REFUNDED_MONEY_SQL}
               ) money
         GROUP BY 1
        """,
        common,
    )
    counts = await analytics_service._count_by_bucket(
        session,
        f"""
        SELECT date_trunc('day', placed_at AT TIME ZONE CAST(:tz AS text)) AS day,
               COUNT(*) AS value
          FROM orders
         WHERE tenant_id = :tenant_id
           AND status NOT IN {_UNPLACED_ORDER_STATUSES}
           AND deleted_at IS NULL
           AND placed_at >= :since
           AND placed_at < :until
         GROUP BY 1
        """,
        common,
    )

    # Every merchant day the window touches gets a row. The window edges are
    # instants, so a window ending exactly at merchant midnight excludes that
    # final day; anything else includes the partial day it lands in.
    first_day = since.astimezone(tz).date()
    last_day = until.astimezone(tz).date()
    until_local = until.astimezone(tz)
    if (
        until_local.hour == 0
        and until_local.minute == 0
        and until_local.second == 0
        and until_local.microsecond == 0
    ):
        last_day = last_day - timedelta(days=1)
    series: list[dict] = []
    day = first_day
    while day <= last_day:
        day_gross = gross.get(day, ZERO)
        day_refunded = refunded.get(day, ZERO)
        day_count = counts.get(day, 0)
        net, excess = net_of(day_gross, day_refunded)
        series.append(
            {
                "day": day.isoformat(),
                "gross_revenue": day_gross,
                "refunded_amount": day_refunded,
                "net_revenue": net,
                "refund_excess": excess,
                "orders_count": day_count,
            }
        )
        day = day + timedelta(days=1)
    return series
