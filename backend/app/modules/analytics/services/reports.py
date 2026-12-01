"""Scheduled reports: a stored schedule, a produced run, and the clock between them.

Section 14's Scheduled reports row was pending for an honest reason: nothing in
the system produced a report on a clock. ``/analytics/*`` answered a question and
forgot it, so a "weekly revenue report" page would have written rows no worker
read. This module is the producer.

Four decisions are deliberate.

* **The payload is stored, not recomputed.** A report is a statement about a
  window that has closed. Re-running the query next month answers a different
  question (orders get refunded, stock moves) while wearing the same dates.
  Storing the numbers is what makes "what did last week look like" answerable.
* **A failed run is a row.** A schedule that silently stops producing is the
  defect this table exists to prevent, so the failure is recorded with the
  reason and shown beside the last good report.
* **The clock is the same parser the automation engine uses.** Two cron
  implementations would eventually disagree about when a report is due, and the
  page would promise a moment the worker never fires. ``app.core.cron`` is that
  single implementation.
* **The next run is computed from the LATER of "when it was due" and "now"**, the
  same rule the workflow scheduler follows: a worker that was down for a day
  produces one report and moves on, instead of replaying twenty-four windows at
  the shop.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cron import CronError, next_after, parse_cron
from app.core.errors import NotFoundError, ValidationError
from app.modules.analytics.models import ReportRun, ReportSchedule

#: The reports the engine can actually produce. Each one is a read model the
#: analytics module already answers, so a scheduled report cannot invent a
#: number the rest of the platform does not compute the same way.
KINDS: tuple[str, ...] = ("revenue_summary", "stock_health", "daily_series")

#: A report window longer than a year is not a report, it is an export, and the
#: analytics read models bound their own windows at 365 days. Refusing here
#: keeps the refusal in front of the person instead of inside a nightly job.
MAX_PERIOD_DAYS = 365

#: How many runs one request may read. The page asks for the recent ones; a
#: caller that wants the whole history pages through it.
MAX_RUNS = 200


def _json_safe(value: Any) -> Any:
    """Make an analytics payload storable in JSONB without changing its meaning.

    ADR-001/§47: an AMOUNT leaves as a Decimal STRING, a count as a NUMBER. The
    read models return ``Decimal`` for money, which ``json`` cannot encode and
    which must not be silently turned into a float, so money keeps the same
    string shape the HTTP surface already ships. Datetimes become ISO instants
    for the same reason: the payload has to read the same in a stored report as
    it did when it was served.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


async def build_report(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    report_kind: str,
    *,
    since: datetime,
    until: datetime,
) -> dict:
    """Produce one report by asking the analytics module its own question.

    Every branch calls a read model the platform already serves, so a scheduled
    report and the screen that shows the same numbers cannot drift: they are the
    same function.
    """
    from app.modules.analytics import service as analytics_service

    if report_kind == "revenue_summary":
        payload = await analytics_service.revenue_summary(
            session, tenant_id, since=since, until=until
        )
    elif report_kind == "stock_health":
        payload = await analytics_service.stock_health(session, tenant_id)
    elif report_kind == "daily_series":
        rows = await analytics_service.daily_revenue_series(
            session, tenant_id, since=since, until=until
        )
        payload = {"items": rows, "count": len(rows)}
    else:  # pragma: no cover - create() refuses anything else
        raise ValidationError(f"unknown report kind: {report_kind}")
    return _json_safe(payload)


class ReportScheduleService:
    """Reads and writes for scheduled reports, plus the due-claim the worker uses."""

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        name: str,
        report_kind: str,
        cron: str,
        period_days: int = 7,
        enabled: bool = True,
        created_by_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> ReportSchedule:
        """Store a schedule, refusing anything the worker could not honour.

        A cron that does not parse is refused here rather than stored and
        skipped later: a schedule the engine cannot compute is a silent outage,
        and the merchant would have no way to tell it from a quiet week.
        """
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValidationError("a report schedule needs a name")
        if len(clean_name) > 120:
            raise ValidationError("the name is longer than 120 characters")
        if report_kind not in KINDS:
            raise ValidationError(
                f"unknown report kind '{report_kind}'; choose one of {', '.join(KINDS)}"
            )
        if not 1 <= int(period_days) <= MAX_PERIOD_DAYS:
            raise ValidationError(f"period_days must be between 1 and {MAX_PERIOD_DAYS}")
        try:
            spec = parse_cron(cron)
        except CronError as exc:
            raise ValidationError(f"invalid schedule: {exc}") from exc

        reference = now or datetime.now(UTC)
        schedule = ReportSchedule(
            tenant_id=tenant_id,
            name=clean_name,
            report_kind=report_kind,
            cron=spec.text,
            period_days=int(period_days),
            enabled=bool(enabled),
            next_run_at=next_after(spec, reference) if enabled else None,
            created_by_id=created_by_id,
        )
        session.add(schedule)
        await session.flush()
        return schedule

    @staticmethod
    async def list(session: AsyncSession, tenant_id: uuid.UUID) -> list[ReportSchedule]:
        rows = await session.execute(
            select(ReportSchedule)
            .where(ReportSchedule.tenant_id == tenant_id)
            .order_by(ReportSchedule.created_at.desc())
        )
        return list(rows.scalars().all())

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, schedule_id: uuid.UUID
    ) -> ReportSchedule:
        schedule = (
            await session.execute(
                select(ReportSchedule).where(
                    ReportSchedule.tenant_id == tenant_id,
                    ReportSchedule.id == schedule_id,
                )
            )
        ).scalar_one_or_none()
        if schedule is None:
            raise NotFoundError("no report schedule with that id")
        return schedule

    @staticmethod
    async def set_enabled(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        schedule_id: uuid.UUID,
        *,
        enabled: bool,
        now: datetime | None = None,
    ) -> ReportSchedule:
        """Pause or resume a schedule.

        Resuming recomputes the next run from NOW rather than from the moment it
        was paused, because a schedule paused for a month should not fire the
        month it missed.
        """
        schedule = await ReportScheduleService.get(session, tenant_id, schedule_id)
        schedule.enabled = bool(enabled)
        if enabled:
            spec = parse_cron(schedule.cron)
            schedule.next_run_at = next_after(spec, now or datetime.now(UTC))
        else:
            schedule.next_run_at = None
        await session.flush()
        return schedule

    @staticmethod
    async def delete(session: AsyncSession, tenant_id: uuid.UUID, schedule_id: uuid.UUID) -> None:
        schedule = await ReportScheduleService.get(session, tenant_id, schedule_id)
        await session.delete(schedule)
        await session.flush()

    @staticmethod
    async def runs(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        schedule_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[ReportRun]:
        bounded = max(1, min(int(limit), MAX_RUNS))
        statement = select(ReportRun).where(ReportRun.tenant_id == tenant_id)
        if schedule_id is not None:
            statement = statement.where(ReportRun.schedule_id == schedule_id)
        rows = await session.execute(
            statement.order_by(ReportRun.produced_at.desc()).limit(bounded)
        )
        return list(rows.scalars().all())

    @staticmethod
    async def run_due(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> list[ReportRun]:
        """Produce a report for every schedule whose clock has come due.

        Claimed with ``FOR UPDATE SKIP LOCKED`` so two workers cannot produce the
        same window twice: the second one finds the row locked and moves on,
        which is the correct behaviour for a poller.

        One failing report does not stop the others. The failure is written to
        its own run row with the reason, and the schedule's ``last_status`` says
        so, because a schedule that quietly stops producing is worse than one
        that reports why it did not.
        """
        reference = now or datetime.now(UTC)
        due = (
            (
                await session.execute(
                    select(ReportSchedule)
                    .where(
                        ReportSchedule.tenant_id == tenant_id,
                        ReportSchedule.enabled.is_(True),
                        ReportSchedule.next_run_at.is_not(None),
                        ReportSchedule.next_run_at <= reference,
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )

        produced: list[ReportRun] = []
        for schedule in due:
            due_at = schedule.next_run_at
            try:
                spec = parse_cron(schedule.cron)
            except CronError:
                # Written by something other than create(); stop the clock rather
                # than fire it forever on an expression nobody can compute.
                schedule.enabled = False
                schedule.next_run_at = None
                continue

            since = reference - timedelta(days=int(schedule.period_days or 7))
            status = "completed"
            payload: dict | None = None
            error: str | None = None
            try:
                payload = await build_report(
                    session, tenant_id, schedule.report_kind, since=since, until=reference
                )
            except Exception as exc:  # noqa: BLE001 - one bad report must not stop the rest
                status = "failed"
                error = str(exc)[:2000]

            run = ReportRun(
                tenant_id=tenant_id,
                schedule_id=schedule.id,
                report_kind=schedule.report_kind,
                period_since=since,
                period_until=reference,
                status=status,
                payload=payload,
                error=error,
            )
            session.add(run)
            produced.append(run)

            schedule.last_run_at = reference
            schedule.last_status = status
            anchor = due_at if due_at and due_at > reference else reference
            schedule.next_run_at = next_after(spec, anchor)

        await session.flush()
        return produced
