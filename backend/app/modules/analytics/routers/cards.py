"""Cards API — the governed P0 metrics for the analytics page.

One payload, every card the same honesty envelope (value + n + coverage
+ period + definition + freshness, or an explicit insufficient-data
state). Tenant comes from the session; no request parameter can name
another tenant.
"""

from __future__ import annotations

import asyncio
import calendar
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.db import bind_tenant
from app.modules.analytics import metric_service, registry, schemas
from app.modules.analytics.services._common import tenant_timezone
from app.modules.analytics.timekit import resolve_timezone

from ._deps import TenantCtxDep, router

Days = Annotated[int, Query(ge=1, le=366, description="Window length in days, ending now")]


def _window(days: int, now: datetime | None = None) -> tuple[datetime, datetime]:
    until = now or datetime.now(UTC)
    return until - timedelta(days=days), until


def resolve_window(
    period: str | None,
    days: int,
    tz_name: str,
    *,
    custom_since: date | None = None,
    custom_until: date | None = None,
    now: datetime | None = None,
) -> tuple[datetime, datetime, datetime, datetime, str]:
    """(since, until, prev_since, prev_until, comparison_code) in UTC.

    Period boundaries are merchant-local days. Comparison rules (research):
    today -> same weekday last week up to the same hour (never vs a full
    yesterday); month -> previous month up to the same elapsed time;
    everything else -> the equal-length window immediately before.
    """
    zone = ZoneInfo(tz_name)
    now = now or datetime.now(UTC)
    local_now = now.astimezone(zone)

    def local_midnight(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, tzinfo=zone).astimezone(UTC)

    if period == "today":
        since = local_midnight(local_now.date())
        return since, now, since - timedelta(days=7), now - timedelta(days=7), "same_weekday"
    if period == "month":
        since = local_midnight(local_now.date().replace(day=1))
        prev_last = since.astimezone(zone).date() - timedelta(days=1)
        prev_since = local_midnight(prev_last.replace(day=1))
        prev_days = calendar.monthrange(
            prev_since.astimezone(zone).year, prev_since.astimezone(zone).month
        )[1]
        prev_until = min(prev_since + (now - since), prev_since + timedelta(days=prev_days))
        return since, now, prev_since, prev_until, "previous_period"
    if period == "custom":
        if custom_since is None or custom_until is None or custom_until < custom_since:
            raise HTTPException(status_code=422, detail="custom period needs since<=until dates")
        if (custom_until - custom_since).days > 365:
            raise HTTPException(status_code=422, detail="custom period is at most 366 days")
        since = local_midnight(custom_since)
        until = local_midnight(custom_until + timedelta(days=1))
        length = until - since
        return since, until, since - length, since, "previous_period"
    if period in ("7d", "30d", "90d"):
        # Merchant calendar days, today included: "آخر ٧ أيام" is exactly 7
        # dates on the chart. A rolling now-7d window spans 8 merchant dates
        # (partial first + partial today), which read as a broken axis live.
        # The comparison is the same elapsed slice of the previous block.
        span = int(period[:-1])
        since = local_midnight(local_now.date() - timedelta(days=span - 1))
        return (
            since,
            now,
            since - timedelta(days=span),
            now - timedelta(days=span),
            "previous_period",
        )
    if period is not None:
        raise HTTPException(status_code=422, detail="period must be today|7d|30d|90d|month|custom")
    since, until = _window(days, now=now)
    return since, until, since - (until - since), since, "previous_period"


@router.get("/catalog", response_model=schemas.MetricCatalogOut)
async def metric_catalog(ctx: TenantCtxDep) -> dict[str, Any]:
    """The governed metric registry: Arabic name/definition/formula/min-n."""
    return {"registry_version": registry.REGISTRY_VERSION, "items": registry.catalog()}


@router.get("/cards", response_model=schemas.AnalyticsCardsOut)
async def analytics_cards(
    ctx: TenantCtxDep,
    days: Days = 30,
    period: Annotated[
        str | None, Query(description="today|7d|30d|90d|month|custom (analytics pages)")
    ] = None,
    since_date: Annotated[date | None, Query(alias="since", description="custom start day")] = None,
    until_date: Annotated[date | None, Query(alias="until", description="custom end day")] = None,
) -> dict[str, Any]:
    """All P0 cards for the window, from the single metric service.

    ``cards`` is the envelope dict keyed by metric id; ``items`` is the
    same numbers in the cards-page shape (7 cards, page order). The
    redesign payload adds ``previous`` (comparison-window envelopes for
    KPI deltas + dashed series), ``annotations`` and ranked ``insights``.
    """
    session, tenant_id = ctx.session, ctx.tenant_id
    tz_name = str(resolve_timezone(None, tenant_timezone=await tenant_timezone(session, tenant_id)))
    since, until, prev_since, prev_until, comparison_code = resolve_window(
        period, days, tz_name, custom_since=since_date, custom_until=until_date
    )
    # Calendar days the window spans (7d = 7 dates incl. partial today).
    days = (
        int(period[:-1])
        if period in ("7d", "30d", "90d")
        else max(1, (until - since).days + (1 if period in ("today", "month") else 0))
    )
    # The ~18 metric computations are independent read-only queries.
    # Awaited one-by-one on the request session they serialised into the
    # analytics page's whole data wait (loading-root round); they now run
    # concurrently, each on its own session (one AsyncSession cannot run
    # concurrent statements), bounded so one cards request cannot drain
    # the connection pool (pool_size + max_overflow per process).
    # chat_funnel / inventory_snapshot stay: the payload contract pins
    # every P0 metric (test_cards_payload_covers_p0), and parallelised
    # they no longer add serial latency.
    jobs: list[tuple[str, str | None, Any]] = [
        (
            "cards",
            None,
            lambda s: metric_service.sales_summary(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            "net_sales_trend",
            lambda s: metric_service.net_sales_trend(
                s, tenant_id, since=since, until=until, timezone=tz_name
            ),
        ),
        (
            "cards",
            "period_over_period",
            lambda s: metric_service.period_over_period(
                s, tenant_id, since=since, until=until, prev_since=prev_since, prev_until=prev_until
            ),
        ),
        (
            "cards",
            None,
            lambda s: metric_service.top_products(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            "gross_margin",
            lambda s: metric_service.gross_margin(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            None,
            lambda s: metric_service.variant_performance(s, tenant_id, since=since, until=until),
        ),
        ("cards", "dead_stock", lambda s: metric_service.dead_stock(s, tenant_id)),
        ("cards", "weeks_of_supply", lambda s: metric_service.weeks_of_supply(s, tenant_id)),
        (
            "cards",
            "return_rate",
            lambda s: metric_service.return_analysis(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            "cod_refusal_rate",
            lambda s: metric_service.get_metric(
                s, tenant_id, "cod_refusal_rate", since=since, until=until
            ),
        ),
        (
            "cards",
            "channel_sales",
            lambda s: metric_service.channel_sales(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            None,
            lambda s: metric_service.branch_cashier(
                s, tenant_id, since=since, until=until, timezone=tz_name
            ),
        ),
        (
            "cards",
            "chat_funnel",
            lambda s: metric_service.chat_funnel(s, tenant_id, since=since, until=until),
        ),
        (
            "cards",
            "inventory_snapshot",
            lambda s: metric_service.get_metric(
                s, tenant_id, "inventory_snapshot", since=since, until=until
            ),
        ),
        (
            "previous",
            None,
            lambda s: metric_service.sales_summary(
                s, tenant_id, since=prev_since, until=prev_until
            ),
        ),
        (
            "previous",
            "gross_margin",
            lambda s: metric_service.gross_margin(s, tenant_id, since=prev_since, until=prev_until),
        ),
        (
            "previous",
            "return_rate",
            lambda s: metric_service.return_analysis(
                s, tenant_id, since=prev_since, until=prev_until
            ),
        ),
        (
            "previous",
            "net_sales_trend",
            lambda s: metric_service.net_sales_trend(
                s, tenant_id, since=prev_since, until=prev_until, timezone=tz_name
            ),
        ),
        (
            "orders",
            None,
            lambda s: metric_service.recent_orders(s, tenant_id, since=since, until=until),
        ),
    ]
    buckets = await _run_metric_jobs(ctx, jobs)
    cards: dict[str, Any] = buckets["cards"]
    previous: dict[str, Any] = buckets["previous"]
    return {
        "period": {
            "since": since.isoformat(),
            "until": until.isoformat(),
            "days": days,
            "code": period or f"{days}d",
        },
        "comparison": {
            "since": prev_since.isoformat(),
            "until": prev_until.isoformat(),
            "code": comparison_code,
        },
        "timezone": tz_name,
        "freshness": datetime.now(UTC).isoformat(),
        "currency": cards["net_sales"].get("currency"),
        "cards": cards,
        "previous": previous,
        "orders": buckets["orders"],
        "annotations": metric_service.islamic_annotations(since, until),
        "insights": metric_service.rank_insights(cards, previous),
        "items": frontend_cards(cards),
    }


# Bounded fan-out: enough to overlap the metric queries, small enough
# that a few concurrent cards requests cannot starve the pool for the
# rest of the API.
_METRIC_CONCURRENCY = 6


def _sibling_session_factory(session: Any) -> async_sessionmaker | None:
    """A factory for sibling sessions on the request session's engine.

    None when the session is bound to a single connection/transaction
    (tests seed inside one rolled-back transaction): sibling sessions
    could not see that transaction's rows, so those callers keep the
    serial path on the session they handed in. Production request
    sessions are engine-bound, and every row the metrics read was
    committed before the request started.
    """
    bind = session.get_bind() if hasattr(session, "get_bind") else None
    if isinstance(bind, AsyncEngine):
        return async_sessionmaker(bind, expire_on_commit=False)
    return None


async def _run_metric_jobs(ctx: Any, jobs: list[tuple[str, str | None, Any]]) -> dict[str, Any]:
    """Run metric jobs, merging dict results into named buckets.

    A job is (bucket, key, factory): key None means the factory returns
    a dict merged into the bucket; otherwise its return value is stored
    under bucket[key] (the "orders" bucket is a bare list). Results are
    merged in job order, so the payload is identical to the serial
    version regardless of completion order.
    """
    factory = _sibling_session_factory(ctx.session)
    if factory is None:
        results = [await job(ctx.session) for _, _, job in jobs]
    else:
        semaphore = asyncio.Semaphore(_METRIC_CONCURRENCY)

        async def run(job: Any) -> Any:
            async with semaphore, factory() as session:
                await bind_tenant(
                    session,
                    ctx.tenant_id,
                    workspace_id=getattr(ctx, "workspace_id", None),
                    location_id=getattr(ctx, "location_id", None),
                )
                return await job(session)

        results = await asyncio.gather(*(run(job) for _, _, job in jobs))
    buckets: dict[str, Any] = {"cards": {}, "previous": {}, "orders": []}
    for (bucket, key, _), result in zip(jobs, results, strict=True):
        if bucket == "orders":
            buckets["orders"] = result
        elif key is None:
            buckets[bucket].update(result)
        else:
            buckets[bucket][key] = result
    return buckets


@router.get("/metric/{metric_id}", response_model=schemas.MetricEnvelopeOut)
async def one_metric(
    ctx: TenantCtxDep,
    metric_id: str,
    days: Days = 30,
    group_by: Annotated[str | None, Query(description="gross_margin: category|product")] = None,
    product_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 10,
) -> dict[str, Any]:
    """One governed metric by registry id (drill-downs, assistant parity)."""
    since, until = _window(days)
    kwargs: dict[str, Any] = {"limit": limit}
    if group_by is not None:
        kwargs["group_by"] = group_by
    if product_id is not None:
        kwargs["product_id"] = product_id
    try:
        return await metric_service.get_metric(
            ctx.session, ctx.tenant_id, metric_id, since=since, until=until, **kwargs
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown metric: {metric_id}") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _fe_card(card_id: str, env: dict, **overrides: Any) -> dict:
    """Frontend cards-page shape, derived from the same envelope (no new math)."""
    card = {
        "id": card_id,
        "value": env.get("value"),
        "unit": {"money": "currency", "pct": "percent"}.get(env.get("unit"), "count"),
        "n": env.get("n"),
        "coverage": env.get("coverage"),
        "definition": env.get("definition_ar"),
        "basis_ar": env.get("basis_ar") or "",
        "basis_label": env.get("basis_label") or env.get("basis_ar") or "",
        "freshness": (env.get("freshness") or {}).get("as_of"),
        "warnings": env.get("warnings") or [],
        "status": "ok" if env.get("status") == "ok" else "insufficient",
        "series": [],
        "rows": [],
    }
    card.update(overrides)
    if card.get("value") is None:
        # A card whose headline number cannot be computed is insufficient
        # even when its source envelope had rows (e.g. channel share on
        # zero revenue) — the page must teach, not render a blank value.
        card["status"] = "insufficient"
    return card


def frontend_cards(cards: dict[str, Any]) -> list[dict]:
    """The 7 cards-page cards, in page order, from the envelope dict."""
    from decimal import Decimal

    pop = cards["period_over_period"]
    trend = cards["net_sales_trend"]
    margin = cards["gross_margin"]
    sell = cards["sell_through"]
    dead = cards["dead_stock"]
    returns = cards["return_rate"]
    channel = cards["channel_sales"]
    curve = cards["size_curve"]

    by_product: dict[str, dict] = {}
    for row in sell["rows"]:
        bucket = by_product.setdefault(
            row["product_title"], {"label": row["product_title"], "sold": 0, "on_hand": 0}
        )
        bucket["sold"] += row["units_sold"]
        bucket["on_hand"] += row["on_hand"]
    sell_rows = [
        {
            "label": b["label"],
            "value": round(100 * b["sold"] / (b["sold"] + b["on_hand"]), 1)
            if b["sold"] + b["on_hand"]
            else None,
        }
        for b in sorted(by_product.values(), key=lambda b: -b["sold"])[:10]
    ]
    refund_total = Decimal(str(returns.get("refunded") or 0)) or sum(
        Decimal(r["refund"]) for r in returns.get("by_reason", [])
    )
    sizes = curve.get("by_size") or []
    colours = curve.get("by_colour") or []
    return [
        _fe_card(
            "net_sales",
            cards["net_sales"],
            comparison={
                "delta_pct": pop.get("value"),
                "delta_abs": pop.get("delta"),
                "value": pop.get("previous_net"),
            },
            series=[{"label": r["date"], "value": r["net"]} for r in trend["rows"]],
        ),
        _fe_card(
            "gross_profit",
            margin,
            value=margin.get("gross_profit"),
            unit="currency",
            secondary_value=margin.get("value"),
            secondary_unit="percent",
            rows=[
                {"label": r["label"], "value": r["gross_profit"]}
                for r in margin["rows"]
                if r["gross_profit"] is not None
            ],
        ),
        _fe_card(
            "orders_aov",
            cards["orders_count"],
            unit="count",
            secondary_value=cards["aov"].get("value"),
            secondary_unit="currency",
            warnings=cards["aov"].get("warnings") or [],
            series=[{"label": r["date"], "value": r.get("orders", 0)} for r in trend["rows"]],
        ),
        _fe_card(
            "sell_through",
            sell,
            secondary_value=dead.get("value"),
            secondary_unit="currency",
            rows=sell_rows,
        ),
        _fe_card(
            "returns",
            returns,
            secondary_value=str(refund_total),
            secondary_unit="currency",
            points_unit="count",  # rows are returned units per reason, not %
            rows=[
                {"label": r["reason"], "value": r["units"]} for r in returns.get("by_reason", [])
            ],
        ),
        _fe_card(
            "channel_split",
            channel,
            value=channel["rows"][0]["share_pct"] if channel["rows"] else None,
            unit="percent",
            rows=[
                {"label": r["channel"], "value": r["net_item_revenue"], "share": r["share_pct"]}
                for r in channel["rows"]
            ],
        ),
        _fe_card(
            "size_colour_mover",
            curve,
            value=sizes[0]["units_sold"] if sizes else None,
            unit="count",
            rows=[{"label": r["label"], "value": r["units_sold"]} for r in sizes],
            size_rows=[
                {"label": r["label"], "value": r["units_sold"], "on_hand": r["on_hand"]}
                for r in sizes
            ],
            colour_rows=[
                {"label": r["label"], "value": r["units_sold"], "on_hand": r["on_hand"]}
                for r in colours
            ],
        ),
    ]
