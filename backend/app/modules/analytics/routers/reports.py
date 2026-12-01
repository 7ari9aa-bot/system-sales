"""Scheduled reports: the routes the section 14 page calls.

Why these exist at all: the map's Scheduled reports row was pending because
nothing produced a report on a clock. A schedule editor would have written rows
no worker read. ``ReportScheduleService`` is now the producer (a per-tenant
``analytics.report_schedules`` job polls it once a minute), and these routes are
the only way a schedule or a produced run reaches the screen.

Reads use ``analytics:read``; writes use ``settings:write``, the same pair the
rest of the settings surface uses, because a schedule is tenant configuration
rather than a report query. Every write leaves an audit row: a schedule decides
what the shop is told and when, without a person present.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Query, Response

from app.core.audit import write_audit_row
from app.modules.analytics import schemas
from app.modules.analytics.services.reports import ReportScheduleService

from ._deps import AnalyticsReadCtx, SettingsCtx, router

#: A schedule is tenant configuration rather than a report query, so writes use
#: the same ``settings:write`` dependency the rest of the settings surface uses.
WriteCtx = SettingsCtx

AUDIT_CREATE = "report_schedule.created"
AUDIT_ENABLED = "report_schedule.enabled_changed"
AUDIT_DELETE = "report_schedule.deleted"
AUDIT_RESOURCE = "report_schedule"


def _schedule_dict(schedule) -> dict:
    return {
        "id": str(schedule.id),
        "name": schedule.name,
        "report_kind": schedule.report_kind,
        "cron": schedule.cron,
        "period_days": schedule.period_days,
        "enabled": schedule.enabled,
        "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
        "last_run_at": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "last_status": schedule.last_status,
        "created_at": schedule.created_at.isoformat() if schedule.created_at else None,
    }


def _run_dict(run) -> dict:
    return {
        "id": str(run.id),
        "schedule_id": str(run.schedule_id),
        "report_kind": run.report_kind,
        "period_since": run.period_since.isoformat(),
        "period_until": run.period_until.isoformat(),
        "status": run.status,
        "produced_at": run.produced_at.isoformat() if run.produced_at else None,
        "payload": run.payload,
        "error": run.error,
    }


@router.get("/report-schedules", response_model=schemas.ReportScheduleListOut)
async def list_report_schedules(ctx: AnalyticsReadCtx) -> dict:
    """Every schedule this tenant has stored, newest first."""
    rows = await ReportScheduleService.list(ctx.session, ctx.tenant_id)
    return {"items": [_schedule_dict(row) for row in rows], "next_cursor": None}


@router.post("/report-schedules", response_model=schemas.ReportScheduleOut, status_code=201)
async def create_report_schedule(ctx: WriteCtx, body: schemas.ReportScheduleIn) -> dict:
    """Store a schedule. The expression is validated in the service.

    A cron the engine cannot compute is refused here, never stored and skipped
    later: a silent outage looks exactly like a quiet week from the outside.
    """
    schedule = await ReportScheduleService.create(
        ctx.session,
        ctx.tenant_id,
        name=body.name,
        report_kind=body.report_kind,
        cron=body.cron,
        period_days=body.period_days,
        enabled=body.enabled,
        created_by_id=ctx.user.id,
    )
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_CREATE,
        AUDIT_RESOURCE,
        str(schedule.id),
        after=_schedule_dict(schedule),
    )
    return _schedule_dict(schedule)


@router.patch("/report-schedules/{schedule_id}", response_model=schemas.ReportScheduleOut)
async def set_report_schedule_enabled(
    ctx: WriteCtx, schedule_id: uuid.UUID, body: schemas.ReportScheduleEnabledIn
) -> dict:
    """Pause or resume one schedule.

    Resuming recomputes the next run from now, so a schedule paused for a month
    does not fire the month it missed.
    """
    before = await ReportScheduleService.get(ctx.session, ctx.tenant_id, schedule_id)
    before_enabled = before.enabled
    schedule = await ReportScheduleService.set_enabled(
        ctx.session, ctx.tenant_id, schedule_id, enabled=body.enabled
    )
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_ENABLED,
        AUDIT_RESOURCE,
        str(schedule.id),
        before={"enabled": before_enabled},
        after=_schedule_dict(schedule),
    )
    return _schedule_dict(schedule)


@router.delete("/report-schedules/{schedule_id}", status_code=204)
async def delete_report_schedule(ctx: WriteCtx, schedule_id: uuid.UUID) -> Response:
    """Remove a schedule. Its produced runs go with it (FK ON DELETE CASCADE).

    Deleting a schedule does not delete history silently: the audit row records
    the schedule that was removed, and the runs belonged to it.
    """
    schedule = await ReportScheduleService.get(ctx.session, ctx.tenant_id, schedule_id)
    before = _schedule_dict(schedule)
    await ReportScheduleService.delete(ctx.session, ctx.tenant_id, schedule_id)
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        AUDIT_DELETE,
        AUDIT_RESOURCE,
        str(schedule_id),
        before=before,
    )
    return Response(status_code=204)


@router.get("/report-schedules/{schedule_id}/runs", response_model=schemas.ReportRunListOut)
async def list_report_runs_for_schedule(
    ctx: AnalyticsReadCtx,
    schedule_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    """The reports one schedule produced, newest first, with the reason a run failed."""
    rows = await ReportScheduleService.runs(
        ctx.session, ctx.tenant_id, schedule_id=schedule_id, limit=limit
    )
    return {"items": [_run_dict(row) for row in rows], "next_cursor": None}


@router.get("/report-runs", response_model=schemas.ReportRunListOut)
async def list_report_runs(
    ctx: AnalyticsReadCtx,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    """The most recent produced reports across every schedule."""
    rows = await ReportScheduleService.runs(ctx.session, ctx.tenant_id, limit=limit)
    return {"items": [_run_dict(row) for row in rows], "next_cursor": None}
