"""A workflow can also run on a clock.

Revision ID: fe2026112618
Revises: fe2026112617

Section 15 of the settings map has a Schedules page, and it stayed pending for an
honest reason: the automation engine triggered on events only. ``workflows`` had a
``trigger_event`` and nothing else, so a schedule editor would have written rows no
worker ever read.

The engine now has a time trigger, and this is its storage. Deliberate decisions:

- The schedule lives ON the workflow (four columns), not in a second table. A
  schedule is how one workflow is fired, not an entity with its own lifecycle;
  a separate table would have meant two places to look for "when does this run"
  and a join to answer a question the row already answers.
- ``schedule_next_run_at`` is stored, not recomputed from the expression on every
  poll. The scheduler claims due rows with one indexed comparison, and a stored
  next-run also survives an expression the parser later rejects — the row says
  when it was due, so a broken expression cannot silently skip a run forever.
- NULL cron means "not scheduled". No backfill: every existing workflow stays
  event-driven, which is what it was.
- The index is partial on ``schedule_enabled`` because the poller asks exactly
  that question every minute and the answer is almost always "none".
- No new GRANT: ``workflows`` is already granted to ``sales_app`` and a column
  addition needs none of its own.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "fe2026112618"
down_revision: str | None = "fe2026112617"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("workflows", sa.Column("schedule_cron", sa.String(length=64), nullable=True))
    op.add_column(
        "workflows",
        sa.Column(
            "schedule_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "workflows",
        sa.Column("schedule_next_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "workflows",
        sa.Column("schedule_last_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_workflows_due_schedule",
        "workflows",
        ["schedule_next_run_at"],
        unique=False,
        postgresql_where=sa.text("schedule_enabled"),
    )


def downgrade() -> None:
    op.drop_index("ix_workflows_due_schedule", table_name="workflows")
    op.drop_column("workflows", "schedule_last_run_at")
    op.drop_column("workflows", "schedule_next_run_at")
    op.drop_column("workflows", "schedule_enabled")
    op.drop_column("workflows", "schedule_cron")
