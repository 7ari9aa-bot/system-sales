"""Typed metric tool definitions for the assistant (governed analytics).

Wired into the owner assistant as the views of ONE domain tool,
``si_analytics`` (see ``ai/agents/sales_intelligence/tools.py``): the eight
reads below keep their names as the tool's ``view`` values, so the golden
questions map one-to-one, while the model is offered one analytics tool
beside the seventeen domain tools instead of eight near-duplicates of
reads it already has (best sellers, inventory, refunds...). This module
stays the plug: tool definitions as data (JSON-schema shaped, no tenant
parameter anywhere — tenant is injected server-side from the session),
async dispatch over ``metric_service``, period labelling, chart specs,
and the numeric grounding checker.

Period contract: every measured result carries BOTH windows in plain
Arabic with dates — ``period.label_ar`` for the window measured and
``comparison_period.label_ar`` for the equal window before it — so an
answer can always say «مقارنة بـ…» from facts, never from memory. The
caller resolves the window in the shop's timezone and passes it in;
``days`` alone (trailing window ending now, UTC) is the fallback for
callers with no shop context.

Grounding contract: the model may only state numbers present in tool
output (within stated rounding). ``check_grounding`` extracts numeric
claims from draft text — Western and Arabic-Indic digits — and returns
the ones no tool value supports. It is deterministic code, not a
second model, and it never rewrites the answer: the caller regenerates
or abstains.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import evidence_envelope, metric_service, registry

_DAYS = {
    "type": "integer",
    "minimum": 1,
    "maximum": 366,
    "default": 30,
    "description": "Window length in days ending now; translate the owner's words "
    "(الشهر ده، آخر أسبوع) into days and state the period in the answer.",
}
_METRIC_IDS = sorted(registry.REGISTRY)

#: The permission each view needs the asker to hold, mirroring the nearest
#: domain tool (refunds/channel money = finance, stock reads = inventory,
#: best sellers = orders). ``get_metric`` is gated per metric instead, the
#: way ``si_sales_metrics`` guards money metrics inside the read.
VIEW_PERMISSIONS: dict[str, str | None] = {
    "list_metrics": None,
    "get_metric": None,
    "compare_periods": "finance:read",
    "top_products": "orders:read",
    "variant_performance": "inventory:read",
    "dead_stock": "inventory:read",
    "return_analysis": "finance:read",
    "channel_funnel": "finance:read",
}

#: Per-metric gate for ``get_metric``: money and margin are finance, stock
#: shape is inventory, the chat funnel is conversations, order counts are
#: orders. A metric absent here FAILS CLOSED (the caller requires
#: ``finance:read``) until it is classified here — a newly registered money
#: metric must never ship ungated because this table was not updated.
METRIC_PERMISSIONS: dict[str, str] = {
    "net_sales": "finance:read",
    "net_sales_trend": "finance:read",
    "period_over_period": "finance:read",
    "orders_count": "orders:read",
    "aov": "finance:read",
    "upt": "orders:read",
    "gross_margin": "finance:read",
    "best_sellers": "orders:read",
    "most_profitable": "finance:read",
    "sell_through": "inventory:read",
    "size_curve": "inventory:read",
    "dead_stock": "inventory:read",
    "weeks_of_supply": "inventory:read",
    "return_rate": "finance:read",
    "cod_refusal_rate": "finance:read",
    "channel_sales": "finance:read",
    "branch_performance": "orders:read",
    "cashier_performance": "orders:read",
    "busy_hours": "orders:read",
    "chat_funnel": "conversations:read",
    "inventory_snapshot": "inventory:read",
    "stockout": "inventory:read",
}

TOOL_DEFINITIONS: list[dict] = [
    {
        "name": "list_metrics",
        "description": (
            "List every governed analytics metric this shop can be measured by: its exact "
            "metric_id, Arabic name, plain-Arabic definition of how it is counted, the "
            "dimensions it can be split by, and the minimum data it needs before a number "
            "is honest. Call it first when the owner asks what can be measured («تقدر "
            "تحسبلي إيه؟») or when you are unsure which metric_id answers an analytics "
            "question, instead of guessing a name the registry will refuse. It returns "
            "definitions only and measures nothing, so never quote a figure, a period or "
            "a date from it. One named figure the owner already asked for is get_metric "
            "directly, and a plain sales total is the domain sales tool, not this list. "
            "Read-only."
        ),
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_metric",
        "description": (
            "Compute ONE governed metric by its exact metric_id for the last N days: net "
            "sales, orders, average order value, gross margin, sell-through, size curve, "
            "dead stock, weeks of supply, return rate, channel sales, branch or cashier "
            "performance, busy hours, chat funnel, and the rest of the registry. The "
            "result is an honesty envelope — value, sample size n, coverage, the period "
            "and the comparison period labelled in Arabic with dates, the definition, "
            "freshness and warnings — or an explicit insufficient_data or unavailable "
            "status you relay honestly instead of inventing a number. Use it for trend, "
            "margin, rate and shape questions («هامش الربح كام؟», «المبيعات ماشية إزاي يوم "
            "بيوم؟»); a single plain sales figure is the domain sales tool. State the "
            "period, the comparison and n in the answer. Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "metric_id": {"type": "string", "enum": _METRIC_IDS},
                "days": _DAYS,
                "group_by": {"type": "string", "enum": ["category", "product"]},
                "product_id": {"type": "string", "format": "uuid"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["metric_id"],
        },
    },
    {
        "name": "compare_periods",
        "description": (
            "Net sales for the last N days against the equal window immediately before "
            "it: both totals, the money difference, the percentage change (suppressed "
            "when the earlier window has too few orders to carry a percentage), and the "
            "order count of each window, with both periods labelled in Arabic with "
            "their dates. This is the first read for «ليه المبيعات نزلت؟», «الشهر ده "
            "أحسن ولا أوحش من اللي قبله؟» and every why-did-it-move question, because "
            "the answer must name what the fall is compared with. It measures the move; "
            "it does not invent a cause the data does not show, so pair it with "
            "top_products, return_analysis or channel_funnel when the owner asks why. "
            "Always state both periods and both order counts. Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
    {
        "name": "top_products",
        "description": (
            "Two separate product rankings for the last N days, never merged into one: "
            "best sellers by units sold, and most profitable by gross profit with the "
            "cost coverage stated, because the product that sells most is often not "
            "the one that earns most. Use it for «إيه أكتر منتج بيكسبني؟» as well as "
            "«إيه الأكتر مبيعاً؟» when the question is about earning, margin or which "
            "products carry the shop; the plain best-seller list with prices and "
            "options is the domain best-sellers tool. Products whose cost is not "
            "recorded cannot claim a profit and the result says so — relay that "
            "instead of ranking them by revenue and calling it profit. State the "
            "period and how many units the ranking rests on. Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days": _DAYS,
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
        },
    },
    {
        "name": "variant_performance",
        "description": (
            "Sell-through by variant, size and colour for the last N days, with the "
            "size curve: which sizes sold, which are sitting, and which ran out, on "
            "the pinned denominator sold over sold plus on hand, with received "
            "quantities reported alongside. Pass product_id only when an earlier "
            "result named that exact product. Use it for «أنهي مقاس بيتباع أكتر؟», "
            "«اللون الأسود خلص ولا لسه؟» and reorder-shape questions; how many pieces "
            "are simply left on the shelf is the domain inventory tool. A size with "
            "nothing received and nothing sold is not a slow size, and the rows keep "
            "that apart. State the period and the units sold behind the curve. "
            "Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS, "product_id": {"type": "string", "format": "uuid"}},
        },
    },
    {
        "name": "dead_stock",
        "description": (
            "Stock that has not sold in N days (default sixty), valued at cost: the "
            "cash sitting on the shelf, product by product, with the share of it "
            "whose cost is actually recorded. Use it for «إيه البضاعة الراكدة عندي؟», "
            "«كام فلوس نايمة في المخزون؟» and clearance or discount decisions. It is "
            "not low stock and not what is about to run out — that is the domain "
            "inventory tool — and a piece with no recorded cost contributes no value "
            "to the total, which the result states rather than guessing a cost. Name "
            "the no-sale window you measured and the pieces behind the total, and "
            "never present the cost value as the price the stock would fetch. "
            "Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days_without_sale": {
                    "type": "integer",
                    "minimum": 7,
                    "maximum": 365,
                    "default": 60,
                }
            },
        },
    },
    {
        "name": "return_analysis",
        "description": (
            "The return rate for the last N days — returned units over units sold — "
            "split by variant and by the reason recorded at the till, with the refund "
            "money beside each. Use it for «نسبة المرتجعات كام وليه بترجع؟» and which "
            "product comes back most. Reasons are grouped exactly as recorded, with "
            "«غير مسجل» for returns nobody wrote a reason for; never tidy them into a "
            "cause the shop did not record. Cash-on-delivery refusal is NOT a return, "
            "is not included in this rate, and is not captured yet — say so plainly "
            "if the owner asks about refusals instead of borrowing this number. "
            "State the period and the units sold the rate rests on, especially when "
            "they are few. Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
    {
        "name": "channel_funnel",
        "description": (
            "Sales by channel for the last N days — the shop till, WhatsApp, "
            "Messenger, Instagram, the website and every other recorded channel, "
            "each with orders, units, revenue and share — plus the conversation to "
            "order funnel: how many chats started, how many orders carry the link "
            "back to their conversation, and the link coverage, because older "
            "orders were never linked and are stated as unlinked rather than "
            "guessed into a channel. Use it for «الواتساب جاب مبيعات قد إيه مقارنة "
            "بالمحل؟» and «المحادثات بتتحول لطلبات؟». Message volume per platform is "
            "the audience tool; this is money and conversion. State the period and "
            "the coverage whenever you quote the funnel. Read-only."
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
]

VIEW_NAMES: tuple[str, ...] = tuple(tool["name"] for tool in TOOL_DEFINITIONS)


def _window(days: int) -> tuple[datetime, datetime]:
    days = max(1, min(int(days or 30), 366))
    until = datetime.now(UTC)
    return until - timedelta(days=days), until


# --- Period labels ---------------------------------------------------------

_MONTHS_AR = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)


def _day_ar(moment: datetime) -> str:
    return f"{moment.day} {_MONTHS_AR[moment.month - 1]} {moment.year}"


def period_labels(since: datetime, until: datetime, *, timezone_name: str | None = None) -> dict:
    """Both windows, labelled in Arabic with dates, from the measured bounds.

    The window is half-open [since, until): an until at midnight covers up
    to the day before, and the label says that day, not the exclusive end.
    The comparison is the equal window immediately before, named as such —
    «مقارنة بـ» needs a named other side, which is the whole point.

    Dates are the SHOP's dates: the bounds arrive in UTC, and a Cairo
    midnight start is the previous UTC date, which labelled a 30-shop-day
    window «آخر 31 يوم» with a start date the shop never traded.
    """
    if timezone_name:
        from zoneinfo import ZoneInfo

        try:
            zone = ZoneInfo(timezone_name)
        except Exception:  # noqa: BLE001 - a bad zone name must not lose the label
            zone = None
        if zone is not None:
            since = since.astimezone(zone)
            until = until.astimezone(zone)
    last = (
        until - timedelta(days=1)
        if (until.hour, until.minute, until.second) == (0, 0, 0)
        else until
    )
    # Calendar days spanned, today included: a 30-day shop window ends at
    # this moment part-way through today, so its raw length is 29.x days
    # and rounding it would label it 29 — the owner asked for 30.
    days = max(1, (last.date() - since.date()).days + 1)
    prev_since, prev_until = since - (until - since), since
    prev_last = (
        prev_until - timedelta(days=1)
        if (prev_until.hour, prev_until.minute, prev_until.second) == (0, 0, 0)
        else prev_until
    )
    return {
        "current": {
            "since": since.isoformat(),
            "until": until.isoformat(),
            "days": days,
            "label_ar": f"آخر {days} يوم ({_day_ar(since)} – {_day_ar(last)})",
        },
        "comparison": {
            "since": prev_since.isoformat(),
            "until": prev_until.isoformat(),
            "days": days,
            "label_ar": f"الـ{days} يوم اللي قبلهم ({_day_ar(prev_since)} – {_day_ar(prev_last)})",
        },
    }


def _with_period_labels(
    result: Any, since: datetime, until: datetime, *, timezone_name: str | None = None
) -> Any:
    """Stamp both labelled windows onto every envelope in a dispatch result."""
    labels = period_labels(since, until, timezone_name=timezone_name)

    def stamp(node: Any) -> None:
        if isinstance(node, dict):
            if "metric_id" in node and isinstance(node.get("period"), dict):
                node["period"] = {**node["period"], **labels["current"]}
                node["comparison_period"] = dict(labels["comparison"])
                previous = node.get("previous_period")
                if isinstance(previous, dict):
                    node["previous_period"] = {**previous, **labels["comparison"]}
            else:
                for value in node.values():
                    stamp(value)
        elif isinstance(node, list):
            for value in node:
                stamp(value)

    stamp(result)
    return result


async def dispatch(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    tool_name: str,
    arguments: dict | None = None,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    timezone_name: str | None = None,
    branch_id: uuid.UUID | str | None = None,
    currency: str | None = None,
    data_as_of: datetime | None = None,
) -> dict:
    """Run one metric tool. ``tenant_id`` is the session's, never an argument.

    ``since``/``until`` are the caller's resolved window (the assistant
    resolves it in the shop's timezone); absent, the trailing ``days``
    window ending now is used, as before.

    Evidence envelope (Phase 4D, flag ``AI_V2_ANALYTICS_EVIDENCE``,
    default off = the result below is returned untouched): shadow/on
    need the shop ``timezone_name`` the window was resolved in,
    server-injected like the tenant — without it the flag-on path fails
    closed instead of labelling a shop window as UTC. Coordinator hook:
    the si_analytics caller passes ``timezone_name=period.timezone``
    (it already resolves that period) in the same batch that flips the
    flag; chat and voice share this one dispatch, so both get the same
    envelope.
    """
    args = dict(arguments or {})
    if "tenant_id" in args or "tenant" in args:
        raise ValueError("tenant is injected server-side and is not a tool argument")
    if since is None or until is None:
        since, until = _window(args.get("days", 30))
    if tool_name == "list_metrics":
        return {"registry_version": registry.REGISTRY_VERSION, "metrics": registry.catalog()}
    if tool_name == "get_metric":
        product_id = uuid.UUID(args["product_id"]) if args.get("product_id") else None
        result = await metric_service.get_metric(
            session,
            tenant_id,
            str(args["metric_id"]),
            since=since,
            until=until,
            group_by=args.get("group_by", "category"),
            product_id=product_id,
            limit=int(args.get("limit", 10)),
            days=int(args.get("days_without_sale", args.get("days", 60))),
        )
    elif tool_name == "compare_periods":
        result = await metric_service.period_over_period(
            session, tenant_id, since=since, until=until
        )
    elif tool_name == "top_products":
        result = await metric_service.top_products(
            session, tenant_id, since=since, until=until, limit=int(args.get("limit", 10))
        )
    elif tool_name == "variant_performance":
        product_id = uuid.UUID(args["product_id"]) if args.get("product_id") else None
        result = await metric_service.variant_performance(
            session, tenant_id, since=since, until=until, product_id=product_id
        )
    elif tool_name == "dead_stock":
        result = await metric_service.dead_stock(
            session, tenant_id, days=int(args.get("days_without_sale", 60)), now=until
        )
        # The dead-stock window is its own (no sale since the cutoff), so its
        # labels come from the envelope's bounds, not the trailing window.
        since = datetime.fromisoformat(result["period"]["since"])
        until = datetime.fromisoformat(result["period"]["until"])
    elif tool_name == "return_analysis":
        result = await metric_service.return_analysis(session, tenant_id, since=since, until=until)
    elif tool_name == "channel_funnel":
        result = {
            "channel_sales": await metric_service.channel_sales(
                session, tenant_id, since=since, until=until
            ),
            "chat_funnel": await metric_service.chat_funnel(
                session, tenant_id, since=since, until=until
            ),
        }
    else:
        raise KeyError(f"unknown metric tool: {tool_name}")
    labelled = _with_period_labels(result, since, until, timezone_name=timezone_name)
    mode = evidence_envelope.evidence_mode()
    if mode is evidence_envelope.EvidenceMode.OFF:
        return labelled
    filters = {"view": tool_name}
    for key in ("metric_id", "group_by", "product_id", "limit", "days_without_sale"):
        if args.get(key) is not None:
            filters[key] = args[key]
    # dead_stock measures its own no-sale window, so the caller's window
    # is not pinned as expected for it; every other view must measure
    # exactly the window the caller resolved.
    pin = tool_name != "dead_stock"
    context = evidence_envelope.EvidenceContext(
        tenant_id=tenant_id,
        timezone_name=timezone_name or "",
        filters=filters,
        as_of=data_as_of,
        branch_id=branch_id,
        currency=currency,
        expected_since=since if pin else None,
        expected_until=until if pin else None,
    )
    return evidence_envelope.maybe_wrap_result(labelled, context, mode=mode)


# --- Chart specs -----------------------------------------------------------
#
# The contract the chat renderer consumes (ChartCard's spec shape). Values
# and shares ride as strings, like every money figure on the wire; the
# frontend parses for geometry only, never for math it reports.
#
#   {"type": "chart",
#    "chart_type": "line"|"bar"|"size-strip"|"donut",
#    "title": str,            # Arabic, the metric's own name
#    "subtitle": str,         # Arabic period label (+ comparison where shown)
#    "headline": str | None,  # the envelope value, as a string
#    "headline_unit": ...,    # the headline's OWN unit (may differ!)
#    "headline_label_ar": str,
#    "unit": "currency"|"percent"|"count"|"weeks",  # the POINTS' unit
#    "unit_label_ar": str | None,  # e.g. قطعة for a count of pieces
#    "points": [{"label": str, "value": str, "share": str | None}, ...],
#    "n": int, "coverage": str | None,
#    "basis_label": str,      # plain-Arabic calculation basis, always
#    "warnings": [str, ...]}

_CHART_POINT_CAP = 12


def _points(rows: list[dict], label_key: str, value_key: str, *, share_of: bool = False):
    shaped = []
    for row in rows[:_CHART_POINT_CAP]:
        value = row.get(value_key)
        label = row.get(label_key)
        if value is None or label is None or str(label).strip() == "":
            continue
        shaped.append(
            {
                "label": str(label),
                "value": str(value),
                "share": str(row["share_pct"]) if row.get("share_pct") is not None else None,
            }
        )
    if share_of and shaped and all(p["share"] is None for p in shaped):
        total = sum(Decimal(p["value"]) for p in shaped)
        if total > 0:
            for point in shaped:
                point["share"] = str(
                    (Decimal(point["value"]) * 100 / total).quantize(Decimal("0.1"))
                )
    return shaped


_WIRE_UNIT = {"money": "currency", "pct": "percent"}


def _spec(
    kind: str,
    envelope: dict,
    points: list[dict],
    *,
    point_unit: str,
    unit_label_ar: str | None = None,
    subtitle: str | None = None,
):
    """One chart block. ``point_unit`` is REQUIRED and describes the points.

    It is never derived from the envelope unit: the envelope unit is the
    HEADLINE's unit, and the two differ exactly where it matters —
    period_over_period's headline is a % change while its points are net
    sales in money (live 2026-12-09: bars read 450%/0%), return_rate's
    headline is a % while its points are returned units, size_curve's
    points are units sold. The headline rides with its own unit and
    Arabic label so a renderer can show it labelled, never borrowed.
    """
    if len(points) < 2:
        return None
    period = envelope.get("period") or {}
    headline_unit = _WIRE_UNIT.get(envelope.get("unit"), envelope.get("unit") or "count")
    return {
        "type": "chart",
        "chart_type": kind,
        "title": envelope.get("name_ar") or envelope.get("metric_id") or "",
        "subtitle": subtitle or period.get("label_ar") or "",
        "headline": (str(envelope["value"]) if envelope.get("value") is not None else None),
        "headline_unit": headline_unit,
        "headline_label_ar": envelope.get("name_ar") or "",
        "unit": point_unit,
        "unit_label_ar": unit_label_ar,
        "points": points,
        "n": envelope.get("n") or 0,
        "coverage": envelope.get("coverage"),
        "basis_label": envelope.get("basis_ar") or envelope.get("basis_label") or "",
        "warnings": list(envelope.get("warnings") or []),
    }


def _envelope_chart(envelope: dict) -> dict | None:
    """The chart one envelope's rows support, or None when they support none."""
    metric_id = envelope.get("metric_id")
    rows = envelope.get("rows") or []
    if metric_id == "net_sales_trend":
        return _spec("line", envelope, _points(rows, "date", "net"), point_unit="currency")
    if metric_id == "period_over_period":
        labels = period_labels(
            datetime.fromisoformat(envelope["period"]["since"]),
            datetime.fromisoformat(envelope["period"]["until"]),
        )
        points = [
            {"label": "الفترة دي", "value": str(envelope.get("current_net")), "share": None},
            {
                "label": "الفترة اللي قبلها",
                "value": str(envelope.get("previous_net")),
                "share": None,
            },
        ]
        if envelope.get("current_net") is None or envelope.get("previous_net") is None:
            return None
        return _spec(
            "bar",
            envelope,
            points,
            point_unit="currency",  # points are net sales money; headline is the % change
            subtitle=(
                f"{labels['current']['label_ar']} مقارنة بـ{labels['comparison']['label_ar']}"
            ),
        )
    if metric_id == "channel_sales":
        return _spec(
            "donut", envelope, _points(rows, "channel", "net_item_revenue"), point_unit="currency"
        )
    if metric_id == "size_curve":
        return _spec(
            "size-strip",
            envelope,
            _points(envelope.get("by_size") or [], "label", "units_sold"),
            point_unit="count",
            unit_label_ar="قطعة",
        )
    if metric_id == "best_sellers":
        return _spec(
            "bar",
            envelope,
            _points(rows, "title", "units", share_of=True),
            point_unit="count",
            unit_label_ar="قطعة",
        )
    if metric_id == "most_profitable":
        return _spec("bar", envelope, _points(rows, "title", "gross_profit"), point_unit="currency")
    if metric_id == "gross_margin":
        return _spec("bar", envelope, _points(rows, "label", "margin_pct"), point_unit="percent")
    if metric_id == "sell_through":
        return _spec(
            "bar",
            envelope,
            _points(rows, "product_title", "sell_through_pct"),
            point_unit="percent",
        )
    if metric_id == "dead_stock":
        return _spec(
            "bar", envelope, _points(rows, "product_title", "value_at_cost"), point_unit="currency"
        )
    if metric_id == "return_rate":
        return _spec(
            "bar",
            envelope,
            _points(envelope.get("by_reason") or [], "reason", "units", share_of=True),
            point_unit="count",  # points are returned units; headline is the rate %
            unit_label_ar="قطعة",
        )
    if metric_id == "branch_performance":
        return _spec("bar", envelope, _points(rows, "branch_name", "sales"), point_unit="currency")
    if metric_id == "weeks_of_supply":
        return _spec(
            "bar",
            envelope,
            _points(rows, "product_title", "weeks_of_supply"),
            point_unit="weeks",
            unit_label_ar="أسبوع",
        )
    return None


def chart_for(tool_name: str, result: Any) -> dict | None:
    """The one chart a dispatch result earns, chosen by the read's own shape.

    Never by keywords in the question: the view the model called and the
    rows that read measured decide, exactly like the evidence cards.
    """
    if not isinstance(result, dict):
        return None
    if "metric_id" in result:
        return _envelope_chart(result)
    # Multi-envelope reads chart their headline half: best sellers over
    # profit, the size curve over per-variant rows, channels over funnel.
    for key in ("best_sellers", "size_curve", "channel_sales", "sell_through"):
        envelope = result.get(key)
        if isinstance(envelope, dict):
            chart = _envelope_chart(envelope)
            if chart is not None:
                return chart
    return None


# --- Numeric grounding checker -------------------------------------------

_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_NUMBER_RE = re.compile(r"-?\d[\d,٬]*(?:\.\d+)?")


def _tool_numbers(payload: Any, out: set[Decimal]) -> None:
    if isinstance(payload, dict):
        for value in payload.values():
            _tool_numbers(value, out)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _tool_numbers(value, out)
    elif isinstance(payload, bool):
        return
    elif isinstance(payload, (int, float, Decimal)):
        out.add(Decimal(str(payload)))
    elif isinstance(payload, str):
        try:
            out.add(Decimal(payload.replace(",", "")))
        except InvalidOperation:
            pass


def check_grounding(answer_text: str, tool_payloads: list[Any]) -> dict:
    """Every number in the draft must exist in a tool result (rounding-tolerant).

    A claim matches when it equals a tool value, or equals that value
    rounded to the claim's own precision (e.g. tool 1234.56, claim 1235
    or 1234.6). Period lengths the model was told (days) should be part
    of the payload the caller passes. Returns ungrounded claims verbatim.
    """
    supported: set[Decimal] = set()
    for payload in tool_payloads:
        _tool_numbers(payload, supported)
    text = answer_text.translate(_ARABIC_INDIC)
    ungrounded: list[str] = []
    claims: list[str] = []
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0).replace(",", "").replace("٬", "")
        try:
            claim = Decimal(raw)
        except InvalidOperation:
            continue
        claims.append(match.group(0))
        places = -claim.as_tuple().exponent if claim.as_tuple().exponent < 0 else 0
        quantum = Decimal(1).scaleb(-places)
        if any(claim == value or claim == value.quantize(quantum) for value in supported):
            continue
        ungrounded.append(match.group(0))
    return {"ok": not ungrounded, "claims": claims, "ungrounded": ungrounded}
