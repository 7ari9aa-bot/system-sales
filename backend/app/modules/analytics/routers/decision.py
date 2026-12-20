"""Decision report route — owner numbers assembled as decisions.

One call, one ``as_of``: headline sales/orders/AOV/comparison, margin
against the comparison window, stockout episodes, low-stock rows,
inventory value and dead stock — each read from its single owner (see
``decision_report.py``), plus the ranked list of what needs action.
Tenant comes from the session; no parameter can name another tenant.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import Query

from app.modules.analytics import decision_report as decision_service
from app.modules.analytics import schemas
from app.modules.analytics.services._common import tenant_timezone
from app.modules.analytics.timekit import resolve_timezone

from ._deps import TenantCtxDep, router
from .cards import Days, resolve_window


@router.get("/decision-report", response_model=schemas.DecisionReportOut)
async def decision_report(
    ctx: TenantCtxDep,
    days: Days = 30,
    period: Annotated[
        str | None,
        Query(description="today|7d|30d|90d|month|custom (same windows as /analytics/cards)"),
    ] = None,
    since_date: Annotated[date | None, Query(alias="since")] = None,
    until_date: Annotated[date | None, Query(alias="until")] = None,
) -> dict[str, Any]:
    """What needs a decision, from the governed numbers, as of one instant."""
    session, tenant_id = ctx.session, ctx.tenant_id
    # The window anchor only. The report's as_of is stamped by the
    # service when assembly finishes — passing this start-of-request
    # instant through made «الأرقام حتى» predate the figures under it.
    window_now = datetime.now(UTC)
    tz_name = str(resolve_timezone(None, tenant_timezone=await tenant_timezone(session, tenant_id)))
    since, until, prev_since, prev_until, comparison_code = resolve_window(
        period, days, tz_name, custom_since=since_date, custom_until=until_date, now=window_now
    )
    from app.modules.analytics import service as analytics_service

    _zone, currency = await analytics_service.resolve_locale(session, tenant_id, tz_name)
    return await decision_service.decision_report(
        session,
        tenant_id,
        since=since,
        until=until,
        prev_since=prev_since,
        prev_until=prev_until,
        period_code=period or f"{days}d",
        comparison_code=comparison_code,
        timezone_name=tz_name,
        currency=currency,
    )
