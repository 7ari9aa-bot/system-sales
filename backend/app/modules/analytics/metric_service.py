"""Metric service — the single source every analytics surface calls.

Cards API and assistant metric tools both land here; tenant_id always
comes from the authenticated session server-side, never from a model
or a request body. Every result is the honesty envelope:

    {metric_id, status: ok|insufficient_data|unavailable, value, n,
     coverage, period, definition_ar, freshness, warnings, rows}

``value`` is None whenever the data cannot support the number — the
envelope says why in plain Arabic instead of inventing a figure.
Money is returned as strings (Decimal-exact), counts as ints, pct as
strings with one decimal.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import registry
from app.modules.analytics.services._common import _REFUND_STATUSES
from app.modules.analytics.services.revenue import daily_revenue_series, revenue_summary

_CENT = Decimal("0.01")
_TENTH = Decimal("0.1")
ZERO = Decimal("0")
COST_COVERAGE_GATE = Decimal("0.80")
POP_MIN_BASE_ORDERS = 20

# Item-level sales basis, identical to the profit report's: non-cancelled,
# non-draft, non-deleted orders by placed_at. One basis, stated in registry.
_SALE_ORDER = """
    o.tenant_id = :tenant_id AND o.status NOT IN ('cancelled', 'draft')
    AND o.deleted_at IS NULL AND o.placed_at >= :since AND o.placed_at < :until
"""
_SIZE_SQL = """COALESCE(v.option_values->>'المقاس', v.option_values->>'مقاس',
    v.option_values->>'size', v.option_values->>'Size', v.option_values->>'SIZE')"""
_COLOUR_SQL = """COALESCE(v.option_values->>'اللون', v.option_values->>'لون',
    v.option_values->>'color', v.option_values->>'colour', v.option_values->>'Color',
    v.option_values->>'Colour', v.option_values->>'COLOR', v.option_values->>'COLOUR')"""


def _money(value: Any) -> str:
    return str(Decimal(str(value or 0)).quantize(_CENT, rounding=ROUND_HALF_UP))


def _pct(numerator: Any, denominator: Any) -> str | None:
    den = Decimal(str(denominator or 0))
    if den == 0:
        return None
    return str((Decimal(str(numerator or 0)) * 100 / den).quantize(_TENTH, ROUND_HALF_UP))


def envelope(
    metric_id: str,
    *,
    since: datetime,
    until: datetime,
    value: Any = None,
    n: int = 0,
    coverage: str | None = None,
    rows: list[dict] | None = None,
    warnings: list[str] | None = None,
    status: str | None = None,
    extra: dict | None = None,
) -> dict:
    spec = registry.get_spec(metric_id)
    if status is None:
        status = "ok" if value is not None or rows else "insufficient_data"
    out = {
        "metric_id": metric_id,
        "name_ar": spec.name_ar,
        "definition_ar": spec.definition_ar,
        "definition_en": registry.DEFINITION_EN.get(metric_id, ""),
        "basis_ar": registry.BASIS_AR.get(metric_id, ""),
        "basis_en": registry.BASIS_EN.get(metric_id, ""),
        "basis_label": registry.BASIS_AR.get(metric_id, ""),
        "unit": spec.unit,
        "status": status,
        "value": value,
        "n": n,
        "coverage": coverage,
        "period": {"since": since.isoformat(), "until": until.isoformat()},
        "freshness": {"tier": spec.freshness, "as_of": datetime.now(UTC).isoformat()},
        "warnings": list(spec.warnings) + list(warnings or []),
        "rows": rows or [],
        "registry_version": registry.REGISTRY_VERSION,
    }
    if extra:
        out.update(extra)
    return out


def unavailable_envelope(
    metric_id: str, since: datetime, until: datetime, *, reason_ar: str = ""
) -> dict:
    """The honest unavailable envelope: same shape, no invented number.

    Used for registered-unavailable metrics and for a metric job that
    timed out / failed inside the cards fan-out, so the page renders
    that one card as unavailable instead of failing whole.
    """
    spec = registry.get_spec(metric_id)
    return envelope(
        metric_id,
        since=since,
        until=until,
        status="unavailable",
        warnings=[reason_ar or spec.unavailable_reason_ar or "المقياس ده مش متاح لسه."],
    )


def _unavailable(metric_id: str, since: datetime, until: datetime) -> dict:
    return unavailable_envelope(metric_id, since, until)


async def _rows(session: AsyncSession, sql: str, params: dict) -> list[dict]:
    result = await session.execute(text(sql), params)
    return [dict(row) for row in result.mappings().all()]


def _params(tenant_id: uuid.UUID, since: datetime, until: datetime, **extra: Any) -> dict:
    return {"tenant_id": str(tenant_id), "since": since, "until": until, **extra}


async def sales_summary(
    session: AsyncSession, tenant_id: uuid.UUID, *, since: datetime, until: datetime
) -> dict:
    """Net/gross/refunds/orders/AOV/UPT/units for one window, one envelope each."""
    summary = await revenue_summary(session, tenant_id, since=since, until=until)
    # Units + discounts in one statement (discount is per-order, so it is a
    # scalar subquery over orders, never summed across the item join). The
    # discount rides the net_sales envelope as a memo line: gross is already
    # after discount, so the card breakdown states it, never re-subtracts it.
    units_rows = await _rows(
        session,
        f"""SELECT
              (SELECT COALESCE(SUM(i.quantity), 0)
                 FROM order_items i JOIN orders o ON o.id = i.order_id
                WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}) AS units,
              (SELECT COALESCE(SUM(o.discount_total), 0)
                 FROM orders o
                WHERE {_SALE_ORDER}) AS discounts""",
        _params(tenant_id, since, until),
    )
    units = int(units_rows[0]["units"] or 0)
    discounts = Decimal(str(units_rows[0]["discounts"] or 0))
    orders = int(summary.get("orders_count") or summary.get("orders") or 0)
    gross = Decimal(str(summary.get("gross_revenue") or summary.get("gross") or 0))
    net = Decimal(str(summary.get("net_revenue") or summary.get("net") or 0))
    refunded = Decimal(str(summary.get("refunded_amount") or summary.get("refunded") or 0))
    small = orders < 10
    return {
        "net_sales": envelope(
            "net_sales",
            since=since,
            until=until,
            value=_money(net),
            n=orders,
            extra={
                "gross": _money(gross),
                "refunded": _money(refunded),
                "discounts": _money(discounts),
                "currency": summary.get("currency"),
            },
        ),
        "orders_count": envelope("orders_count", since=since, until=until, value=orders, n=orders),
        "aov": envelope(
            "aov",
            since=since,
            until=until,
            # Dashboard basis: net sales / orders. The gross figure rides
            # labelled, never as the headline under the same name.
            value=_money(net / orders) if orders else None,
            extra={"gross_aov": _money(gross / orders) if orders else None},
            n=orders,
            # Small-n is a caveat, not a refusal: the average of real
            # invoices is a real number; hiding it reads as "no data".
            status="ok" if orders else "insufficient_data",
            warnings=["عدد الطلبات قليل، فالمتوسط تقريبي."] if small else [],
        ),
        "upt": envelope(
            "upt",
            since=since,
            until=until,
            value=str((Decimal(units) / orders).quantize(_CENT, ROUND_HALF_UP)) if orders else None,
            n=orders,
            status="ok" if orders else "insufficient_data",
            warnings=["عدد الطلبات قليل، فالمتوسط تقريبي."] if small else [],
            extra={"units": units},
        ),
    }


async def recent_orders(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    limit: int = 20,
) -> list[dict]:
    """The underlying orders of the window, newest first (detail pages).

    Same sale-order basis as the item metrics (non-cancelled, non-draft,
    placed_at in window) so the list under a headline is the list the
    headline counts. ``total`` is the order's grand total before returns —
    the bridge on the detail page states that basis; returns are their own
    line, never silently netted per row.
    """
    rows = await _rows(
        session,
        f"""SELECT o.number, o.placed_at, o.channel, o.grand_total AS total,
                   COALESCE(SUM(i.quantity), 0) AS units
              FROM orders o
              LEFT JOIN order_items i
                ON i.order_id = o.id AND i.tenant_id = o.tenant_id
             WHERE {_SALE_ORDER}
             GROUP BY o.id, o.number, o.placed_at, o.channel, o.grand_total
             ORDER BY o.placed_at DESC
             LIMIT :limit""",
        _params(tenant_id, since, until, limit=limit),
    )
    return [
        {
            "number": r["number"],
            "placed_at": r["placed_at"].isoformat() if r["placed_at"] else None,
            "channel": r["channel"],
            "units": int(r["units"] or 0),
            "total": _money(r["total"]),
        }
        for r in rows
    ]


async def net_sales_trend(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str | None = None,
) -> dict:
    series = await daily_revenue_series(
        session, tenant_id, since=since, until=until, timezone=timezone
    )
    rows = [
        {
            "date": str(r.get("date") or r.get("day")),
            "net": _money(r.get("net") or r.get("net_revenue")),
            "gross": _money(r.get("gross") or r.get("gross_revenue")),
            "refunded": _money(r.get("refunded") or r.get("refunded_amount")),
            "orders": int(r.get("orders_count") or r.get("orders") or 0),
        }
        for r in series
    ]
    total = sum(Decimal(r["net"]) for r in rows)
    return envelope(
        "net_sales_trend", since=since, until=until, value=_money(total), n=len(rows), rows=rows
    )


def _gated_delta(
    current: Any,
    previous: Any,
    *,
    current_orders: int,
    previous_orders: int,
    unit: str,
) -> dict:
    """One comparison delta under the period_over_period gate.

    The detail pages used to divide current by previous in the browser
    behind a 10-order gate while the overview quoted this owner's
    20-order gate, so the same window showed a percentage on one page
    and withheld it on the other. Every surface now renders this
    verdict as-is: ``delta_pct`` is null under the gate (or on a
    non-positive base, where a percentage inverts meaning), the
    absolute difference still shows, and ``gated`` says why.
    """
    cur = None if current is None else Decimal(str(current))
    prev = None if previous is None else Decimal(str(previous))
    gated = min(current_orders, previous_orders) < POP_MIN_BASE_ORDERS
    if cur is None or prev is None:
        return {
            "delta_pct": None,
            "delta_abs": None,
            "gated": gated,
            "min_orders": POP_MIN_BASE_ORDERS,
            "current_orders": current_orders,
            "previous_orders": previous_orders,
        }
    diff = cur - prev
    pct = None
    if not gated and unit != "pct" and prev > 0:
        pct = _pct(diff, prev)
    return {
        "delta_pct": pct,
        "delta_abs": _money(diff) if unit == "money" else str(diff.quantize(_TENTH)),
        "gated": gated,
        "min_orders": POP_MIN_BASE_ORDERS,
        "current_orders": current_orders,
        "previous_orders": previous_orders,
    }


def comparison_deltas(cards: dict, previous: dict) -> dict:
    """Server-owned deltas for every KPI the detail pages compare.

    Assembled from the same envelopes the cards payload already carries
    (current + comparison window), gated by the one rule in
    :func:`_gated_delta`. The browser renders these numbers; it never
    re-derives a percentage from ``previous`` itself.
    """
    # An unavailable orders envelope carries value=None; coercing it to
    # 0 invented a delta (-90 against a real previous window, +0 when
    # both were unavailable). The orders delta propagates None like
    # every other KPI; only the gate counts fall back to 0, which
    # withholds percentages without inventing a difference.
    current_orders_raw = (cards.get("orders_count") or {}).get("value")
    previous_orders_raw = (previous.get("orders_count") or {}).get("value")
    gate = {
        "current_orders": int(current_orders_raw or 0),
        "previous_orders": int(previous_orders_raw or 0),
    }
    return {
        "net_sales": _gated_delta(
            (cards.get("net_sales") or {}).get("value"),
            (previous.get("net_sales") or {}).get("value"),
            unit="money",
            **gate,
        ),
        "gross_profit": _gated_delta(
            (cards.get("gross_margin") or {}).get("gross_profit"),
            (previous.get("gross_margin") or {}).get("gross_profit"),
            unit="money",
            **gate,
        ),
        "orders_count": _gated_delta(current_orders_raw, previous_orders_raw, unit="count", **gate),
        "return_rate": _gated_delta(
            (cards.get("return_rate") or {}).get("value"),
            (previous.get("return_rate") or {}).get("value"),
            unit="pct",
            **gate,
        ),
    }


async def period_over_period(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    prev_since: datetime | None = None,
    prev_until: datetime | None = None,
) -> dict:
    # Default comparison is the equal-length window before; the pages pass
    # their stated comparison (today = same weekday last week, same hour)
    # so the headline delta and the KPI strip never disagree.
    length = until - since
    prev_since = prev_since or since - length
    prev_until = prev_until or since
    current = await sales_summary(session, tenant_id, since=since, until=until)
    previous = await sales_summary(session, tenant_id, since=prev_since, until=prev_until)
    cur = Decimal(current["net_sales"]["value"])
    prev = Decimal(previous["net_sales"]["value"])
    base_orders = previous["orders_count"]["value"]
    current_orders = current["orders_count"]["value"]
    # A % needs BOTH periods at min-n and a positive base: with net no
    # longer floored, a negative base would invert the sign of the change
    # (going from -100 to +50 is not "-150%"), and a tiny current period
    # against a big base is noise dressed as a trend.
    gate = {"current_orders": current_orders, "previous_orders": base_orders}
    pct = _gated_delta(cur, prev, unit="money", **gate)["delta_pct"]
    # The orders delta rides the same gate: the dashboard used to compute
    # both percentages in the browser with no minimum-n at all, so a
    # two-order week read as a trend there while this envelope refused.
    orders_pct = _gated_delta(current_orders, base_orders, unit="count", **gate)["delta_pct"]
    warnings = []
    if pct is None:
        warnings.append(
            "النسبة مش معروضة لإن طلبات واحدة من الفترتين أقل من ٢٠ أو صافي "
            "الفترة اللي فاتت مش موجب، والفرق بس هو اللي يتشاف."
        )
    if min(current_orders, base_orders) < POP_MIN_BASE_ORDERS:
        # Sparse comparison honesty, in the envelope the model and the
        # chart both read: two orders against none is a description of
        # the two periods, not evidence sales are rising or falling.
        warnings.append(
            f"عدد الطلبات قليل (الفترة دي {current_orders} واللي قبلها {base_orders})، "
            "فالمقارنة دي ما تقولش اتجاه ثابت — هي أرقام الفترتين بس، "
            "مش حكم إن المبيعات طالعة أو نازلة."
        )
    return envelope(
        "period_over_period",
        since=since,
        until=until,
        value=pct,
        n=current_orders,
        warnings=warnings,
        status="ok" if current_orders or base_orders else "insufficient_data",
        extra={
            "current_net": _money(cur),
            "previous_net": _money(prev),
            "delta": _money(cur - prev),
            "current_orders": current_orders,
            "previous_orders": base_orders,
            "orders_delta_pct": orders_pct,
            "previous_period": {"since": prev_since.isoformat(), "until": prev_until.isoformat()},
        },
    )


_ITEM_SALES_CTE = f"""
    WITH item_sales AS (
        SELECT i.variant_id, v.product_id, p.title AS product_title,
               p.category_id, c.name AS category_name, v.title AS variant_title,
               {_SIZE_SQL} AS size, {_COLOUR_SQL} AS colour,
               SUM(i.quantity) AS units, SUM(i.total - i.tax_included) AS net_revenue
          FROM order_items i
          JOIN orders o ON o.id = i.order_id
          JOIN product_variants v ON v.id = i.variant_id AND v.tenant_id = i.tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = i.tenant_id
          LEFT JOIN categories c ON c.id = p.category_id AND c.tenant_id = i.tenant_id
         WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
         GROUP BY i.variant_id, v.product_id, p.title, p.category_id, c.name,
                  v.title, size, colour
    ),
    web_refunds AS (
        -- Money given back outside the till (same guard as the revenue
        -- readers: a till-sold order's card reversal is already counted by
        -- its return lines, never twice).
        SELECT p.order_id, SUM(f.amount) AS refund
          FROM refunds f
          JOIN order_payments p ON p.id = f.payment_id AND p.tenant_id = f.tenant_id
         WHERE f.tenant_id = :tenant_id AND f.status IN {_REFUND_STATUSES}
         AND COALESCE(f.external_reference, '') NOT LIKE 'exchange_credit:%'
           AND COALESCE(f.processed_at, f.created_at) >= :since
           AND COALESCE(f.processed_at, f.created_at) < :until
           AND NOT EXISTS (
               SELECT 1 FROM pos_receipts pr
                WHERE pr.tenant_id = p.tenant_id AND pr.order_id = p.order_id
                  AND pr.kind = 'sale')
         GROUP BY p.order_id
    ),
    item_returns AS (
        -- Till returns price their own lines. A web refund carries no
        -- variant lines, so its amount is allocated across the order's
        -- items by item value — the only honest split the data supports,
        -- and the total still equals the refunded money exactly.
        SELECT variant_id, SUM(refund) AS refund FROM (
            SELECT rl.variant_id,
                   rl.refund_total * COALESCE(ot.ex_tax_ratio, 1) AS refund
              FROM pos_return_lines rl
              JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
              LEFT JOIN (
                  SELECT order_id, variant_id,
                         SUM(total - tax_included) / NULLIF(SUM(total), 0) AS ex_tax_ratio
                    FROM order_items WHERE tenant_id = :tenant_id
                   GROUP BY order_id, variant_id
              ) ot ON ot.order_id = rl.order_id AND ot.variant_id = rl.variant_id
             WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
               AND r.issued_at >= :since AND r.issued_at < :until
            UNION ALL
            SELECT i.variant_id,
                   -- Ex-VAT share of the refund: the refund money includes
                   -- the tax (and any shipping) inside grand_total, so the
                   -- item-revenue deduction is refund x ex-VAT item value /
                   -- grand_total. A full refund then deducts exactly the
                   -- ex-VAT item total, matching the sales side.
                   wr.refund * (i.total - i.tax_included)
                       / NULLIF(o.grand_total, 0) AS refund
              FROM web_refunds wr
              JOIN orders o ON o.id = wr.order_id AND o.tenant_id = :tenant_id
              JOIN order_items i
                ON i.order_id = wr.order_id AND i.tenant_id = :tenant_id
        ) allocated GROUP BY variant_id
    ),
    returned_cost AS (
        -- Goods that physically came back restock through a `return`
        -- movement (till and web alike; writeoff/supplier conditions never
        -- restock, so their cost stays a real loss). Crediting that cost
        -- back is what makes the margin truly after returns: without it a
        -- returned piece cut profit by the refund AND its cost.
        SELECT m.variant_id,
               SUM((CASE WHEN m.reason = 'return' THEN m.quantity
                         ELSE -m.quantity END)
                   * COALESCE(vc.avg_cost, 0)) AS credit
          FROM inventory_movements m
          LEFT JOIN variant_costs vc
            ON vc.tenant_id = m.tenant_id AND vc.variant_id = m.variant_id
         WHERE m.tenant_id = :tenant_id
           AND ((m.reason = 'return' AND m.direction = 'in')
                OR (m.reason = 'return_reversal' AND m.direction = 'out'))
           AND m.created_at >= :since AND m.created_at < :until
         GROUP BY m.variant_id
    ),
    item_keys AS (
        -- Every variant that sold, came back, or restocked in the window.
        -- Reading from item_sales alone dropped a variant whose only
        -- activity was a return of an earlier sale: its refund vanished
        -- from product revenue and margin (review2).
        SELECT variant_id FROM item_sales
        UNION SELECT variant_id FROM item_returns
        UNION SELECT variant_id FROM returned_cost
    ),
    item_cost AS (
        SELECT m.variant_id,
               SUM(COALESCE(m.cost_value, vc.avg_cost * m.quantity, 0))
                 - COALESCE(MAX(rc.credit), 0) AS cost,
               SUM(CASE WHEN m.cost_value IS NULL AND vc.avg_cost IS NULL
                        THEN m.quantity ELSE 0 END) AS units_without_cost,
               SUM(CASE WHEN m.cost_value IS NULL AND vc.avg_cost IS NOT NULL
                        THEN m.quantity ELSE 0 END) AS units_cost_estimated
          FROM inventory_movements m
          JOIN orders o ON o.id = m.reference_id AND o.tenant_id = m.tenant_id
          LEFT JOIN variant_costs vc
            ON vc.tenant_id = m.tenant_id AND vc.variant_id = m.variant_id
          LEFT JOIN returned_cost rc ON rc.variant_id = m.variant_id
         WHERE m.tenant_id = :tenant_id AND m.reason = 'sale' AND m.direction = 'out'
           AND m.reference_type = 'order' AND {_SALE_ORDER}
         GROUP BY m.variant_id
    )
"""


async def top_products(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    limit: int = 10,
) -> dict:
    """Two lists, never merged: best sellers and most profitable."""
    rows = await _rows(
        session,
        _ITEM_SALES_CTE
        + """
        SELECT v.product_id, p.title AS product_title, c.name AS category_name,
               COALESCE(SUM(s.units), 0) AS units,
               COALESCE(SUM(s.net_revenue), 0) - COALESCE(SUM(t.refund), 0) AS net_revenue,
               SUM(CASE WHEN k.variant_id IS NOT NULL THEN COALESCE(k.cost, 0)
                        ELSE -COALESCE(rc.credit, 0) END) AS cost,
               SUM(COALESCE(k.units_without_cost, 0)) AS units_without_cost,
               SUM(COALESCE(k.units_cost_estimated, 0)) AS units_cost_estimated
          FROM item_keys keys
          JOIN product_variants v ON v.id = keys.variant_id AND v.tenant_id = :tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = :tenant_id
          LEFT JOIN categories c ON c.id = p.category_id AND c.tenant_id = :tenant_id
          LEFT JOIN item_sales s ON s.variant_id = keys.variant_id
          LEFT JOIN item_cost k ON k.variant_id = keys.variant_id
          LEFT JOIN item_returns t ON t.variant_id = keys.variant_id
          LEFT JOIN returned_cost rc ON rc.variant_id = keys.variant_id
         GROUP BY v.product_id, p.title, c.name
        """,
        _params(tenant_id, since, until),
    )
    total_units = sum(int(r["units"] or 0) for r in rows)
    uncosted = sum(int(r["units_without_cost"] or 0) for r in rows)
    estimated = sum(int(r["units_cost_estimated"] or 0) for r in rows)
    coverage = _pct(total_units - uncosted, total_units)

    def shape(r: dict) -> dict:
        profit = Decimal(str(r["net_revenue"] or 0)) - Decimal(str(r["cost"] or 0))
        return {
            "product_id": str(r["product_id"]),
            "title": r["product_title"],
            "category": r["category_name"],
            "units": int(r["units"] or 0),
            "net_revenue": _money(r["net_revenue"]),
            "gross_profit": _money(profit),
            "units_without_cost": int(r["units_without_cost"] or 0),
            "units_cost_estimated": int(r["units_cost_estimated"] or 0),
        }

    shaped = [shape(r) for r in rows]
    best = sorted(
        [r for r in shaped if r["units"] > 0],
        key=lambda r: (-r["units"], -Decimal(r["net_revenue"])),
    )[:limit]
    # Profit ranking uses the same cost-coverage gate as the margin: a
    # product with half its units uncosted had its profit flattered by
    # the missing cost and could top the list on invented margin.
    profitable = sorted(
        [
            r
            for r in shaped
            if r["units"] > 0
            and Decimal(r["units"] - r["units_without_cost"]) / Decimal(r["units"])
            >= COST_COVERAGE_GATE
        ],
        key=lambda r: -Decimal(r["gross_profit"]),
    )[:limit]
    return {
        "best_sellers": envelope(
            "best_sellers",
            since=since,
            until=until,
            value=best[0]["units"] if best else None,
            n=total_units,
            rows=best,
        ),
        "most_profitable": envelope(
            "most_profitable",
            since=since,
            until=until,
            value=profitable[0]["gross_profit"] if profitable else None,
            n=total_units,
            coverage=coverage,
            rows=profitable,
            warnings=(["الربح محسوب بس للمنتجات اللي تكلفتها مسجلة."] if uncosted else [])
            + (
                [f"تكلفة {estimated} قطعة مقدّرة من متوسط التكلفة الحالي، مش مسجلة وقت البيع."]
                if estimated
                else []
            ),
            extra={"units_cost_estimated": estimated},
        ),
    }


async def gross_margin(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    group_by: str = "category",
) -> dict:
    if group_by not in ("category", "product"):
        raise ValueError("group_by must be category or product")
    key = "c.name" if group_by == "category" else "p.title"
    rows = await _rows(
        session,
        _ITEM_SALES_CTE
        + f"""
        SELECT {key} AS label, COALESCE(SUM(s.units), 0) AS units,
               COALESCE(SUM(s.net_revenue), 0) - COALESCE(SUM(t.refund), 0) AS net_revenue,
               SUM(CASE WHEN k.variant_id IS NOT NULL THEN COALESCE(k.cost, 0)
                        ELSE -COALESCE(rc.credit, 0) END) AS cost,
               SUM(COALESCE(k.units_without_cost, 0)) AS units_without_cost,
               SUM(COALESCE(k.units_cost_estimated, 0)) AS units_cost_estimated
          FROM item_keys keys
          JOIN product_variants v ON v.id = keys.variant_id AND v.tenant_id = :tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = :tenant_id
          LEFT JOIN categories c ON c.id = p.category_id AND c.tenant_id = :tenant_id
          LEFT JOIN item_sales s ON s.variant_id = keys.variant_id
          LEFT JOIN item_cost k ON k.variant_id = keys.variant_id
          LEFT JOIN item_returns t ON t.variant_id = keys.variant_id
          LEFT JOIN returned_cost rc ON rc.variant_id = keys.variant_id
         GROUP BY label ORDER BY net_revenue DESC
        """,
        _params(tenant_id, since, until),
    )
    total_units = sum(int(r["units"] or 0) for r in rows)
    uncosted = sum(int(r["units_without_cost"] or 0) for r in rows)
    estimated = sum(int(r["units_cost_estimated"] or 0) for r in rows)
    coverage = _pct(total_units - uncosted, total_units)
    revenue = sum(Decimal(str(r["net_revenue"] or 0)) for r in rows)
    cost = sum(Decimal(str(r["cost"] or 0)) for r in rows)
    # A margin % on zero/negative net item revenue (returns of earlier
    # sales exceeding this window's sales) is arithmetic noise, not a
    # margin: refuse the % and state the money instead.
    gated = (
        total_units == 0
        or revenue <= 0
        or Decimal(total_units - uncosted) / Decimal(total_units) < COST_COVERAGE_GATE
    )
    shaped = []
    for r in rows:
        rev, cst = Decimal(str(r["net_revenue"] or 0)), Decimal(str(r["cost"] or 0))
        units, unc = int(r["units"] or 0), int(r["units_without_cost"] or 0)
        row_gated = (
            units == 0 or rev <= 0 or Decimal(units - unc) / Decimal(units) < COST_COVERAGE_GATE
        )
        shaped.append(
            {
                "label": r["label"],
                "units": units,
                "net_revenue": _money(rev),
                "gross_profit": None if row_gated else _money(rev - cst),
                "margin_pct": None if row_gated else _pct(rev - cst, rev),
                "units_without_cost": unc,
                "units_cost_estimated": int(r["units_cost_estimated"] or 0),
            }
        )
    return envelope(
        "gross_margin",
        since=since,
        until=until,
        value=None if gated else _pct(revenue - cost, revenue),
        n=total_units,
        coverage=coverage,
        rows=shaped,
        status="insufficient_data" if gated else "ok",
        warnings=(
            (
                [
                    f"التكلفة مش مسجلة لـ {uncosted} قطعة من {total_units}، "
                    "فسجّل تكلفة منتجاتك عشان الهامش يتحسب بدقة."
                ]
                if gated and total_units and uncosted
                else (
                    ["المرتجعات في الفترة أكبر من قيمة البضاعة المباعة فيها، فالهامش مش بيتحسب."]
                    if gated and revenue <= 0 and rows
                    else (["القطع المباعة قليلة، فالهامش تقريبي."] if total_units < 10 else [])
                )
            )
            + (
                [f"تكلفة {estimated} قطعة مقدّرة من متوسط التكلفة الحالي، مش مسجلة وقت البيع."]
                if estimated
                else []
            )
        ),
        extra={
            "gross_profit": None if gated else _money(revenue - cost),
            "net_revenue": _money(revenue),
            "group_by": group_by,
            "units_cost_estimated": estimated,
        },
    )


async def variant_performance(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    product_id: uuid.UUID | None = None,
    limit: int = 200,
) -> dict:
    """Sell-through + size curve + colour split, pinned denominator.

    Totals and curves aggregate over EVERY variant in SQL; only the
    displayed rows are limited. The old read summed the LIMIT-200 slice,
    so a catalogue past 200 variants silently understated the headline
    and both curves (review2, same truncation class dead-stock fixed).
    """
    cte = f"""
        WITH sold AS (
            SELECT i.variant_id, SUM(i.quantity) AS units,
                   SUM(i.total - i.tax_included) AS net_revenue
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
             GROUP BY i.variant_id
        ),
        returned AS (
            -- Till return lines plus web restocks (return movements on
            -- orders never sold at the till), net of reversals. Till
            -- restocks are already in the return lines, never twice.
            SELECT variant_id, SUM(units) AS units FROM (
                SELECT rl.variant_id, rl.quantity AS units
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                   AND r.issued_at >= :since AND r.issued_at < :until
                UNION ALL
                SELECT m.variant_id,
                       CASE WHEN m.reason = 'return' THEN m.quantity
                            ELSE -m.quantity END AS units
                  FROM inventory_movements m
                 WHERE m.tenant_id = :tenant_id
                   AND ((m.reason = 'return' AND m.direction = 'in')
                        OR (m.reason = 'return_reversal' AND m.direction = 'out'))
                   AND m.created_at >= :since AND m.created_at < :until
                   AND NOT EXISTS (
                       SELECT 1 FROM pos_receipts pr
                        WHERE pr.tenant_id = m.tenant_id
                          AND pr.order_id = m.reference_id AND pr.kind = 'sale')
            ) all_returns GROUP BY variant_id
        ),
        stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        received AS (
            SELECT variant_id, SUM(quantity) AS units FROM goods_receipt_lines
             WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        perf AS (
            SELECT v.id AS variant_id, v.product_id, p.title AS product_title,
                   v.title AS variant_title, {_SIZE_SQL} AS size, {_COLOUR_SQL} AS colour,
                   COALESCE(s.units, 0) - COALESCE(rt.units, 0) AS units_sold,
                   COALESCE(s.net_revenue, 0) AS net_revenue,
                   COALESCE(st.on_hand, 0) AS on_hand,
                   COALESCE(rc.units, 0) AS units_received
              FROM product_variants v
              JOIN products p ON p.id = v.product_id AND p.tenant_id = v.tenant_id
              LEFT JOIN sold s ON s.variant_id = v.id
              LEFT JOIN returned rt ON rt.variant_id = v.id
              LEFT JOIN stock st ON st.variant_id = v.id
              LEFT JOIN received rc ON rc.variant_id = v.id
             WHERE v.tenant_id = :tenant_id
               AND (COALESCE(s.units, 0) > 0 OR COALESCE(st.on_hand, 0) > 0
                    OR COALESCE(rt.units, 0) > 0)
               AND (CAST(:product_id AS uuid) IS NULL
                    OR v.product_id = CAST(:product_id AS uuid))
        )
    """
    params = _params(tenant_id, since, until, product_id=str(product_id) if product_id else None)
    rows = await _rows(
        session,
        cte + "SELECT * FROM perf ORDER BY units_sold DESC LIMIT :limit",
        {**params, "limit": limit},
    )
    agg = await _rows(
        session,
        cte
        + """SELECT COALESCE(SUM(units_sold), 0) AS total_sold,
                    COALESCE(SUM(on_hand), 0) AS total_hand,
                    COUNT(*) AS total_variants
               FROM perf""",
        params,
    )
    # The unrecorded bucket travels as NULL, never as the literal
    # «غير مسجل»: a merchant can type that exact size/colour, and
    # labelling both buckets alike merged them in SQL output and let
    # the browser's Map overwrite one with the other. The page renders
    # the null bucket's name; the literal stays a real label.
    curve_rows = await _rows(
        session,
        cte
        + """SELECT 'size' AS kind, size AS label,
                    SUM(units_sold) AS units_sold, SUM(on_hand) AS on_hand
               FROM perf GROUP BY size
             UNION ALL
             SELECT 'colour', colour,
                    SUM(units_sold), SUM(on_hand)
               FROM perf GROUP BY colour""",
        params,
    )
    # Product and size x colour aggregates over EVERY variant, like the
    # curves: the pages used to re-aggregate the LIMIT-200 display rows
    # in the browser, so past 200 variants the per-product rate and the
    # matrix were silently partial (and a negative net sold rendered a
    # negative rate this owner refuses as null).
    product_rows = await _rows(
        session,
        cte
        + """SELECT product_id, product_title,
                    SUM(units_sold) AS units_sold, SUM(on_hand) AS on_hand
               FROM perf GROUP BY product_id, product_title""",
        params,
    )
    matrix_rows = await _rows(
        session,
        cte
        + """SELECT size, colour,
                    SUM(units_sold) AS units_sold, SUM(on_hand) AS on_hand
               FROM perf GROUP BY size, colour""",
        params,
    )

    def pct(sold: int, on_hand: int) -> str | None:
        # Returns of earlier sales can push a window's net sold below
        # zero; a negative sell-through % is not a rate. Counts still show.
        if sold < 0 or sold + on_hand <= 0:
            return None
        return _pct(sold, sold + on_hand)

    shaped = []
    for r in rows:
        sold, on_hand = int(r["units_sold"] or 0), int(r["on_hand"] or 0)
        shaped.append(
            {
                "variant_id": str(r["variant_id"]),
                "product_id": str(r["product_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "size": r["size"],
                "colour": r["colour"],
                "units_sold": sold,
                "on_hand": on_hand,
                "units_received": int(r["units_received"] or 0),
                "net_revenue": _money(r["net_revenue"]),
                "sell_through_pct": pct(sold, on_hand),
            }
        )

    def curve(kind: str) -> list[dict]:
        out = []
        for r in curve_rows:
            if r["kind"] != kind:
                continue
            sold, on_hand = int(r["units_sold"] or 0), int(r["on_hand"] or 0)
            out.append(
                {
                    "label": r["label"],
                    "units_sold": sold,
                    "on_hand": on_hand,
                    "sell_through_pct": pct(sold, on_hand),
                }
            )
        return sorted(out, key=lambda b: -b["units_sold"])

    def aggregate(r: dict) -> dict:
        sold, on_hand = int(r["units_sold"] or 0), int(r["on_hand"] or 0)
        return {
            "units_sold": sold,
            "on_hand": on_hand,
            "sell_through_pct": pct(sold, on_hand),
        }

    by_product = sorted(
        (
            {
                "product_id": str(r["product_id"]),
                "label": r["product_title"],
                **aggregate(r),
            }
            for r in product_rows
        ),
        key=lambda b: (
            b["sell_through_pct"] is None,
            -Decimal(b["sell_through_pct"] or 0),
            -b["units_sold"],
        ),
    )
    # Bounded like by_product: a catalogue with hundreds of typed
    # sizes x colours must not ship an unbounded matrix. The head by
    # units sold ships; the total and truncation are stated, never
    # silent.
    by_size_colour_all = sorted(
        ({"size": r["size"], "colour": r["colour"], **aggregate(r)} for r in matrix_rows),
        key=lambda c: -c["units_sold"],
    )
    by_size_colour = by_size_colour_all[:500]

    total_sold = int(agg[0]["total_sold"] or 0)
    total_hand = int(agg[0]["total_hand"] or 0)
    total_variants = int(agg[0]["total_variants"] or 0)
    warnings = (
        ["المرتجعات في الفترة أكبر من القطع المباعة فيها، فنسبة التصريف مش معروضة."]
        if total_sold < 0
        else []
    )
    return {
        "sell_through": envelope(
            "sell_through",
            since=since,
            until=until,
            value=pct(total_sold, total_hand),
            n=total_sold,
            rows=shaped,
            warnings=warnings,
            extra={
                "total_variants": total_variants,
                "rows_returned": len(shaped),
                "truncated": total_variants > len(shaped),
                "units_on_hand": total_hand,
                # Ranked by the owner's rate over every variant; the
                # page displays the head and states the total.
                "by_product": by_product[:50],
                "total_products": len(by_product),
                "by_product_truncated": len(by_product) > 50,
            },
        ),
        "size_curve": envelope(
            "size_curve",
            since=since,
            until=until,
            value=None,
            n=total_sold,
            status="ok" if total_variants else "insufficient_data",
            rows=[],
            warnings=warnings,
            extra={
                "by_size": curve("size"),
                "by_colour": curve("colour"),
                "by_size_colour": by_size_colour,
                "by_size_colour_total": len(by_size_colour_all),
                "by_size_colour_truncated": len(by_size_colour_all) > len(by_size_colour),
            },
        ),
    }


async def dead_stock(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    days: int = 60,
    limit: int = 50,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    # Ageing bands need the 30-59 band too; the headline/rows stay on the
    # registered >=days definition so the number never silently changes.
    band_cutoff = now - timedelta(days=30)
    base = """
        WITH stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand,
                   MIN(created_at) AS balance_since
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        last_sale AS (
            SELECT i.variant_id, MAX(o.placed_at) AS last_sold_at
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND o.status NOT IN ('cancelled', 'draft')
               AND o.deleted_at IS NULL
             GROUP BY i.variant_id
        ),
        first_stocked AS (
            -- When the variant first reached the shelf. A variant received
            -- yesterday that has not sold yet is NEW, not dead: ageing
            -- starts at max(last sale, first stocked), never at creation
            -- of the catalogue row alone (review2).
            SELECT variant_id, MIN(at) AS first_stocked_at FROM (
                SELECT m.variant_id, m.created_at AS at
                  FROM inventory_movements m
                 WHERE m.tenant_id = :tenant_id AND m.direction = 'in'
                   AND m.reason IN ('purchase', 'opening_stock', 'transfer_in')
                UNION ALL
                SELECT gl.variant_id, gl.created_at
                  FROM goods_receipt_lines gl
                  JOIN goods_receipts gr
                    ON gr.id = gl.goods_receipt_id AND gr.tenant_id = gl.tenant_id
                 WHERE gl.tenant_id = :tenant_id AND gr.status = 'posted'
            ) arrivals GROUP BY variant_id
        ),
        dead AS (
            SELECT st.variant_id, st.on_hand, vc.avg_cost, ls.last_sold_at,
                   fs.first_stocked_at,
                   COALESCE(GREATEST(ls.last_sold_at, fs.first_stocked_at),
                            st.balance_since) AS age_ref,
                   -- Bands partition by AGE first: a never-sold piece
                   -- stocked 40 days ago is in the 30-59 memo band, not
                   -- in the headline. Labelling it never_sold put it in
                   -- the detail bridge beside the >=60d total, so the
                   -- parts summed to MORE than the headline they explain.
                   CASE WHEN COALESCE(GREATEST(ls.last_sold_at, fs.first_stocked_at),
                                      st.balance_since) >= :headline_cutoff
                             THEN '30_59'
                        WHEN ls.last_sold_at IS NULL THEN 'never_sold'
                        WHEN COALESCE(GREATEST(ls.last_sold_at, fs.first_stocked_at),
                                      st.balance_since) >= :cutoff90 THEN '60_89'
                        ELSE '90_plus' END AS band
              FROM stock st
              LEFT JOIN variant_costs vc
                ON vc.tenant_id = :tenant_id AND vc.variant_id = st.variant_id
              LEFT JOIN last_sale ls ON ls.variant_id = st.variant_id
              LEFT JOIN first_stocked fs ON fs.variant_id = st.variant_id
             WHERE st.on_hand > 0
               AND COALESCE(GREATEST(ls.last_sold_at, fs.first_stocked_at),
                            st.balance_since) < :band_cutoff
        )
    """
    params = {
        "tenant_id": str(tenant_id),
        "band_cutoff": band_cutoff,
        "cutoff90": now - timedelta(days=90),
        "headline_cutoff": cutoff,
    }
    # Totals and bands aggregate over EVERY dead balance in SQL. The old
    # read capped at 500 rows and reported n from the 50 displayed rows,
    # so the footer and "+N balances" understated the real scale.
    agg = await _rows(
        session,
        base
        + """
        SELECT band, COUNT(*) AS balances, SUM(on_hand) AS units,
               SUM(on_hand * COALESCE(avg_cost, 0)) AS value_at_cost,
               SUM(CASE WHEN avg_cost IS NULL THEN on_hand ELSE 0 END) AS uncosted_units,
               SUM(CASE WHEN age_ref < :headline_cutoff
                        THEN on_hand ELSE 0 END) AS headline_units,
               SUM(CASE WHEN age_ref < :headline_cutoff
                        THEN on_hand * COALESCE(avg_cost, 0) ELSE 0 END) AS headline_value,
               SUM(CASE WHEN (age_ref < :headline_cutoff)
                         AND avg_cost IS NULL THEN on_hand ELSE 0 END)
                   AS headline_uncosted,
               SUM(CASE WHEN age_ref < :headline_cutoff
                        THEN 1 ELSE 0 END) AS headline_balances
          FROM dead GROUP BY band
        """,
        params,
    )
    bands = {
        "30_59": {"units": 0, "value_at_cost": ZERO},
        "60_89": {"units": 0, "value_at_cost": ZERO},
        "90_plus": {"units": 0, "value_at_cost": ZERO},
        "never_sold": {"units": 0, "value_at_cost": ZERO},
    }
    total_value, total_units, uncosted, total_balances = ZERO, 0, 0, 0
    for r in agg:
        bands[r["band"]]["units"] = int(r["units"] or 0)
        bands[r["band"]]["value_at_cost"] = Decimal(str(r["value_at_cost"] or 0))
        total_units += int(r["headline_units"] or 0)
        total_value += Decimal(str(r["headline_value"] or 0))
        uncosted += int(r["headline_uncosted"] or 0)
        total_balances += int(r["headline_balances"] or 0)
    rows = await _rows(
        session,
        base
        + """
        SELECT d.variant_id, p.title AS product_title, v.title AS variant_title,
               d.on_hand, d.avg_cost, d.last_sold_at, d.first_stocked_at, d.age_ref
          FROM dead d
          JOIN product_variants v ON v.id = d.variant_id AND v.tenant_id = :tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = :tenant_id
         WHERE d.age_ref < :headline_cutoff
         ORDER BY d.on_hand * COALESCE(d.avg_cost, 0) DESC LIMIT :limit
        """,
        {**params, "limit": limit},
    )
    shaped = []
    for r in rows:
        on_hand = int(r["on_hand"] or 0)
        value = Decimal(str(r["avg_cost"] or 0)) * on_hand
        last = r["last_sold_at"]
        shaped.append(
            {
                "variant_id": str(r["variant_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "on_hand": on_hand,
                "value_at_cost": _money(value) if r["avg_cost"] is not None else None,
                "last_sold_at": last.isoformat() if last else None,
                "first_stocked_at": (
                    r["first_stocked_at"].isoformat() if r["first_stocked_at"] else None
                ),
                "age_days": (now - r["age_ref"]).days if r["age_ref"] else None,
            }
        )
    return envelope(
        "dead_stock",
        since=cutoff,
        until=now,
        value=None if total_units > 0 and uncosted >= total_units else _money(total_value),
        n=total_units,
        rows=shaped,
        coverage=_pct(total_units - uncosted, total_units),
        warnings=(
            [f"{uncosted} قطعة راكدة تكلفتها مش مسجلة، فقيمتها مش في الإجمالي."] if uncosted else []
        ),
        extra={
            "days": days,
            "total_balances": total_balances,
            "rows_returned": len(shaped),
            "truncated": total_balances > len(shaped),
            "ageing_bands": [
                {"band": k, "units": v["units"], "value_at_cost": _money(v["value_at_cost"])}
                for k, v in bands.items()
            ],
        },
    )


async def weeks_of_supply(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    limit: int = 50,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=56)
    rows = await _rows(
        session,
        f"""
        WITH sold AS (
            SELECT i.variant_id, SUM(i.quantity) AS units
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
             GROUP BY i.variant_id
        ),
        stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand,
                   MIN(created_at) AS balance_since
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        first_stocked AS (
            SELECT variant_id, MIN(created_at) AS first_stocked_at
              FROM inventory_movements
             WHERE tenant_id = :tenant_id AND direction = 'in'
               AND reason IN ('purchase', 'opening_stock', 'transfer_in')
             GROUP BY variant_id
        )
        SELECT v.id AS variant_id, p.title AS product_title, v.title AS variant_title,
               COALESCE(st.on_hand, 0) AS on_hand, COALESCE(s.units, 0) AS units_56d,
               COALESCE(fs.first_stocked_at, st.balance_since) AS first_stocked_at
          FROM product_variants v
          JOIN products p ON p.id = v.product_id AND p.tenant_id = v.tenant_id
          LEFT JOIN stock st ON st.variant_id = v.id
          LEFT JOIN sold s ON s.variant_id = v.id
          LEFT JOIN first_stocked fs ON fs.variant_id = v.id
         WHERE v.tenant_id = :tenant_id AND COALESCE(st.on_hand, 0) > 0
         ORDER BY on_hand DESC LIMIT :limit
        """,
        _params(tenant_id, since, now, limit=limit),
    )
    totals = await _rows(
        session,
        f"""
        WITH sold AS (
            SELECT i.variant_id, SUM(i.quantity) AS units
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
             GROUP BY i.variant_id
        ),
        stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand,
                   MIN(created_at) AS balance_since
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        first_stocked AS (
            SELECT variant_id, MIN(created_at) AS first_stocked_at
              FROM inventory_movements
             WHERE tenant_id = :tenant_id AND direction = 'in'
               AND reason IN ('purchase', 'opening_stock', 'transfer_in')
             GROUP BY variant_id
        )
        SELECT COUNT(*) AS variants, COALESCE(SUM(st.on_hand), 0) AS on_hand,
               COALESCE(SUM(s.units), 0) AS units_56d,
               MAX(st.on_hand * 8.0 / NULLIF(s.units, 0)) AS max_weeks,
               BOOL_OR(COALESCE(s.units, 0) = 0
                       AND COALESCE(fs.first_stocked_at, st.balance_since)
                           < :new_stock_cutoff) AS any_not_selling
          FROM stock st LEFT JOIN sold s ON s.variant_id = st.variant_id
          LEFT JOIN first_stocked fs ON fs.variant_id = st.variant_id
         WHERE st.on_hand > 0
        """,
        _params(tenant_id, since, now, new_stock_cutoff=now - timedelta(days=14)),
    )
    shaped = []
    for r in rows:
        on_hand, units = int(r["on_hand"] or 0), int(r["units_56d"] or 0)
        weeks = (Decimal(on_hand) * 8 / units).quantize(_TENTH, ROUND_HALF_UP) if units else None
        first = r["first_stocked_at"]
        is_new = first is not None and (now - first).days < 14
        shaped.append(
            {
                "variant_id": str(r["variant_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "on_hand": on_hand,
                "units_sold_56d": units,
                "weeks_of_supply": str(weeks) if weeks is not None else None,
                # Stock that arrived in the last fortnight has no velocity
                # history yet; calling it not_selling is a false alarm.
                "state": "new_stock"
                if units == 0 and is_new
                else ("not_selling" if units == 0 else "selling"),
                "first_stocked_at": first.isoformat() if first else None,
            }
        )
    return envelope(
        "weeks_of_supply",
        since=since,
        until=now,
        value=None,
        # n and totals cover every stocked variant, not the displayed
        # LIMIT slice (same truncation class as sell-through/dead-stock).
        n=int(totals[0]["units_56d"] or 0),
        rows=shaped,
        status="ok" if shaped else "insufficient_data",
        extra={
            "total_variants": int(totals[0]["variants"] or 0),
            "rows_returned": len(shaped),
            "truncated": int(totals[0]["variants"] or 0) > len(shaped),
            "units_on_hand": int(totals[0]["on_hand"] or 0),
            # The overview's "longest cover" reads these: rows are the
            # LIMIT-50 slice by on_hand, so the true maximum (a small
            # balance selling very slowly) is usually NOT in the slice.
            "max_weeks_of_supply": (
                str(Decimal(str(totals[0]["max_weeks"])).quantize(_TENTH, ROUND_HALF_UP))
                if totals[0].get("max_weeks") is not None
                else None
            ),
            "any_not_selling": bool(totals[0].get("any_not_selling")),
        },
    )


# Web returns carry no return lines: pieces come from restock movements on
# orders never sold at the till (net of reversals), money from refunds
# allocated across the order's items by value. Till returns keep their own
# lines. One union, so "pieces returned" and the reason mix cover every
# channel instead of silently describing the till only.
_WEB_RETURN_PIECES = """
    SELECT m.variant_id,
           CASE WHEN m.reason = 'return' THEN m.quantity ELSE -m.quantity END AS units
      FROM inventory_movements m
     WHERE m.tenant_id = :tenant_id
       AND ((m.reason = 'return' AND m.direction = 'in')
            OR (m.reason = 'return_reversal' AND m.direction = 'out'))
       AND m.created_at >= :since AND m.created_at < :until
       AND NOT EXISTS (
           SELECT 1 FROM pos_receipts pr
            WHERE pr.tenant_id = m.tenant_id AND pr.order_id = m.reference_id
              AND pr.kind = 'sale')
"""
_WEB_REFUND_ALLOC = f"""
    SELECT i.variant_id,
           SUM(f.amount) * i.total / NULLIF(ot.item_total, 0) AS refund
      FROM refunds f
      JOIN order_payments pay ON pay.id = f.payment_id AND pay.tenant_id = f.tenant_id
      JOIN order_items i ON i.order_id = pay.order_id AND i.tenant_id = :tenant_id
      JOIN (SELECT order_id, SUM(total) AS item_total FROM order_items
             WHERE tenant_id = :tenant_id GROUP BY order_id) ot
        ON ot.order_id = pay.order_id
     WHERE f.tenant_id = :tenant_id AND f.status IN {_REFUND_STATUSES}
     AND COALESCE(f.external_reference, '') NOT LIKE 'exchange_credit:%'
       AND COALESCE(f.processed_at, f.created_at) >= :since
       AND COALESCE(f.processed_at, f.created_at) < :until
       AND NOT EXISTS (
           SELECT 1 FROM pos_receipts pr
            WHERE pr.tenant_id = pay.tenant_id AND pr.order_id = pay.order_id
              AND pr.kind = 'sale')
     GROUP BY i.id, i.variant_id, i.total, ot.item_total
"""


async def return_analysis(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    limit: int = 20,
) -> dict:
    sold_rows = await _rows(
        session,
        f"""SELECT COALESCE(SUM(i.quantity), 0) AS units
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}""",
        _params(tenant_id, since, until),
    )
    sold = int(sold_rows[0]["units"] or 0)
    by_reason = await _rows(
        session,
        f"""SELECT reason, SUM(units) AS units, SUM(refund) AS refund FROM (
                SELECT COALESCE(NULLIF(TRIM(rl.reason), ''), 'غير مسجل') AS reason,
                       rl.quantity AS units, rl.refund_total AS refund
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                   AND r.issued_at >= :since AND r.issued_at < :until
                UNION ALL
                SELECT 'غير مسجل', units, 0 FROM ({_WEB_RETURN_PIECES}) web_pieces
                UNION ALL
                SELECT 'غير مسجل', 0, refund FROM ({_WEB_REFUND_ALLOC}) web_money
            ) all_returns GROUP BY reason ORDER BY units DESC""",
        _params(tenant_id, since, until),
    )
    by_variant = await _rows(
        session,
        f"""SELECT variant_id, SUM(units) AS units, SUM(refund) AS refund FROM (
                SELECT rl.variant_id, rl.quantity AS units, rl.refund_total AS refund
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                   AND r.issued_at >= :since AND r.issued_at < :until
                UNION ALL
                SELECT variant_id, units, 0 FROM ({_WEB_RETURN_PIECES}) web_pieces
                UNION ALL
                SELECT variant_id, 0, refund FROM ({_WEB_REFUND_ALLOC}) web_money
            ) all_returns GROUP BY variant_id
            ORDER BY units DESC LIMIT :limit""",
        _params(tenant_id, since, until, limit=limit),
    )
    titles = {}
    if by_variant:
        title_rows = await _rows(
            session,
            """SELECT v.id AS variant_id, p.title AS product_title, v.title AS variant_title
                 FROM product_variants v
                 JOIN products p ON p.id = v.product_id AND p.tenant_id = v.tenant_id
                WHERE v.tenant_id = :tenant_id AND v.id = ANY(CAST(:ids AS uuid[]))""",
            {"tenant_id": str(tenant_id), "ids": [str(r["variant_id"]) for r in by_variant]},
        )
        titles = {str(r["variant_id"]): r for r in title_rows}
    scope_rows = await _rows(
        session,
        f"""SELECT
              (SELECT COALESCE(SUM(rl.quantity), 0) FROM pos_return_lines rl
                 JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                  AND r.issued_at >= :since AND r.issued_at < :until) AS pos_units,
              (SELECT COALESCE(SUM(units), 0) FROM ({_WEB_RETURN_PIECES}) wp) AS web_units,
              (SELECT COALESCE(SUM(f.amount), 0) FROM refunds f
                 JOIN order_payments pay
                   ON pay.id = f.payment_id AND pay.tenant_id = f.tenant_id
                WHERE f.tenant_id = :tenant_id AND f.status IN {_REFUND_STATUSES}
                AND COALESCE(f.external_reference, '') NOT LIKE 'exchange_credit:%'
                  AND COALESCE(f.processed_at, f.created_at) >= :since
                  AND COALESCE(f.processed_at, f.created_at) < :until
                  AND NOT EXISTS (
                      SELECT 1 FROM pos_receipts pr
                       WHERE pr.tenant_id = pay.tenant_id AND pr.order_id = pay.order_id
                         AND pr.kind = 'sale')) AS web_refunded""",
        _params(tenant_id, since, until),
    )
    pos_units = int(scope_rows[0]["pos_units"] or 0)
    web_units = int(scope_rows[0]["web_units"] or 0)
    web_refunded = Decimal(str(scope_rows[0]["web_refunded"] or 0))
    returned = pos_units + web_units
    small = sold < 20
    summary = await revenue_summary(session, tenant_id, since=since, until=until)
    gross = Decimal(str(summary.get("gross_revenue") or summary.get("gross") or 0))
    refunded = Decimal(str(summary.get("refunded_amount") or summary.get("refunded") or 0))
    warnings = (["القطع المباعة أقل من ٢٠، فالنسبة تقريبية."] if small else []) + [
        "رفض الاستلام مش داخل في الرقم ده؛ هو مش مرتجع ولسه مش بيتسجل."
    ]
    if web_refunded > 0 and web_units == 0:
        # Money went back with no restock recorded (e.g. a goodwill refund):
        # the pieces count cannot see it, and must say so.
        warnings.append(
            "فيه مبالغ رجعت أونلاين من غير ما القطع تتسجل راجعة للمخزن، "
            "فعدد القطع الراجعة ممكن يكون أقل من الحقيقي."
        )
    return envelope(
        "return_rate",
        since=since,
        until=until,
        value=_pct(refunded, gross),
        n=sold,
        # Rate on few units shows WITH its n + caveat (research: never a
        # % on n=3 without the n) — refusal only when nothing was sold.
        status="ok" if sold else "insufficient_data",
        warnings=warnings,
        rows=[
            {
                "variant_id": str(r["variant_id"]),
                "product_title": titles.get(str(r["variant_id"]), {}).get("product_title"),
                "variant_title": titles.get(str(r["variant_id"]), {}).get("variant_title"),
                "returned_units": int(r["units"] or 0),
                "refund": _money(r["refund"]),
            }
            for r in by_variant
        ],
        extra={
            "returned_units": returned,
            "returned_units_pos": pos_units,
            "returned_units_web": web_units,
            "web_refunded": _money(web_refunded),
            "units_rate_pct": _pct(returned, sold),
            "gross": _money(gross),
            "refunded": _money(refunded),
            "by_reason": [
                {
                    "reason": r["reason"],
                    "units": int(r["units"] or 0),
                    "refund": _money(r["refund"]),
                }
                for r in by_reason
            ],
        },
    )


async def channel_sales(
    session: AsyncSession, tenant_id: uuid.UUID, *, since: datetime, until: datetime
) -> dict:
    rows = await _rows(
        session,
        f"""WITH sold AS (
                SELECT COALESCE(NULLIF(TRIM(o.channel), ''), 'unrecorded') AS channel,
                       COUNT(DISTINCT o.id) AS orders,
                       COALESCE(SUM(i.quantity), 0) AS units,
                       COALESCE(SUM(i.total - i.tax_included), 0) AS item_revenue
                  FROM orders o LEFT JOIN order_items i
                    ON i.order_id = o.id AND i.tenant_id = o.tenant_id
                 WHERE {_SALE_ORDER}
                 GROUP BY channel
            ), returned AS (
                -- Till return lines AND web refunds, each on the channel of
                -- the order the money came from (same till guard as the
                -- revenue readers, so nothing subtracts twice).
                SELECT channel, SUM(refund) AS refund FROM (
                    SELECT COALESCE(NULLIF(TRIM(o.channel), ''), 'unrecorded') AS channel,
                           rl.refund_total * COALESCE(ot.ex_tax_ratio, 1) AS refund
                      FROM pos_return_lines rl
                      JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                      JOIN orders o ON o.id = r.order_id AND o.tenant_id = rl.tenant_id
                      LEFT JOIN (
                          SELECT order_id, variant_id,
                                 SUM(total - tax_included) / NULLIF(SUM(total), 0)
                                     AS ex_tax_ratio
                            FROM order_items WHERE tenant_id = :tenant_id
                           GROUP BY order_id, variant_id
                      ) ot ON ot.order_id = rl.order_id AND ot.variant_id = rl.variant_id
                     WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                       AND r.issued_at >= :since AND r.issued_at < :until
                    UNION ALL
                    SELECT COALESCE(NULLIF(TRIM(o.channel), ''), 'unrecorded'),
                           f.amount * COALESCE(ot.ex_tax_total, 0)
                               / NULLIF(o.grand_total, 0)
                      FROM refunds f
                      JOIN order_payments pay
                        ON pay.id = f.payment_id AND pay.tenant_id = f.tenant_id
                      JOIN orders o ON o.id = pay.order_id AND o.tenant_id = f.tenant_id
                      LEFT JOIN (
                          SELECT order_id, SUM(total - tax_included) AS ex_tax_total
                            FROM order_items WHERE tenant_id = :tenant_id
                           GROUP BY order_id
                      ) ot ON ot.order_id = o.id
                     WHERE f.tenant_id = :tenant_id AND f.status IN {_REFUND_STATUSES}
                     AND COALESCE(f.external_reference, '') NOT LIKE 'exchange_credit:%'
                       AND COALESCE(f.processed_at, f.created_at) >= :since
                       AND COALESCE(f.processed_at, f.created_at) < :until
                       AND NOT EXISTS (
                           SELECT 1 FROM pos_receipts pr
                            WHERE pr.tenant_id = pay.tenant_id
                              AND pr.order_id = pay.order_id AND pr.kind = 'sale')
                ) all_returns GROUP BY channel
            )
            SELECT COALESCE(s.channel, t.channel) AS channel,
                   COALESCE(s.orders, 0) AS orders, COALESCE(s.units, 0) AS units,
                   COALESCE(s.item_revenue, 0) - COALESCE(t.refund, 0) AS net_item_revenue,
                   COALESCE(t.refund, 0) AS refunded
              FROM sold s FULL OUTER JOIN returned t ON t.channel = s.channel
             ORDER BY net_item_revenue DESC""",
        _params(tenant_id, since, until),
    )
    shaped = [
        {
            "channel": r["channel"],
            "orders": int(r["orders"] or 0),
            "units": int(r["units"] or 0),
            "net_item_revenue": _money(r["net_item_revenue"]),
            "refunded": _money(r["refunded"]),
        }
        for r in rows
    ]
    total = sum(Decimal(r["net_item_revenue"]) for r in shaped)
    for r in shaped:
        # Share of net ITEM revenue (excl. shipping/tax) — the label says
        # exactly that, never "% of net sales". No share when the total
        # is not positive (returns-only window): the % would invert.
        r["share_pct"] = _pct(Decimal(r["net_item_revenue"]), total) if total > 0 else None
    return envelope(
        "channel_sales",
        since=since,
        until=until,
        value=_money(total),
        n=sum(r["orders"] for r in shaped),
        rows=shaped,
    )


async def branch_cashier(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str | None = None,
) -> dict:
    if timezone is None:
        # The shop's own zone (tenant -> deployment -> UTC). A hard-coded
        # Africa/Cairo default bucketed a Saudi shop's busy hours an hour
        # off whenever the assistant asked without a zone (review2).
        from app.modules.analytics.services._common import resolve_report_timezone

        timezone = str(await resolve_report_timezone(session, tenant_id))
    base = """
        FROM pos_receipts r
        JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
        JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
        JOIN pos_registers g ON g.id = s.register_id AND g.tenant_id = r.tenant_id
        LEFT JOIN warehouses w ON w.id = g.warehouse_id AND w.tenant_id = r.tenant_id
       WHERE r.tenant_id = :tenant_id AND r.kind = 'sale'
         AND o.status <> 'cancelled' AND o.deleted_at IS NULL
         AND r.issued_at >= :since AND r.issued_at < :until
    """
    branches = await _rows(
        session,
        f"""SELECT g.warehouse_id, w.name AS branch_name, COUNT(*) AS receipts,
                   SUM(o.grand_total) AS sales {base}
             GROUP BY g.warehouse_id, w.name ORDER BY sales DESC""",
        _params(tenant_id, since, until),
    )
    cashiers = await _rows(
        session,
        """SELECT COALESCE(r.sold_by_user_id, s.cashier_user_id) AS cashier_id,
                   u.full_name AS cashier_name,
                   COUNT(*) AS receipts, COUNT(DISTINCT r.session_id) AS shifts,
                   SUM(o.grand_total) AS sales
              FROM pos_receipts r
              JOIN orders o ON o.id = r.order_id AND o.tenant_id = r.tenant_id
              JOIN pos_sessions s ON s.id = r.session_id AND s.tenant_id = r.tenant_id
              JOIN pos_registers g ON g.id = s.register_id AND g.tenant_id = r.tenant_id
              LEFT JOIN warehouses w ON w.id = g.warehouse_id AND w.tenant_id = r.tenant_id
              LEFT JOIN users u ON u.id = COALESCE(r.sold_by_user_id, s.cashier_user_id)
             WHERE r.tenant_id = :tenant_id AND r.kind = 'sale'
               AND o.status <> 'cancelled' AND o.deleted_at IS NULL
               AND r.issued_at >= :since AND r.issued_at < :until
             GROUP BY cashier_id, u.full_name ORDER BY sales DESC""",
        _params(tenant_id, since, until),
    )
    hours = await _rows(
        session,
        f"""SELECT EXTRACT(ISODOW FROM r.issued_at AT TIME ZONE :tz)::int AS weekday,
                   EXTRACT(HOUR FROM r.issued_at AT TIME ZONE :tz)::int AS hour,
                   COUNT(*) AS receipts, SUM(o.grand_total) AS sales {base}
             GROUP BY weekday, hour ORDER BY weekday, hour""",
        _params(tenant_id, since, until, tz=timezone),
    )
    branch_rows = [
        {
            "branch_id": str(r["warehouse_id"]) if r["warehouse_id"] else None,
            "branch_name": r["branch_name"],
            "receipts": int(r["receipts"] or 0),
            "sales": _money(r["sales"]),
        }
        for r in branches
    ]
    cashier_rows = [
        {
            "cashier_id": str(r["cashier_id"]) if r["cashier_id"] else None,
            "cashier_name": r.get("cashier_name"),
            "receipts": int(r["receipts"] or 0),
            "shifts": int(r["shifts"] or 0),
            "sales": _money(r["sales"]),
            "avg_receipt": _money(Decimal(str(r["sales"] or 0)) / r["receipts"])
            if r["receipts"]
            else None,
        }
        for r in cashiers
    ]
    hour_rows = [
        {
            "weekday": int(r["weekday"]),
            "hour": int(r["hour"]),
            "receipts": int(r["receipts"] or 0),
            "sales": _money(r["sales"]),
        }
        for r in hours
    ]
    receipts = sum(r["receipts"] for r in branch_rows)
    return {
        "branch_performance": envelope(
            "branch_performance",
            since=since,
            until=until,
            value=_money(sum(Decimal(r["sales"]) for r in branch_rows)),
            n=receipts,
            rows=branch_rows,
        ),
        "cashier_performance": envelope(
            "cashier_performance",
            since=since,
            until=until,
            value=None,
            n=receipts,
            rows=cashier_rows,
            status="ok" if cashier_rows else "insufficient_data",
        ),
        "busy_hours": envelope(
            "busy_hours",
            since=since,
            until=until,
            value=None,
            n=receipts,
            rows=hour_rows,
            status="ok" if receipts >= 20 else "insufficient_data",
            extra={"timezone": timezone},
        ),
    }


async def chat_funnel(
    session: AsyncSession, tenant_id: uuid.UUID, *, since: datetime, until: datetime
) -> dict:
    """Conversation→order, only over orders that carry the link (capture fix)."""
    rows = await _rows(
        session,
        f"""SELECT
              (SELECT COUNT(*) FROM conversations c
                WHERE c.tenant_id = :tenant_id AND c.created_at >= :since
                  AND c.created_at < :until) AS chats,
              (SELECT COUNT(*) FROM orders o
                WHERE {_SALE_ORDER} AND o.conversation_id IS NOT NULL) AS linked_orders,
              (SELECT COUNT(*) FROM orders o WHERE {_SALE_ORDER}) AS orders""",
        _params(tenant_id, since, until),
    )
    chats = int(rows[0]["chats"] or 0)
    linked = int(rows[0]["linked_orders"] or 0)
    orders = int(rows[0]["orders"] or 0)
    return envelope(
        "chat_funnel",
        since=since,
        until=until,
        value=_pct(linked, chats),
        n=chats,
        coverage=_pct(linked, orders),
        status="ok" if chats >= 20 else "insufficient_data",
        warnings=([f"المحادثات {chats} بس، فالنسبة تقريبية ومش حكم ثابت."] if chats < 20 else []),
        extra={"chats": chats, "linked_orders": linked, "orders": orders},
    )


async def stockouts(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    limit: int = 50,
    now: datetime | None = None,
) -> dict:
    """Recorded stockout episodes: open now (longest first) + closed in period.

    The headline is the count of OPEN episodes at branch grain. Duration
    is measured against ``now`` (the envelope's freshness ``as_of``), so
    the age a merchant reads is always as of a stated instant. Shelves
    sitting at zero with no recorded episode — out before recording
    began, or never stocked at that branch — are counted separately with
    no invented start time, and demand during an episode is stated
    unavailable: a refused order rolls back, so no capture exists.
    """
    now = now or datetime.now(UTC)
    limit = max(1, min(int(limit), 200))
    open_rows = await _rows(
        session,
        """
        SELECT e.id, e.variant_id, e.warehouse_id, e.opened_at, e.cause,
               p.title AS product_title, v.title AS variant_title,
               v.sku, w.name AS warehouse_name,
               GREATEST(EXTRACT(EPOCH FROM (:now - e.opened_at)), 0) / 3600.0
                   AS duration_hours
          FROM stockout_episodes e
          JOIN product_variants v
            ON v.id = e.variant_id AND v.tenant_id = e.tenant_id
          JOIN products p
            ON p.id = v.product_id AND p.tenant_id = e.tenant_id
          JOIN warehouses w
            ON w.id = e.warehouse_id AND w.tenant_id = e.tenant_id
         WHERE e.tenant_id = :tenant_id AND e.closed_at IS NULL
           AND v.is_active IS TRUE
           AND COALESCE(p.status, 'draft') != 'archived'
           AND w.is_active IS TRUE
         ORDER BY e.opened_at ASC
         LIMIT :limit
        """,
        {"tenant_id": str(tenant_id), "now": now, "limit": limit},
    )
    totals = (
        await _rows(
            session,
            """
            SELECT
              (SELECT COUNT(*) FROM stockout_episodes e
                JOIN product_variants v
                  ON v.id = e.variant_id AND v.tenant_id = e.tenant_id
                JOIN products p
                  ON p.id = v.product_id AND p.tenant_id = e.tenant_id
                JOIN warehouses w
                  ON w.id = e.warehouse_id AND w.tenant_id = e.tenant_id
                WHERE e.tenant_id = :tenant_id AND e.closed_at IS NULL
                  AND v.is_active IS TRUE
                  AND COALESCE(p.status, 'draft') != 'archived'
                  AND w.is_active IS TRUE) AS open_count,
              -- Closed count/average exclude archived/inactive shelves
              -- exactly like the open and zero counters beside them;
              -- counting them here made the three numbers describe
              -- different shelves.
              (SELECT COUNT(*) FROM stockout_episodes e
                JOIN product_variants v
                  ON v.id = e.variant_id AND v.tenant_id = e.tenant_id
                JOIN products p
                  ON p.id = v.product_id AND p.tenant_id = e.tenant_id
                JOIN warehouses w
                  ON w.id = e.warehouse_id AND w.tenant_id = e.tenant_id
                WHERE e.tenant_id = :tenant_id AND e.closed_at IS NOT NULL
                  AND e.closed_at >= :since AND e.closed_at < :until
                  AND v.is_active IS TRUE
                  AND COALESCE(p.status, 'draft') != 'archived'
                  AND w.is_active IS TRUE) AS closed_count,
              (SELECT AVG(EXTRACT(EPOCH FROM (e.closed_at - e.opened_at)) / 3600.0)
                 FROM stockout_episodes e
                JOIN product_variants v
                  ON v.id = e.variant_id AND v.tenant_id = e.tenant_id
                JOIN products p
                  ON p.id = v.product_id AND p.tenant_id = e.tenant_id
                JOIN warehouses w
                  ON w.id = e.warehouse_id AND w.tenant_id = e.tenant_id
                WHERE e.tenant_id = :tenant_id AND e.closed_at IS NOT NULL
                  AND e.closed_at >= :since AND e.closed_at < :until
                  AND v.is_active IS TRUE
                  AND COALESCE(p.status, 'draft') != 'archived'
                  AND w.is_active IS TRUE) AS closed_avg_hours,
              (SELECT COUNT(*) FROM inventory_balances b
                JOIN product_variants v
                  ON v.id = b.variant_id AND v.tenant_id = b.tenant_id
                JOIN products p
                  ON p.id = v.product_id AND p.tenant_id = b.tenant_id
                JOIN warehouses w
                  ON w.id = b.warehouse_id AND w.tenant_id = b.tenant_id
                WHERE b.tenant_id = :tenant_id
                  AND GREATEST(b.on_hand - b.quarantined, 0) <= 0
                  AND v.is_active IS TRUE
                  AND COALESCE(p.status, 'draft') != 'archived'
                  AND w.is_active IS TRUE
                  -- A shelf that was never stocked here is not a
                  -- stockout of any kind; only shelves with a recorded
                  -- movement count as "out with no episode".
                  AND EXISTS (
                      SELECT 1 FROM inventory_movements m
                       WHERE m.tenant_id = b.tenant_id
                         AND m.warehouse_id = b.warehouse_id
                         AND m.variant_id = b.variant_id)
                  AND NOT EXISTS (
                      SELECT 1 FROM stockout_episodes e
                       WHERE e.tenant_id = b.tenant_id
                         AND e.warehouse_id = b.warehouse_id
                         AND e.variant_id = b.variant_id
                         AND e.closed_at IS NULL)) AS zero_without_episode
            """,
            {"tenant_id": str(tenant_id), "since": since, "until": until},
        )
    )[0]
    rows = [
        {
            "episode_id": str(r["id"]),
            "variant_id": str(r["variant_id"]),
            "warehouse_id": str(r["warehouse_id"]),
            "product_title": r["product_title"],
            "variant_title": r["variant_title"],
            "sku": r["sku"],
            "warehouse_name": r["warehouse_name"],
            "opened_at": r["opened_at"].isoformat(),
            "cause": r["cause"],
            "duration_hours": str(
                Decimal(str(r["duration_hours"] or 0)).quantize(_TENTH, ROUND_HALF_UP)
            ),
        }
        for r in open_rows
    ]
    open_count = int(totals["open_count"] or 0)
    closed_count = int(totals["closed_count"] or 0)
    closed_avg = totals["closed_avg_hours"]
    return envelope(
        "stockout",
        since=since,
        until=until,
        value=open_count,
        n=open_count + closed_count,
        rows=rows,
        extra={
            "open_count": open_count,
            "closed_in_period": closed_count,
            "closed_avg_duration_hours": (
                None
                if closed_avg is None
                else str(Decimal(str(closed_avg)).quantize(_TENTH, ROUND_HALF_UP))
            ),
            "zero_without_episode": int(totals["zero_without_episode"] or 0),
            "rows_returned": len(rows),
            "truncated": open_count > len(rows),
            "grain": "branch_shelf",
            "sellable_definition_ar": (
                "الكمية القابلة للبيع هي الموجود في الفرع ناقص المعزول للفحص، "
                "وتشمل القطع المحجوزة لطلبات الاستلام؛ كتالوج الموقع يطرح "
                "المحجوز لطلبات الاستلام، فيختلف الرقمان بذلك القدر."
            ),
            "demand_during_stockout": None,
            "demand_unavailable_reason_ar": (
                "طلبات العملاء أثناء النفاد غير مسجلة في النظام، فلا يظهر عددها ولا يُقدَّر."
            ),
        },
    )


async def get_metric(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    metric_id: str,
    *,
    since: datetime,
    until: datetime,
    **kwargs: Any,
) -> dict:
    """Dispatch by registry id — the typed surface tools and cards share."""
    spec = registry.get_spec(metric_id)
    if not spec.available:
        return _unavailable(metric_id, since, until)
    if metric_id in ("net_sales", "orders_count", "aov", "upt"):
        return (await sales_summary(session, tenant_id, since=since, until=until))[metric_id]
    if metric_id == "net_sales_trend":
        return await net_sales_trend(
            session, tenant_id, since=since, until=until, timezone=kwargs.get("timezone")
        )
    if metric_id == "period_over_period":
        return await period_over_period(session, tenant_id, since=since, until=until)
    if metric_id in ("best_sellers", "most_profitable"):
        return (
            await top_products(
                session, tenant_id, since=since, until=until, limit=kwargs.get("limit", 10)
            )
        )[metric_id]
    if metric_id == "gross_margin":
        return await gross_margin(
            session,
            tenant_id,
            since=since,
            until=until,
            group_by=kwargs.get("group_by", "category"),
        )
    if metric_id in ("sell_through", "size_curve"):
        return (
            await variant_performance(
                session, tenant_id, since=since, until=until, product_id=kwargs.get("product_id")
            )
        )[metric_id]
    if metric_id == "dead_stock":
        return await dead_stock(session, tenant_id, days=kwargs.get("days", 60))
    if metric_id == "weeks_of_supply":
        return await weeks_of_supply(session, tenant_id)
    if metric_id == "return_rate":
        return await return_analysis(session, tenant_id, since=since, until=until)
    if metric_id == "channel_sales":
        return await channel_sales(session, tenant_id, since=since, until=until)
    if metric_id in ("branch_performance", "cashier_performance", "busy_hours"):
        return (
            await branch_cashier(
                session,
                tenant_id,
                since=since,
                until=until,
                timezone=kwargs.get("timezone"),
            )
        )[metric_id]
    if metric_id == "chat_funnel":
        return await chat_funnel(session, tenant_id, since=since, until=until)
    if metric_id == "stockout":
        return await stockouts(
            session, tenant_id, since=since, until=until, limit=kwargs.get("limit", 50)
        )
    if metric_id == "inventory_snapshot":
        from app.modules.analytics import rollups

        return await rollups.latest_snapshot_summary(session, tenant_id, since=since, until=until)
    raise KeyError(f"metric {metric_id} registered but not implemented")


# ---------------------------------------------------------------------------
# Chart annotations + deterministic insight ranking (overview Layer 0).
# Insights are measured facts ranked by significance x impact — the UI
# renders them from code+params through i18n; nothing here is generated
# prose and no number is invented. Sparse tiers suppress candidates whose
# n cannot support the claim (research: 1-9 counts only, no %/ranking).
# ---------------------------------------------------------------------------


def _islamic_to_gregorian(year: int, month: int, day: int):
    """Tabular (arithmetic) Islamic calendar -> Gregorian date.

    Moon-sighting can shift the observed day by one; surfaces label these
    annotations approximate. Deterministic calendar math, no lookup table
    that silently expires.
    """
    import math
    from datetime import date

    jd = (
        day
        + math.ceil(29.5 * (month - 1))
        + (year - 1) * 354
        + math.floor((3 + 11 * year) / 30)
        + 1948439.5
        - 1
    )
    ell = int(jd + 68569)
    n = (4 * ell) // 146097
    ell = ell - (146097 * n + 3) // 4
    i = (4000 * (ell + 1)) // 1461001
    ell = ell - (1461 * i) // 4 + 31
    j = (80 * ell) // 2447
    d = ell - (2447 * j) // 80
    ell = j // 11
    m = j + 2 - 12 * ell
    y = 100 * (n - 49) + i + ell
    return date(y, m, d)


def islamic_annotations(since: datetime, until: datetime) -> list[dict]:
    """Ramadan start / Eid al-Fitr / Eid al-Adha markers inside the window."""
    events = ((9, 1, "ramadan_start"), (10, 1, "eid_fitr"), (12, 10, "eid_adha"))
    out: list[dict] = []
    # Hijri year is ~354 days; scan the plausible span around the window.
    start_year = int((since.year - 622) * 33 / 32) - 1
    for hy in range(start_year, start_year + 4):
        for month, day, code in events:
            when = _islamic_to_gregorian(hy, month, day)
            if since.date() <= when < until.date() or (
                since.date() <= when and when.isoformat() == until.date().isoformat()
            ):
                out.append({"date": when.isoformat(), "code": code, "approximate": True})
    return sorted(out, key=lambda a: a["date"])


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return ZERO


def rank_insights(cards: dict[str, Any], previous: dict[str, Any]) -> list[dict]:
    """Max 3 insight chips, ranked deterministically from real envelopes."""
    candidates: list[dict] = []

    def add(code: str, metric_id: str, score: float, n: int, params: dict) -> None:
        candidates.append(
            {
                "code": code,
                "metric_id": metric_id,
                "score": round(score, 1),
                "n": n,
                "params": params,
            }
        )

    orders = int(cards.get("orders_count", {}).get("value") or 0)
    prev_orders = int(previous.get("orders_count", {}).get("value") or 0)
    pop = cards.get("period_over_period", {})
    pct = pop.get("value")
    if pct is not None and orders >= 10 and prev_orders >= 10 and abs(_dec(pct)) >= 5:
        add(
            "net_change",
            "net-sales",
            min(abs(float(_dec(pct))), 60) + min(orders, 100) / 10,
            orders,
            {
                "pct": str(abs(_dec(pct))),
                "direction": "up" if _dec(pct) >= 0 else "down",
                "delta": pop.get("delta"),
            },
        )

    returns = cards.get("return_rate", {})
    rate, sold = returns.get("value"), int(returns.get("n") or 0)
    if rate is not None and sold >= 10 and _dec(rate) >= 10:
        add(
            "returns_high",
            "returns",
            float(_dec(rate)) + 10,
            sold,
            {
                "pct": str(rate),
                "returned": returns.get("returned_units"),
                "sold": sold,
                "refunded": returns.get("refunded"),
            },
        )

    dead = cards.get("dead_stock", {})
    dead_value, dead_units = _dec(dead.get("value")), int(dead.get("n") or 0)
    net = _dec(cards.get("net_sales", {}).get("value"))
    if dead_value > 0 and dead_units >= 5:
        impact = 40.0 if net <= 0 else min(50.0, float(dead_value / net) * 50)
        add(
            "dead_stock_locked",
            "dead-stock",
            impact + 5,
            dead_units,
            {"value": dead.get("value"), "units": dead_units},
        )

    margin = cards.get("gross_margin", {})
    coverage = margin.get("coverage")
    if coverage is not None and int(margin.get("n") or 0) >= 1 and _dec(coverage) < 80:
        add(
            "cost_coverage",
            "profit",
            60 - float(_dec(coverage)) / 2,
            int(margin.get("n") or 0),
            {"coverage": str(coverage)},
        )

    channel_rows = cards.get("channel_sales", {}).get("rows") or []
    if channel_rows and orders >= 10:
        top = channel_rows[0]
        share = _dec(top.get("share_pct"))
        if share >= 60:
            add(
                "channel_concentration",
                "channels",
                float(share) - 30,
                orders,
                {"channel": top.get("channel"), "pct": str(share)},
            )

    for row in cards.get("size_curve", {}).get("by_size") or []:
        if int(row.get("on_hand") or 0) == 0 and int(row.get("units_sold") or 0) >= 5:
            add(
                "size_sold_out",
                "size-colour",
                30 + min(int(row["units_sold"]), 30),
                int(row["units_sold"]),
                {"size": row.get("label"), "sold": int(row["units_sold"])},
            )
            break

    busy = cards.get("busy_hours", {})
    busy_rows = busy.get("rows") or []
    receipts = int(busy.get("n") or 0)
    if busy_rows and receipts >= 30:
        peak = max(busy_rows, key=lambda r: int(r.get("receipts") or 0))
        add(
            "busy_peak",
            "busy-hours",
            20 + min(receipts, 100) / 5,
            receipts,
            {
                "weekday": peak.get("weekday"),
                "hour": peak.get("hour"),
                "receipts": peak.get("receipts"),
            },
        )

    candidates.sort(key=lambda c: (-c["score"], c["code"]))
    return candidates[:3]
