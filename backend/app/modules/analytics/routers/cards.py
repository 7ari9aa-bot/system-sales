"""Cards API — the governed P0 metrics for the analytics page.

One payload, every card the same honesty envelope (value + n + coverage
+ period + definition + freshness, or an explicit insufficient-data
state). Tenant comes from the session; no request parameter can name
another tenant.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import HTTPException, Query

from app.modules.analytics import metric_service, registry, schemas

from ._deps import TenantCtxDep, router

Days = Annotated[int, Query(ge=1, le=366, description="Window length in days, ending now")]


def _window(days: int) -> tuple[datetime, datetime]:
    until = datetime.now(UTC)
    return until - timedelta(days=days), until


@router.get("/catalog", response_model=schemas.MetricCatalogOut)
async def metric_catalog(ctx: TenantCtxDep) -> dict[str, Any]:
    """The governed metric registry: Arabic name/definition/formula/min-n."""
    return {"registry_version": registry.REGISTRY_VERSION, "items": registry.catalog()}


@router.get("/cards", response_model=schemas.AnalyticsCardsOut)
async def analytics_cards(ctx: TenantCtxDep, days: Days = 30) -> dict[str, Any]:
    """All P0 cards for the window, from the single metric service."""
    since, until = _window(days)
    session, tenant_id = ctx.session, ctx.tenant_id
    cards: dict[str, Any] = {}
    cards.update(await metric_service.sales_summary(session, tenant_id, since=since, until=until))
    cards["net_sales_trend"] = await metric_service.net_sales_trend(
        session, tenant_id, since=since, until=until
    )
    cards["period_over_period"] = await metric_service.period_over_period(
        session, tenant_id, since=since, until=until
    )
    cards.update(await metric_service.top_products(session, tenant_id, since=since, until=until))
    cards["gross_margin"] = await metric_service.gross_margin(
        session, tenant_id, since=since, until=until
    )
    cards.update(
        await metric_service.variant_performance(session, tenant_id, since=since, until=until)
    )
    cards["dead_stock"] = await metric_service.dead_stock(session, tenant_id)
    cards["weeks_of_supply"] = await metric_service.weeks_of_supply(session, tenant_id)
    cards["return_rate"] = await metric_service.return_analysis(
        session, tenant_id, since=since, until=until
    )
    cards["cod_refusal_rate"] = await metric_service.get_metric(
        session, tenant_id, "cod_refusal_rate", since=since, until=until
    )
    cards["channel_sales"] = await metric_service.channel_sales(
        session, tenant_id, since=since, until=until
    )
    cards.update(await metric_service.branch_cashier(session, tenant_id, since=since, until=until))
    cards["chat_funnel"] = await metric_service.chat_funnel(
        session, tenant_id, since=since, until=until
    )
    cards["inventory_snapshot"] = await metric_service.get_metric(
        session, tenant_id, "inventory_snapshot", since=since, until=until
    )
    return {
        "period": {"since": since.isoformat(), "until": until.isoformat(), "days": days},
        "cards": cards,
    }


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
