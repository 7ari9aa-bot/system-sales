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
        "basis_ar": registry.BASIS_AR.get(metric_id, ""),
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


def _unavailable(metric_id: str, since: datetime, until: datetime) -> dict:
    spec = registry.get_spec(metric_id)
    return envelope(
        metric_id,
        since=since,
        until=until,
        status="unavailable",
        warnings=[spec.unavailable_reason_ar or "المقياس ده مش متاح لسه."],
    )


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
    units_rows = await _rows(
        session,
        f"""SELECT COALESCE(SUM(i.quantity), 0) AS units
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}""",
        _params(tenant_id, since, until),
    )
    units = int(units_rows[0]["units"] or 0)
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
            value=str((Decimal(units) / orders).quantize(_CENT)) if orders else None,
            n=orders,
            status="ok" if orders else "insufficient_data",
            warnings=["عدد الطلبات قليل، فالمتوسط تقريبي."] if small else [],
            extra={"units": units},
        ),
    }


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
            "orders": int(r.get("orders_count") or r.get("orders") or 0),
        }
        for r in series
    ]
    total = sum(Decimal(r["net"]) for r in rows)
    return envelope(
        "net_sales_trend", since=since, until=until, value=_money(total), n=len(rows), rows=rows
    )


async def period_over_period(
    session: AsyncSession, tenant_id: uuid.UUID, *, since: datetime, until: datetime
) -> dict:
    length = until - since
    current = await sales_summary(session, tenant_id, since=since, until=until)
    previous = await sales_summary(session, tenant_id, since=since - length, until=since)
    cur = Decimal(current["net_sales"]["value"])
    prev = Decimal(previous["net_sales"]["value"])
    base_orders = previous["orders_count"]["value"]
    current_orders = current["orders_count"]["value"]
    pct = _pct(cur - prev, prev) if base_orders >= POP_MIN_BASE_ORDERS else None
    warnings = []
    if pct is None:
        warnings.append(
            "طلبات الفترة اللي فاتت أقل من ٢٠، فالنسبة مش معروضة والفرق بس هو اللي يتشاف."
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
            "previous_period": {"since": (since - length).isoformat(), "until": since.isoformat()},
        },
    )


_ITEM_SALES_CTE = f"""
    WITH item_sales AS (
        SELECT i.variant_id, v.product_id, p.title AS product_title,
               p.category_id, c.name AS category_name, v.title AS variant_title,
               {_SIZE_SQL} AS size, {_COLOUR_SQL} AS colour,
               SUM(i.quantity) AS units, SUM(i.total) AS net_revenue
          FROM order_items i
          JOIN orders o ON o.id = i.order_id
          JOIN product_variants v ON v.id = i.variant_id AND v.tenant_id = i.tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = i.tenant_id
          LEFT JOIN categories c ON c.id = p.category_id AND c.tenant_id = i.tenant_id
         WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
         GROUP BY i.variant_id, v.product_id, p.title, p.category_id, c.name,
                  v.title, size, colour
    ),
    item_returns AS (
        SELECT rl.variant_id, SUM(rl.refund_total) AS refund
          FROM pos_return_lines rl
          JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
         WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
           AND r.issued_at >= :since AND r.issued_at < :until
         GROUP BY rl.variant_id
    ),
    item_cost AS (
        SELECT m.variant_id,
               SUM(COALESCE(m.cost_value, vc.avg_cost * m.quantity, 0)) AS cost,
               SUM(CASE WHEN m.cost_value IS NULL AND vc.avg_cost IS NULL
                        THEN m.quantity ELSE 0 END) AS units_without_cost,
               SUM(CASE WHEN m.cost_value IS NULL AND vc.avg_cost IS NOT NULL
                        THEN m.quantity ELSE 0 END) AS units_cost_estimated
          FROM inventory_movements m
          JOIN orders o ON o.id = m.reference_id AND o.tenant_id = m.tenant_id
          LEFT JOIN variant_costs vc
            ON vc.tenant_id = m.tenant_id AND vc.variant_id = m.variant_id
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
        SELECT s.product_id, s.product_title, s.category_name,
               SUM(s.units) AS units,
               SUM(s.net_revenue) - COALESCE(SUM(t.refund), 0) AS net_revenue,
               SUM(COALESCE(k.cost, 0)) AS cost,
               SUM(COALESCE(k.units_without_cost, 0)) AS units_without_cost
          FROM item_sales s LEFT JOIN item_cost k ON k.variant_id = s.variant_id
          LEFT JOIN item_returns t ON t.variant_id = s.variant_id
         GROUP BY s.product_id, s.product_title, s.category_name
        """,
        _params(tenant_id, since, until),
    )
    total_units = sum(int(r["units"] or 0) for r in rows)
    uncosted = sum(int(r["units_without_cost"] or 0) for r in rows)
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
        }

    shaped = [shape(r) for r in rows]
    best = sorted(shaped, key=lambda r: (-r["units"], -Decimal(r["net_revenue"])))[:limit]
    profitable = sorted(
        [r for r in shaped if r["units_without_cost"] < r["units"]],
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
            warnings=(["الربح محسوب بس للمنتجات اللي تكلفتها مسجلة."] if uncosted else []),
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
    key = "s.category_name" if group_by == "category" else "s.product_title"
    rows = await _rows(
        session,
        _ITEM_SALES_CTE
        + f"""
        SELECT {key} AS label, SUM(s.units) AS units,
               SUM(s.net_revenue) - COALESCE(SUM(t.refund), 0) AS net_revenue,
               SUM(COALESCE(k.cost, 0)) AS cost,
               SUM(COALESCE(k.units_without_cost, 0)) AS units_without_cost
          FROM item_sales s LEFT JOIN item_cost k ON k.variant_id = s.variant_id
          LEFT JOIN item_returns t ON t.variant_id = s.variant_id
         GROUP BY label ORDER BY net_revenue DESC
        """,
        _params(tenant_id, since, until),
    )
    total_units = sum(int(r["units"] or 0) for r in rows)
    uncosted = sum(int(r["units_without_cost"] or 0) for r in rows)
    coverage = _pct(total_units - uncosted, total_units)
    revenue = sum(Decimal(str(r["net_revenue"] or 0)) for r in rows)
    cost = sum(Decimal(str(r["cost"] or 0)) for r in rows)
    gated = (
        total_units == 0
        or Decimal(total_units - uncosted) / Decimal(total_units) < COST_COVERAGE_GATE
    )
    shaped = []
    for r in rows:
        rev, cst = Decimal(str(r["net_revenue"] or 0)), Decimal(str(r["cost"] or 0))
        units, unc = int(r["units"] or 0), int(r["units_without_cost"] or 0)
        row_gated = units == 0 or Decimal(units - unc) / Decimal(units) < COST_COVERAGE_GATE
        shaped.append(
            {
                "label": r["label"],
                "units": units,
                "net_revenue": _money(rev),
                "gross_profit": None if row_gated else _money(rev - cst),
                "margin_pct": None if row_gated else _pct(rev - cst, rev),
                "units_without_cost": unc,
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
            [
                f"التكلفة مش مسجلة لـ {uncosted} قطعة من {total_units}، "
                "فسجّل تكلفة منتجاتك عشان الهامش يتحسب بدقة."
            ]
            if gated and total_units
            else (["القطع المباعة قليلة، فالهامش تقريبي."] if total_units < 10 else [])
        ),
        extra={
            "gross_profit": None if gated else _money(revenue - cost),
            "net_revenue": _money(revenue),
            "group_by": group_by,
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
    """Sell-through + size curve + colour split, pinned denominator."""
    rows = await _rows(
        session,
        f"""
        WITH sold AS (
            SELECT i.variant_id, SUM(i.quantity) AS units, SUM(i.total) AS net_revenue
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND {_SALE_ORDER}
             GROUP BY i.variant_id
        ),
        returned AS (
            SELECT rl.variant_id, SUM(rl.quantity) AS units
              FROM pos_return_lines rl
              JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
             WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
               AND r.issued_at >= :since AND r.issued_at < :until
             GROUP BY rl.variant_id
        ),
        stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        received AS (
            SELECT variant_id, SUM(quantity) AS units FROM goods_receipt_lines
             WHERE tenant_id = :tenant_id GROUP BY variant_id
        )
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
           AND (COALESCE(s.units, 0) > 0 OR COALESCE(st.on_hand, 0) > 0)
           AND (CAST(:product_id AS uuid) IS NULL OR v.product_id = CAST(:product_id AS uuid))
         ORDER BY units_sold DESC LIMIT :limit
        """,
        _params(
            tenant_id, since, until, product_id=str(product_id) if product_id else None, limit=limit
        ),
    )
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
                "sell_through_pct": _pct(sold, sold + on_hand),
            }
        )

    def curve(key: str) -> list[dict]:
        buckets: dict[str, dict] = {}
        for r in shaped:
            label = r[key] or "غير مسجل"
            b = buckets.setdefault(label, {"label": label, "units_sold": 0, "on_hand": 0})
            b["units_sold"] += r["units_sold"]
            b["on_hand"] += r["on_hand"]
        for b in buckets.values():
            b["sell_through_pct"] = _pct(b["units_sold"], b["units_sold"] + b["on_hand"])
        return sorted(buckets.values(), key=lambda b: -b["units_sold"])

    total_sold = sum(r["units_sold"] for r in shaped)
    total_hand = sum(r["on_hand"] for r in shaped)
    return {
        "sell_through": envelope(
            "sell_through",
            since=since,
            until=until,
            value=_pct(total_sold, total_sold + total_hand),
            n=total_sold,
            rows=shaped,
        ),
        "size_curve": envelope(
            "size_curve",
            since=since,
            until=until,
            value=None,
            n=total_sold,
            status="ok" if shaped else "insufficient_data",
            rows=[],
            extra={"by_size": curve("size"), "by_colour": curve("colour")},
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
    rows = await _rows(
        session,
        """
        WITH stock AS (
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        ),
        last_sale AS (
            SELECT i.variant_id, MAX(o.placed_at) AS last_sold_at
              FROM order_items i JOIN orders o ON o.id = i.order_id
             WHERE i.tenant_id = :tenant_id AND o.status NOT IN ('cancelled', 'draft')
               AND o.deleted_at IS NULL
             GROUP BY i.variant_id
        )
        SELECT v.id AS variant_id, p.title AS product_title, v.title AS variant_title,
               st.on_hand, vc.avg_cost, ls.last_sold_at
          FROM stock st
          JOIN product_variants v ON v.id = st.variant_id AND v.tenant_id = :tenant_id
          JOIN products p ON p.id = v.product_id AND p.tenant_id = :tenant_id
          LEFT JOIN variant_costs vc
            ON vc.tenant_id = :tenant_id AND vc.variant_id = st.variant_id
          LEFT JOIN last_sale ls ON ls.variant_id = st.variant_id
         WHERE st.on_hand > 0 AND (ls.last_sold_at IS NULL OR ls.last_sold_at < :cutoff)
         ORDER BY st.on_hand * COALESCE(vc.avg_cost, 0) DESC LIMIT :limit
        """,
        {"tenant_id": str(tenant_id), "cutoff": cutoff, "limit": limit},
    )
    shaped, total_value, uncosted = [], ZERO, 0
    for r in rows:
        on_hand = int(r["on_hand"] or 0)
        value = Decimal(str(r["avg_cost"] or 0)) * on_hand
        if r["avg_cost"] is None:
            uncosted += on_hand
        total_value += value
        shaped.append(
            {
                "variant_id": str(r["variant_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "on_hand": on_hand,
                "value_at_cost": _money(value) if r["avg_cost"] is not None else None,
                "last_sold_at": r["last_sold_at"].isoformat() if r["last_sold_at"] else None,
            }
        )
    return envelope(
        "dead_stock",
        since=cutoff,
        until=now,
        value=_money(total_value),
        n=sum(r["on_hand"] for r in shaped),
        rows=shaped,
        coverage=_pct(
            sum(r["on_hand"] for r in shaped) - uncosted, sum(r["on_hand"] for r in shaped)
        ),
        warnings=(
            [f"{uncosted} قطعة راكدة تكلفتها مش مسجلة، فقيمتها مش في الإجمالي."] if uncosted else []
        ),
        extra={"days": days},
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
            SELECT variant_id, SUM(GREATEST(on_hand - quarantined, 0)) AS on_hand
              FROM inventory_balances WHERE tenant_id = :tenant_id GROUP BY variant_id
        )
        SELECT v.id AS variant_id, p.title AS product_title, v.title AS variant_title,
               COALESCE(st.on_hand, 0) AS on_hand, COALESCE(s.units, 0) AS units_56d
          FROM product_variants v
          JOIN products p ON p.id = v.product_id AND p.tenant_id = v.tenant_id
          LEFT JOIN stock st ON st.variant_id = v.id
          LEFT JOIN sold s ON s.variant_id = v.id
         WHERE v.tenant_id = :tenant_id AND COALESCE(st.on_hand, 0) > 0
         ORDER BY on_hand DESC LIMIT :limit
        """,
        _params(tenant_id, since, now, limit=limit),
    )
    shaped = []
    for r in rows:
        on_hand, units = int(r["on_hand"] or 0), int(r["units_56d"] or 0)
        weeks = (Decimal(on_hand) * 8 / units).quantize(_TENTH) if units else None
        shaped.append(
            {
                "variant_id": str(r["variant_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "on_hand": on_hand,
                "units_sold_56d": units,
                "weeks_of_supply": str(weeks) if weeks is not None else None,
                "state": "not_selling" if units == 0 else "selling",
            }
        )
    return envelope(
        "weeks_of_supply",
        since=since,
        until=now,
        value=None,
        n=sum(r["units_sold_56d"] for r in shaped),
        rows=shaped,
        status="ok" if shaped else "insufficient_data",
    )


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
        """SELECT COALESCE(NULLIF(TRIM(rl.reason), ''), 'غير مسجل') AS reason,
                  SUM(rl.quantity) AS units, SUM(rl.refund_total) AS refund
             FROM pos_return_lines rl
             JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
            WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
              AND r.issued_at >= :since AND r.issued_at < :until
            GROUP BY reason ORDER BY units DESC""",
        _params(tenant_id, since, until),
    )
    by_variant = await _rows(
        session,
        """SELECT rl.variant_id, p.title AS product_title, v.title AS variant_title,
                  SUM(rl.quantity) AS units, SUM(rl.refund_total) AS refund
             FROM pos_return_lines rl
             JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
             JOIN product_variants v ON v.id = rl.variant_id AND v.tenant_id = rl.tenant_id
             JOIN products p ON p.id = v.product_id AND p.tenant_id = rl.tenant_id
            WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
              AND r.issued_at >= :since AND r.issued_at < :until
            GROUP BY rl.variant_id, p.title, v.title ORDER BY units DESC LIMIT :limit""",
        _params(tenant_id, since, until, limit=limit),
    )
    returned = sum(int(r["units"] or 0) for r in by_reason)
    small = sold < 20
    summary = await revenue_summary(session, tenant_id, since=since, until=until)
    gross = Decimal(str(summary.get("gross_revenue") or summary.get("gross") or 0))
    refunded = Decimal(str(summary.get("refunded_amount") or summary.get("refunded") or 0))
    return envelope(
        "return_rate",
        since=since,
        until=until,
        value=_pct(refunded, gross),
        n=sold,
        # Rate on few units shows WITH its n + caveat (research: never a
        # % on n=3 without the n) — refusal only when nothing was sold.
        status="ok" if sold else "insufficient_data",
        warnings=(["القطع المباعة أقل من ٢٠، فالنسبة تقريبية."] if small else [])
        + ["رفض الاستلام مش داخل في الرقم ده؛ هو مش مرتجع ولسه مش بيتسجل."],
        rows=[
            {
                "variant_id": str(r["variant_id"]),
                "product_title": r["product_title"],
                "variant_title": r["variant_title"],
                "returned_units": int(r["units"] or 0),
                "refund": _money(r["refund"]),
            }
            for r in by_variant
        ],
        extra={
            "returned_units": returned,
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
                       COALESCE(SUM(i.total), 0) AS item_revenue
                  FROM orders o LEFT JOIN order_items i
                    ON i.order_id = o.id AND i.tenant_id = o.tenant_id
                 WHERE {_SALE_ORDER}
                 GROUP BY channel
            ), returned AS (
                SELECT COALESCE(NULLIF(TRIM(o.channel), ''), 'unrecorded') AS channel,
                       SUM(rl.refund_total) AS refund
                  FROM pos_return_lines rl
                  JOIN pos_receipts r ON r.id = rl.receipt_id AND r.tenant_id = rl.tenant_id
                  JOIN orders o ON o.id = r.order_id AND o.tenant_id = rl.tenant_id
                 WHERE rl.tenant_id = :tenant_id AND r.kind = 'return'
                   AND r.issued_at >= :since AND r.issued_at < :until
                 GROUP BY channel
            )
            SELECT s.channel, s.orders, s.units,
                   s.item_revenue - COALESCE(t.refund, 0) AS net_item_revenue
              FROM sold s LEFT JOIN returned t ON t.channel = s.channel
             ORDER BY net_item_revenue DESC""",
        _params(tenant_id, since, until),
    )
    shaped = [
        {
            "channel": r["channel"],
            "orders": int(r["orders"] or 0),
            "units": int(r["units"] or 0),
            "net_item_revenue": _money(r["net_item_revenue"]),
        }
        for r in rows
    ]
    total = sum(Decimal(r["net_item_revenue"]) for r in shaped)
    for r in shaped:
        r["share_pct"] = _pct(Decimal(r["net_item_revenue"]), total)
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
    timezone: str = "Africa/Cairo",
) -> dict:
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
        f"""SELECT COALESCE(r.sold_by_user_id, s.cashier_user_id) AS cashier_id,
                   COUNT(*) AS receipts, COUNT(DISTINCT r.session_id) AS shifts,
                   SUM(o.grand_total) AS sales {base}
             GROUP BY cashier_id ORDER BY sales DESC""",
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
        extra={"chats": chats, "linked_orders": linked, "orders": orders},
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
                timezone=kwargs.get("timezone") or "Africa/Cairo",
            )
        )[metric_id]
    if metric_id == "chat_funnel":
        return await chat_funnel(session, tenant_id, since=since, until=until)
    if metric_id == "inventory_snapshot":
        from app.modules.analytics import rollups

        return await rollups.latest_snapshot_summary(session, tenant_id, since=since, until=until)
    raise KeyError(f"metric {metric_id} registered but not implemented")
