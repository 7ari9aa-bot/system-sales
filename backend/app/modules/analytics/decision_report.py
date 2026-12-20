"""The decision report — owner numbers assembled as decisions, one ``as_of``.

Every figure here is read from its single owner, never recomputed:
sales/orders/AOV/comparison/margin/dead-stock/stockout from
``metric_service`` envelopes, low/out bands from ``stock_health`` (the
stock view aggregate), low-stock rows from ``low_stock_alerts`` (the one
low-stock definition), inventory value from
``ValuationService.calculate_valuation`` (moving average, FIFO fallback,
unpriced units named). This module only assembles and ranks what needs
action; if a number cannot be supported it arrives as its owner's
``insufficient_data``/``unavailable`` envelope, and demand during a
stockout — captured nowhere — is stated unavailable rather than
estimated. No forecast, no black box: every action row is a real count
the merchant can open and verify.

The report ``as_of`` is stamped when assembly finishes; durations are
measured at their owner's read instant, and blocks with their own
owner stamp (health bands, inventory value) state it beside the
figure.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import metric_service, registry
from app.modules.analytics import service as analytics_service
from app.modules.analytics.metric_service import POP_MIN_BASE_ORDERS

_LOW_STOCK_ROW_LIMIT = 20


def _margin_block(
    current: dict, previous: dict, *, current_orders: int, previous_orders: int
) -> dict:
    """Margin now vs the comparison window, under the comparison gate.

    The delta (and the margin_down action built on it) needs the same
    minimum orders as every period comparison: one piece sold at a
    discount is not a margin trend. Under the gate both margins still
    show; only the verdict is withheld, with the counts stated.
    """
    cur = current.get("value")
    prev = previous.get("value")
    gated = min(current_orders, previous_orders) < POP_MIN_BASE_ORDERS
    block = {
        "current": current,
        "previous": previous,
        "delta_pp": None,
        "direction": None,
        "gated": gated,
        "min_orders": POP_MIN_BASE_ORDERS,
        "current_orders": current_orders,
        "previous_orders": previous_orders,
    }
    if cur is None or prev is None or gated:
        return block
    # Direction follows the ROUNDED delta the page prints: a -0.04pp
    # move renders "-0.0" and used to raise a margin_down action for a
    # change smaller than the displayed precision. Sub-0.05pp is flat.
    delta = (Decimal(str(cur)) - Decimal(str(prev))).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    if delta == 0:
        delta = abs(delta)  # never "-0.0"
    block["delta_pp"] = str(delta)
    block["direction"] = "down" if delta < 0 else "up" if delta > 0 else "flat"
    return block


def _inventory_value_block(valuation: dict, *, as_of: datetime) -> dict:
    """Stock value on the valuation owner's basis, unpriced units named.

    A shelf whose every unit is unpriced has no honest value: ``null``
    with the reason, never a flattering ``0.00``. A partly priced shelf
    shows its priced value WITH the unpriced count beside it.
    """
    units = int(valuation.get("total_quantity") or 0)
    unpriced = int(valuation.get("unpriced_quantity") or 0)
    total = Decimal(str(valuation.get("total_valuation") or 0))
    if units > 0 and unpriced >= units:
        return {
            "status": "unavailable",
            "value": None,
            "units": units,
            "unpriced_units": unpriced,
            "basis_ar": "قيمة المخزون بسعر التكلفة",
            "reason_ar": "لا توجد تكلفة مسجلة لوحدات المخزون، فلا تظهر قيمة تقديرية.",
            "as_of": as_of.isoformat(),
        }
    return {
        "status": "ok",
        "value": str(total.quantize(Decimal("0.01"))),
        "units": units,
        "unpriced_units": unpriced,
        "basis_ar": "قيمة المخزون بسعر التكلفة (المتوسط المتحرك، والوحدات بلا تكلفة مذكورة منفصلة)",
        "reason_ar": None,
        "as_of": as_of.isoformat(),
    }


def _actions(
    *,
    stockout_env: dict,
    low_stock_shelves: int,
    dead_env: dict,
    margin: dict,
) -> list[dict]:
    """What needs action, ranked: empty shelves first, then near-empty,
    then tied-up dead stock, then a falling margin. Counts only — the
    page renders the words, so both languages stay in the dictionary."""
    actions: list[dict] = []
    open_episodes = int(stockout_env.get("open_count") or 0)
    if open_episodes > 0:
        actions.append(
            {
                "code": "stockout_open",
                "severity": "high",
                "count": open_episodes,
                "grain": "branch_shelf",
                "href": "/cashier/inventory",
            }
        )
    # One grain for "close to running out": branch shelves, the grain
    # of the low-stock rows below (a variant low at two branches is two
    # shelves to act on; a variant with one piece here and a hundred
    # there still has a shelf about to empty). The health bands keep
    # their variant grain and are labelled as such where they appear.
    if low_stock_shelves > 0:
        actions.append(
            {
                "code": "low_stock",
                "severity": "medium",
                "count": low_stock_shelves,
                "grain": "branch_shelf",
                "href": "/cashier/inventory",
            }
        )
    dead_value = dead_env.get("value")
    if dead_value is not None and Decimal(str(dead_value)) > 0:
        actions.append(
            {
                "code": "dead_stock",
                "severity": "medium",
                "count": int(dead_env.get("n") or 0),
                "value": str(dead_value),
                "href": "/analytics/dead-stock",
            }
        )
    if margin.get("direction") == "down":
        actions.append(
            {
                "code": "margin_down",
                "severity": "medium",
                "count": 1,
                "delta_pp": margin.get("delta_pp"),
                "href": "/analytics/profit",
            }
        )
    zero_without = int(stockout_env.get("zero_without_episode") or 0)
    if zero_without > 0:
        actions.append(
            {
                "code": "zero_without_episode",
                "severity": "info",
                "count": zero_without,
                "grain": "branch_shelf",
                "href": "/cashier/inventory",
            }
        )
    return actions


async def decision_report(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    since: datetime,
    until: datetime,
    prev_since: datetime,
    prev_until: datetime,
    period_code: str,
    comparison_code: str,
    timezone_name: str,
    currency: str,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the report for one window and its comparison window.

    ``as_of`` pins the whole report to one instant (tests). On the
    real route it is None: each owner measures durations at its own
    read instant and the report stamp is taken when assembly
    finishes, so «الأرقام حتى» never predates a figure under it and
    an episode opened mid-assembly is never dated after the stamp.
    """

    summary = await metric_service.sales_summary(session, tenant_id, since=since, until=until)
    comparison = await metric_service.period_over_period(
        session,
        tenant_id,
        since=since,
        until=until,
        prev_since=prev_since,
        prev_until=prev_until,
    )
    margin_current = await metric_service.gross_margin(session, tenant_id, since=since, until=until)
    margin_previous = await metric_service.gross_margin(
        session, tenant_id, since=prev_since, until=prev_until
    )
    margin = _margin_block(
        margin_current,
        margin_previous,
        current_orders=int(comparison.get("current_orders") or 0),
        previous_orders=int(comparison.get("previous_orders") or 0),
    )
    dead = await metric_service.dead_stock(session, tenant_id, now=as_of)
    stockout_env = await metric_service.stockouts(
        session, tenant_id, since=since, until=until, now=as_of
    )
    # stock_health stamps its own as_of; the report's as_of is the window
    # close. Both are stated, neither is overwritten with the other.
    health = await analytics_service.stock_health(session, tenant_id)

    # Function-scope imports, the marketing _canonical pattern: these are
    # the inventory owners, read here and nowhere re-derived.
    from app.modules.inventory.services import InventoryReportingService, ValuationService

    alerts = await InventoryReportingService.low_stock_alerts(session, tenant_id)
    # "About to run out" is the low band only; empty shelves are the
    # stockout section above, never counted twice in two actions.
    low_rows = [row for row in alerts if int(row.get("available") or 0) > 0]
    low_rows.sort(key=lambda row: -int(row.get("deficit") or 0))
    valuation = await ValuationService.calculate_valuation(session, tenant_id)
    final_as_of = as_of or datetime.now(UTC)

    return {
        "as_of": final_as_of.isoformat(),
        "timezone": timezone_name,
        "currency": currency,
        "registry_version": registry.REGISTRY_VERSION,
        "period": {
            "since": since.isoformat(),
            "until": until.isoformat(),
            "code": period_code,
        },
        "comparison": {
            "since": prev_since.isoformat(),
            "until": prev_until.isoformat(),
            "code": comparison_code,
        },
        "actions": _actions(
            stockout_env=stockout_env,
            low_stock_shelves=len(low_rows),
            dead_env=dead,
            margin=margin,
        ),
        "headline": {
            "net_sales": summary["net_sales"],
            "orders_count": summary["orders_count"],
            "aov": summary["aov"],
            "period_over_period": comparison,
        },
        "margin": margin,
        "stock": {
            # Health bands count VARIANTS across branches; the
            # low-stock rows and the action count branch SHELVES.
            # Both grains are labelled so the two numbers never read
            # as contradicting each other.
            "health": {**health, "grain": "variant"},
            "stockout": stockout_env,
            "low_stock_rows": low_rows[:_LOW_STOCK_ROW_LIMIT],
            "low_stock_rows_total": len(low_rows),
            "low_stock_grain": "branch_shelf",
            "inventory_value": _inventory_value_block(valuation, as_of=final_as_of),
        },
        "dead_stock": dead,
        "demand_during_stockout": {
            "status": "unavailable",
            "value": None,
            "reason_ar": (
                "طلبات العملاء أثناء النفاد غير مسجلة في النظام، فلا يظهر عددها ولا يُقدَّر."
            ),
        },
    }
