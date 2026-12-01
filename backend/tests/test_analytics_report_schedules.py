"""Scheduled reports: the clock, the refusals, and the run a due schedule produces.

Section 14's Scheduled reports row was pending for an honest reason — the analytics
module answered a question and forgot it, so a "weekly revenue report" page would
have stored a cron that no worker read. The producer now exists, and these tests
hold the four things that would otherwise fail silently:

* the cron the page accepts is the SAME parser the automation engine uses, so a
  report cannot come due at a moment a workflow would not;
* an expression the engine cannot compute is refused at creation instead of being
  stored and skipped forever (a silent outage looks like a quiet week);
* a due schedule produces a stored run and moves its own clock forward, so it
  fires once rather than in a tight loop;
* a report that fails is a ROW with its reason, and the schedules after it still
  produce — one bad report must not stop the shop's other reports.

The DB-backed cases skip when no PostgreSQL is reachable, the same way the rest of
this suite does; the pure cases run anywhere.
"""

from __future__ import annotations

import ast
import pathlib
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core import cron as core_cron
from app.core.errors import ValidationError
from app.modules.analytics.services import reports as reports_module
from app.modules.analytics.services.reports import (
    KINDS,
    MAX_PERIOD_DAYS,
    ReportScheduleService,
    _json_safe,
    build_report,
)
from app.modules.automation import schedule as automation_schedule

WORKER_SOURCE = (
    pathlib.Path(__file__).resolve().parents[1] / "app" / "workers" / "scheduler_worker.py"
)


class _RecordingSession:
    """The two session calls ``create`` makes, with nothing else invented.

    ``create`` validates, builds the row, adds it and flushes. A real session is
    not needed to prove which expression is refused and which next-run instant is
    stored, and using one here keeps the refusal cases runnable without a database.
    """

    def __init__(self) -> None:
        self.added: list[object] = []
        self.flushes = 0

    def add(self, row: object) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        self.flushes += 1


# ============================================================ one cron parser


def test_the_report_clock_is_the_automation_engine_clock():
    """Two cron implementations would eventually disagree about a due moment.

    The parser moved to ``app.core.cron`` when this section needed it; the
    automation module must re-export that object, not a copy of it.
    """
    assert automation_schedule.parse_cron is core_cron.parse_cron
    assert automation_schedule.next_after is core_cron.next_after


def test_a_weekly_expression_lands_on_the_next_matching_weekday():
    """Monday 08:00 from a Tuesday: the following Monday, not "in seven days"."""
    monday = datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    tuesday = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert core_cron.next_run_at("0 8 * * 1", tuesday) == monday


def test_a_daily_expression_advances_to_the_next_day_once_the_hour_has_passed():
    after = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    assert core_cron.next_run_at("0 8 * * *", after) == datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


def test_the_next_run_is_strictly_after_the_reference_moment():
    """A due claim compares ``next_run_at <= now``; returning ``now`` would re-fire it."""
    at_eight = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    assert core_cron.next_run_at("0 8 * * *", at_eight) == datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "0 8 * *",
        "0 8 * * 1 2",
        "60 8 * * *",
        "0 24 * * *",
        "0 8 * * 9",
        "0 8 0 * *",
        "*/0 * * * *",
    ],
)
def test_an_expression_the_engine_cannot_compute_is_refused(expression):
    with pytest.raises(core_cron.CronError):
        core_cron.parse_cron(expression)


# ======================================================= refusals at creation


async def test_create_refuses_a_report_kind_the_engine_cannot_produce():
    session = _RecordingSession()
    with pytest.raises(ValidationError) as refused:
        await ReportScheduleService.create(
            session,
            uuid.uuid4(),
            name="Weekly",
            report_kind="profit_by_phase_of_moon",
            cron="0 8 * * 1",
        )
    assert "unknown report kind" in str(refused.value)
    assert session.added == []


async def test_create_refuses_a_cron_it_would_have_to_skip_later():
    """Stored-and-skipped is a silent outage: the merchant cannot tell it from a quiet week."""
    session = _RecordingSession()
    with pytest.raises(ValidationError) as refused:
        await ReportScheduleService.create(
            session, uuid.uuid4(), name="Weekly", report_kind="revenue_summary", cron="0 8 * *"
        )
    assert "invalid schedule" in str(refused.value)
    assert session.added == []


@pytest.mark.parametrize("period_days", [0, MAX_PERIOD_DAYS + 1, -7])
async def test_create_refuses_a_window_outside_the_year_the_read_models_bind(period_days):
    with pytest.raises(ValidationError):
        await ReportScheduleService.create(
            _RecordingSession(),
            uuid.uuid4(),
            name="Weekly",
            report_kind="revenue_summary",
            cron="0 8 * * 1",
            period_days=period_days,
        )


async def test_create_refuses_a_blank_name():
    with pytest.raises(ValidationError):
        await ReportScheduleService.create(
            _RecordingSession(),
            uuid.uuid4(),
            name="   ",
            report_kind="revenue_summary",
            cron="0 8 * * 1",
        )


async def test_create_stores_the_next_run_the_server_will_fire():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    session = _RecordingSession()
    schedule = await ReportScheduleService.create(
        session,
        uuid.uuid4(),
        name="  Weekly revenue  ",
        report_kind="revenue_summary",
        cron="0 8 * * 1",
        period_days=7,
        now=now,
    )
    assert schedule.name == "Weekly revenue"
    assert schedule.next_run_at == datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    assert session.added == [schedule]


async def test_a_schedule_created_paused_has_no_clock_to_fire():
    """``ck_report_schedules_enabled_has_next`` has a mirror here: paused means no next run."""
    schedule = await ReportScheduleService.create(
        _RecordingSession(),
        uuid.uuid4(),
        name="Paused",
        report_kind="stock_health",
        cron="0 8 * * 1",
        enabled=False,
    )
    assert schedule.enabled is False
    assert schedule.next_run_at is None


def test_every_advertised_report_kind_is_one_the_service_accepts():
    assert set(KINDS) == {"revenue_summary", "stock_health", "daily_series"}


# ================================================== the payload is storable


def test_money_keeps_its_decimal_string_shape_in_a_stored_report():
    """ADR-001: money leaves as a string. JSONB must not turn it into a float."""
    payload = _json_safe({"gross_revenue": Decimal("1234.50"), "orders_count": 12})
    assert payload == {"gross_revenue": "1234.50", "orders_count": 12}
    assert isinstance(payload["gross_revenue"], str)


def test_a_stored_payload_reads_the_same_as_the_served_one():
    """A datetime becomes an ISO instant; nothing else is touched."""
    moment = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    payload = _json_safe({"since": moment, "items": [{"day": moment, "value": Decimal("10.00")}]})
    assert payload == {
        "since": "2026-12-01T08:00:00+00:00",
        "items": [{"day": "2026-12-01T08:00:00+00:00", "value": "10.00"}],
    }


# ====================================================== the clock the worker polls


def test_the_report_poll_is_a_per_tenant_recurring_job():
    """The due-claim is tenant scoped and needs the tenant GUC bound.

    Only the recurring-job path provides that; the global sweeper path has no
    session and no tenant, so an entry in the wrong table would never fire.
    """
    module = ast.parse(WORKER_SOURCE.read_text(encoding="utf-8"))
    tables: dict[str, set[str]] = {}
    for node in module.body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and isinstance(value, ast.Dict):
                tables[target.id] = {
                    key.value
                    for key in value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                }
    assert "analytics.report_schedules" in tables["RECURRING_JOBS"]
    assert "analytics.report_schedules" not in tables["GLOBAL_SWEEPERS"]


# ============================================================ against the database


async def test_a_due_schedule_produces_a_stored_run_and_moves_its_own_clock(db, tenant_ctx):
    """One due schedule: one stored report, a forward clock, and the numbers kept.

    Re-running the query next month would answer a different question while
    wearing the same dates, so the payload is what makes the report a document.
    """
    tenant_id = tenant_ctx.tenant_id
    now = datetime.now(UTC)
    schedule = await ReportScheduleService.create(
        db,
        tenant_id,
        name="Weekly revenue",
        report_kind="revenue_summary",
        cron="0 8 * * 1",
        period_days=7,
        now=now - timedelta(days=8),
    )
    schedule.next_run_at = now - timedelta(minutes=1)
    await db.flush()

    produced = await ReportScheduleService.run_due(db, tenant_id, now=now)

    assert len(produced) == 1
    run = produced[0]
    assert run.status == "completed"
    assert run.payload is not None
    assert run.period_until == now
    assert run.period_since == now - timedelta(days=7)
    # ADR-001 survives the round trip into JSONB.
    assert isinstance(run.payload["gross_revenue"], str)

    await db.refresh(schedule)
    assert schedule.last_run_at == now
    assert schedule.last_status == "completed"
    assert schedule.next_run_at > now

    # The clock moved, so the next poll finds nothing due.
    assert await ReportScheduleService.run_due(db, tenant_id, now=now) == []


async def test_a_paused_schedule_does_not_fire(db, tenant_ctx):
    tenant_id = tenant_ctx.tenant_id
    now = datetime.now(UTC)
    schedule = await ReportScheduleService.create(
        db,
        tenant_id,
        name="Paused report",
        report_kind="stock_health",
        cron="0 8 * * 1",
        enabled=False,
        now=now,
    )
    # Even a row whose clock somehow says "due" must not fire while paused.
    schedule.next_run_at = now - timedelta(minutes=1)
    await db.flush()

    assert await ReportScheduleService.run_due(db, tenant_id, now=now) == []


async def test_a_failing_report_is_recorded_with_its_reason_and_the_others_still_produce(
    db, tenant_ctx, monkeypatch
):
    """A schedule that silently stops producing is worse than one that says why.

    The failing schedule keeps a run row carrying the reason; the healthy one
    beside it still produces in the same pass.
    """
    tenant_id = tenant_ctx.tenant_id
    now = datetime.now(UTC)
    broken = await ReportScheduleService.create(
        db,
        tenant_id,
        name="Broken",
        report_kind="daily_series",
        cron="0 8 * * *",
        now=now,
    )
    healthy = await ReportScheduleService.create(
        db,
        tenant_id,
        name="Healthy",
        report_kind="stock_health",
        cron="0 8 * * *",
        now=now,
    )
    for schedule in (broken, healthy):
        schedule.next_run_at = now - timedelta(minutes=1)
    await db.flush()

    real_build = reports_module.build_report

    async def _build(session, tenant, kind, *, since, until):
        if kind == "daily_series":
            raise RuntimeError("the series query timed out")
        return await real_build(session, tenant, kind, since=since, until=until)

    monkeypatch.setattr(reports_module, "build_report", _build)

    produced = await ReportScheduleService.run_due(db, tenant_id, now=now)
    by_kind = {run.report_kind: run for run in produced}

    assert by_kind["daily_series"].status == "failed"
    assert "timed out" in by_kind["daily_series"].error
    assert by_kind["daily_series"].payload is None
    assert by_kind["stock_health"].status == "completed"

    await db.refresh(broken)
    await db.refresh(healthy)
    # Both clocks moved: a failed report is retried at the next scheduled moment,
    # not every minute until it works.
    assert broken.last_status == "failed"
    assert broken.next_run_at > now
    assert healthy.last_status == "completed"


async def test_build_report_answers_every_advertised_kind(db, tenant_ctx):
    """The page offers three report kinds; each one must resolve to a real read model."""
    tenant_id = tenant_ctx.tenant_id
    now = datetime.now(UTC)
    for kind in KINDS:
        payload = await build_report(db, tenant_id, kind, since=now - timedelta(days=7), until=now)
        assert isinstance(payload, dict)
        assert payload, f"{kind} produced an empty report"
