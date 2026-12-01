"""A report that is produced on a clock, and the runs it produced.

Revision ID: fe2026112619
Revises: fe2026112618

Section 14's Scheduled reports row was pending for an honest reason: the analytics
module answered a question and forgot it, so there was nothing to schedule. A page
would have stored a cron that no worker read.

The producer now exists (``ReportScheduleService`` plus the per-tenant
``analytics.report_schedules`` job), and this is its storage. Deliberate decisions:

- Two tables, not one. A schedule is a standing request; a run is a produced
  document. Folding the payload into the schedule would have overwritten last
  week's report with this week's and lost the history the page exists to show.
- The payload is STORED. A report is a statement about a window that has closed:
  re-running the query next month answers a different question (orders get
  refunded, stock moves) while wearing the same dates.
- A failed run is a row with its reason. A schedule that silently stops producing
  is the defect this table prevents, so the failure is visible beside the last
  good report instead of being a log line nobody reads.
- ``next_run_at`` is stored, not recomputed on read: the poller claims due rows
  with one indexed comparison, and the page shows the exact instant the server
  will fire instead of running a second cron parser in the browser.
- The index is partial on ``enabled`` because the poller asks exactly that
  question every minute and the answer is almost always "none".
- RLS is FORCE plus the canonical ``tenant_isolation`` policy, the same shape the
  schema-wide gate and ``provision.py`` agree on. A table with a ``tenant_id`` and
  no policy is readable by every shop.
- Grants are wrapped in a ``pg_roles`` guard because CI runs migrations BEFORE
  ``scripts/provision.py`` creates ``sales_app``.

No backfill: these are new tables, and a shop that never schedules a report keeps
reading its numbers exactly as before.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026112619"
down_revision: str | None = "fe2026112618"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

_GRANT_SALES_APP = """DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
        {grant};
    END IF;
END
$$;"""


def _grant_sales_app(grant: str) -> str:
    return _GRANT_SALES_APP.format(grant=grant)


def _canonical_rls(table: str) -> None:
    """FORCE RLS plus exactly one policy, the shape the schema-wide gate expects."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )


def upgrade() -> None:
    op.create_table(
        "report_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("report_kind", sa.String(length=31), nullable=False),
        sa.Column("cron", sa.String(length=64), nullable=False),
        sa.Column("period_days", sa.Integer(), server_default="7", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=15), nullable=True),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "report_kind IN ('revenue_summary', 'stock_health', 'daily_series')",
            name="ck_report_schedules_kind",
        ),
        sa.CheckConstraint(
            "period_days >= 1 AND period_days <= 365",
            name="ck_report_schedules_period",
        ),
        sa.CheckConstraint(
            "last_status IS NULL OR last_status IN ('completed', 'failed')",
            name="ck_report_schedules_last_status",
        ),
        # An enabled schedule with no next run would never fire again and would
        # look healthy on the page. The service keeps the two in step; this is the
        # floor under it.
        sa.CheckConstraint(
            "enabled = false OR next_run_at IS NOT NULL",
            name="ck_report_schedules_enabled_has_next",
        ),
    )
    op.create_index("ix_report_schedules_tenant_id", "report_schedules", ["tenant_id"])
    op.create_index(
        "ix_report_schedules_due",
        "report_schedules",
        ["next_run_at"],
        unique=False,
        postgresql_where=sa.text("enabled"),
    )
    op.create_index(
        "ix_report_schedules_tenant_created",
        "report_schedules",
        ["tenant_id", "created_at"],
    )

    op.create_table(
        "report_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "schedule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("report_schedules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("report_kind", sa.String(length=31), nullable=False),
        sa.Column("period_since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=15), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "produced_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'failed')",
            name="ck_report_runs_status",
        ),
        # A completed run with no payload is a report the page would show empty;
        # a failed run with no reason is the silent gap this table exists for.
        sa.CheckConstraint(
            "(status = 'completed' AND payload IS NOT NULL) OR "
            "(status = 'failed' AND error IS NOT NULL)",
            name="ck_report_runs_outcome",
        ),
        sa.CheckConstraint(
            "period_until > period_since",
            name="ck_report_runs_window",
        ),
    )
    op.create_index("ix_report_runs_tenant_id", "report_runs", ["tenant_id"])
    op.create_index("ix_report_runs_schedule_id", "report_runs", ["schedule_id"])
    op.create_index(
        "ix_report_runs_tenant_schedule",
        "report_runs",
        ["tenant_id", "schedule_id", "produced_at"],
    )

    for table in ("report_schedules", "report_runs"):
        _canonical_rls(table)
        op.execute(
            _grant_sales_app(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO sales_app")
        )


def downgrade() -> None:
    op.drop_table("report_runs")
    op.drop_table("report_schedules")
