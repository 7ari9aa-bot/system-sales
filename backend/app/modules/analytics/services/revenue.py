"""Revenue, order counts, refunds, and daily series analytics readers."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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
                    SELECT o.grand_total AS amount
                      FROM pos_receipts r
                      JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
                     WHERE r.tenant_id = :tenant_id
                       AND r.kind = 'sale'
                       AND o.status <> 'cancelled'
                       AND o.deleted_at IS NULL
                       AND r.issued_at >= :since
                       AND r.issued_at < :until
                    UNION ALL
                    SELECT p.amount AS amount
                      FROM order_payments p
                     WHERE p.tenant_id = :tenant_id
                       AND p.status IN {_GROSS_PAYMENT_STATUSES}
                       AND p.paid_at >= :since
                       AND p.paid_at < :until
                       AND NOT EXISTS (
                           SELECT 1 FROM pos_receipts pr
                            WHERE pr.tenant_id = p.tenant_id
                              AND pr.order_id = p.order_id
                              AND pr.kind = 'sale'
                       )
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
    """§55: revenue minus refunded_amount in the same window, floored at zero."""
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
    the original line price minus that line's share of the order discount) and never
    appears in ``refunds``; reading that table alone under-counted returns the same way
    it under-counted sales (1,341.47 against the till's 4,007.43). Each side excludes
    what the other already counted, so a return is counted exactly once.
    """
    since, until = bind_window(since, until)
    result = await session.execute(
        text(
            f"""
            SELECT COALESCE(SUM(amount), 0)
              FROM (
                    SELECT rl.refund_total AS amount
                      FROM pos_return_lines rl
                      JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                     WHERE rl.tenant_id = :tenant_id
                       AND r.kind = 'return'
                       AND r.issued_at >= :since
                       AND r.issued_at < :until
                    UNION ALL
                    SELECT f.amount AS amount
                      FROM refunds f
                      JOIN order_payments p ON p.id = f.payment_id AND p.tenant_id = f.tenant_id
                     WHERE f.tenant_id = :tenant_id
                       AND f.status IN {_REFUND_STATUSES}
                       AND COALESCE(f.processed_at, f.created_at) >= :since
                       AND COALESCE(f.processed_at, f.created_at) < :until
                       -- An order that was SOLD at the till is counted entirely by the
                       -- till: its return lines already carry the money that came back,
                       -- and the refund row the till writes for a card reversal hangs
                       -- off the ORIGINAL sale's payment while the return receipt has an
                       -- order of its own. Guarding on the return receipt therefore missed
                       -- it and counted 5,198.91 against the till's 4,007.43 (measured live);
                       -- guarding on the sale receipt counts each order from one source.
                       AND NOT EXISTS (
                           SELECT 1 FROM pos_receipts pr
                            WHERE pr.tenant_id = p.tenant_id
                              AND pr.order_id = p.order_id
                              AND pr.kind = 'sale'
                       )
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


async def revenue_summary(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str | None = None,
) -> dict:
    """Every money figure for one window, each labelled with its own family."""
    from app.modules.analytics import service as analytics_service

    since, until = bind_window(since, until)
    gross = await analytics_service.revenue(session, tenant_id, since=since, until=until)
    refunded = await analytics_service.refunded_amount(session, tenant_id, since=since, until=until)
    net, excess = net_of(gross, refunded)
    count = await analytics_service.orders_count(session, tenant_id, since=since, until=until)
    zone = await analytics_service.resolve_report_timezone(session, tenant_id, timezone)
    return {
        "currency": await analytics_service.resolve_tenant_currency(session, tenant_id),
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
) -> list[dict]:
    """Gross/net revenue, refunds and order counts per MERCHANT day (gap M10)."""
    from app.modules.analytics import service as analytics_service

    since, until = bind_window(since, until)
    zone = str(await analytics_service.resolve_report_timezone(session, tenant_id, timezone))
    common = {"tenant_id": str(tenant_id), "since": since, "until": until, "tz": zone}

    gross = await analytics_service._sum_by_bucket(
        session,
        f"""
        SELECT date_trunc('day', money.at AT TIME ZONE CAST(:tz AS text)) AS day,
               COALESCE(SUM(money.amount), 0) AS value
          FROM (
                SELECT r.issued_at AS at, o.grand_total AS amount
                  FROM pos_receipts r
                  JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
                 WHERE r.tenant_id = :tenant_id
                   AND r.kind = 'sale'
                   AND o.status <> 'cancelled'
                   AND o.deleted_at IS NULL
                   AND r.issued_at >= :since
                   AND r.issued_at < :until
                UNION ALL
                SELECT p.paid_at AS at, p.amount AS amount
                  FROM order_payments p
                 WHERE p.tenant_id = :tenant_id
                   AND p.status IN {_GROSS_PAYMENT_STATUSES}
                   AND p.paid_at >= :since
                   AND p.paid_at < :until
                   AND NOT EXISTS (
                       SELECT 1 FROM pos_receipts pr
                        WHERE pr.tenant_id = p.tenant_id
                          AND pr.order_id = p.order_id
                          AND pr.kind = 'sale'
                   )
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
          FROM (
                SELECT r.issued_at AS at, rl.refund_total AS amount
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id
                   AND r.kind = 'return'
                   AND r.issued_at >= :since
                   AND r.issued_at < :until
                UNION ALL
                SELECT COALESCE(f.processed_at, f.created_at) AS at, f.amount AS amount
                  FROM refunds f
                  JOIN order_payments p ON p.id = f.payment_id AND p.tenant_id = f.tenant_id
                 WHERE f.tenant_id = :tenant_id
                   AND f.status IN {_REFUND_STATUSES}
                   AND COALESCE(f.processed_at, f.created_at) >= :since
                   AND COALESCE(f.processed_at, f.created_at) < :until
                   AND NOT EXISTS (
                       SELECT 1 FROM pos_receipts pr
                        WHERE pr.tenant_id = p.tenant_id
                          AND pr.order_id = p.order_id
                          AND pr.kind = 'return'
                   )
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
           AND placed_at >= :since
           AND placed_at < :until
         GROUP BY 1
        """,
        common,
    )

    series: list[dict] = []
    for day in sorted(set(gross) | set(refunded) | set(counts)):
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
    return series
