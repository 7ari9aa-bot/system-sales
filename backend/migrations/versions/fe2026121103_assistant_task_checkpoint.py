"""Assistant task checkpoint tables (FIHRIST v2 Phase 2, Team C).

``assistant_tasks`` / ``assistant_task_steps`` / ``assistant_task_events``:
the durable task record above JobRunner — state machine, per-step
checkpoints, idempotent submission, waiting approval/input, progress
events. Tenant-scoped, FORCE RLS with the canonical ``tenant_isolation``
policy (NULLIF guard so an unbound session matches zero rows instead of
raising), created explicitly in ``public`` like the other identity/platform
tables. The same change adds all three tables to the offboarding
DELETION_MANIFEST (child-first, before ``jobs``).

``plan_id`` / ``conversation_id`` are plain UUIDs with no FK (deliberate:
the plan tables land in fe2026121102, but cross-module FKs would couple
task deletion/retention to plan retention; tenant-scoped service checks
own the linkage). The linkage interface is the column.

Revision ID: fe2026121103
Revises: fe2026121102
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121103"
down_revision: str | None = "fe2026121102"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("assistant_tasks", "assistant_task_steps", "assistant_task_events")

_TASK_STATUSES = (
    "created, planning, queued, running, waiting_input, waiting_approval, "
    "executing, verifying, completed, partially_completed, failed, paused, "
    "cancelling, cancelled, expired"
)
_STEP_STATUSES = (
    "pending, running, waiting_input, waiting_approval, confirmed, failed, skipped, cancelled"
)


def _in_list(values: str) -> str:
    return ", ".join(f"'{value.strip()}'" for value in values.split(","))


def _grant_if_role_exists(statements: tuple[str, ...]) -> None:
    for statement in statements:
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                EXECUTE {statement!r};
              END IF;
            END $$"""
        )


def upgrade() -> None:
    op.create_table(
        "assistant_tasks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("actor_user_id", sa.UUID(), nullable=True),
        sa.Column("conversation_id", sa.UUID(), nullable=True),
        sa.Column("plan_id", sa.UUID(), nullable=True),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.String(length=63), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="created", nullable=False),
        sa.Column("lane", sa.String(length=15), server_default="interactive", nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column(
            "input", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("waiting", postgresql.JSONB(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("progress", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["public.users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["job_id"], ["public.jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_assistant_tasks_tenant_idempotency"
        ),
        sa.CheckConstraint(
            f"status IN ({_in_list(_TASK_STATUSES)})", name="ck_assistant_tasks_status"
        ),
        sa.CheckConstraint("lane IN ('interactive', 'bulk')", name="ck_assistant_tasks_lane"),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_assistant_tasks_progress"),
        schema="public",
    )
    op.create_table(
        "assistant_task_steps",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("step_key", sa.String(length=120), nullable=False),
        sa.Column("capability", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column(
            "input", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["public.assistant_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "seq", name="uq_assistant_task_steps_task_seq"),
        sa.UniqueConstraint("task_id", "step_key", name="uq_assistant_task_steps_task_key"),
        sa.CheckConstraint(
            f"status IN ({_in_list(_STEP_STATUSES)})", name="ck_assistant_task_steps_status"
        ),
        schema="public",
    )
    op.create_table(
        "assistant_task_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("task_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=63), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=True),
        sa.Column("step_key", sa.String(length=120), nullable=True),
        sa.Column(
            "payload", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["public.assistant_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "seq", name="uq_assistant_task_events_task_seq"),
        schema="public",
    )
    op.create_index(
        "ix_assistant_tasks_tenant_id", "assistant_tasks", ["tenant_id"], schema="public"
    )
    op.create_index("ix_assistant_tasks_plan_id", "assistant_tasks", ["plan_id"], schema="public")
    op.create_index(
        "ix_assistant_tasks_tenant_status_created",
        "assistant_tasks",
        ["tenant_id", "status", "created_at"],
        schema="public",
    )
    op.create_index(
        "ix_assistant_tasks_tenant_lane_status",
        "assistant_tasks",
        ["tenant_id", "lane", "status"],
        schema="public",
    )
    op.create_index(
        "ix_assistant_task_steps_tenant_id",
        "assistant_task_steps",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_assistant_task_steps_tenant_task_seq",
        "assistant_task_steps",
        ["tenant_id", "task_id", "seq"],
        schema="public",
    )
    op.create_index(
        "ix_assistant_task_events_tenant_id",
        "assistant_task_events",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_assistant_task_events_tenant_task_seq",
        "assistant_task_events",
        ["tenant_id", "task_id", "seq"],
        schema="public",
    )
    for table in _TABLES:
        _grant_if_role_exists(
            (f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.{table} TO sales_app",)
        )
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
        op.execute(
            f"""CREATE POLICY tenant_isolation ON public.{table}
                USING (tenant_id = {_TENANT_GUARD})
                WITH CHECK (tenant_id = {_TENANT_GUARD})"""
        )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table, schema="public")
