"""FIHRIST v2 Phase 2: ai_plans, ai_plan_approvals, ai_execution_records.

The Prepare -> Approve -> Execute -> Verify spine gets durable rows: immutable
Plans (content written once, only status moves), approvals bound to
user+task+plan+changes_hash, and execution records carrying the
PREPARED -> APPROVED -> SUBMITTED -> CONFIRMED/FAILED/UNKNOWN machine.

All three are tenant tables created in ``public`` (with the other AI/platform
tables; a bare CREATE would land in ``apparel`` under the migration
search_path) WITH FORCE row-level security + tenant_isolation policy in this
same migration, and all three are entries in the offboarding
DELETION_MANIFEST (``public.ai_plans`` etc., handling "delete") added in the
same change -- a tenant table without manifest coverage refuses offboarding.

Shadow-first: nothing writes these tables until the shadow prepare path is
wired; ``ai_execution_records.shadow`` defaults true and shadow records can
never be submitted. Downgrade drops exactly what this migration added.

Revision ID: fe2026121102
Revises: fe2026121101
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121102"
down_revision: str | None = "fe2026121101"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("ai_execution_records", "ai_plan_approvals", "ai_plans")  # child-first


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON public.{table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{table} TO sales_app;
          END IF;
        END
        $$"""
    )


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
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
    )


def upgrade() -> None:
    op.create_table(
        "ai_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("step_id", sa.String(128), nullable=False),
        sa.Column("capability", sa.String(128), nullable=False),
        sa.Column("capability_version", sa.String(32), nullable=False),
        sa.Column("workflow", sa.String(128), nullable=False),
        sa.Column("workflow_version", sa.String(32), nullable=False),
        sa.Column("scope", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("changes", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("changes_hash", sa.String(64), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("data_version", sa.String(128), nullable=False),
        sa.Column("risk", sa.String(32), nullable=False),
        sa.Column("reversibility", sa.String(32), nullable=False),
        sa.Column("exceptions", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), server_default="prepared", nullable=False),
        sa.Column("supersedes_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_ai_plans_tenant_idempotency"),
        schema="public",
    )
    op.create_index(
        "ix_ai_plans_tenant_task", "ai_plans", ["tenant_id", "task_id"], schema="public"
    )
    op.create_index(
        "ix_ai_plans_tenant_status", "ai_plans", ["tenant_id", "status"], schema="public"
    )
    op.create_table(
        "ai_plan_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.ai_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("changes_hash", sa.String(64), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("approver_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("screen_confirmed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        schema="public",
    )
    op.create_index(
        "ix_ai_plan_approvals_tenant_plan",
        "ai_plan_approvals",
        ["tenant_id", "plan_id"],
        schema="public",
    )
    op.create_table(
        "ai_execution_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.ai_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("changes_hash", sa.String(64), nullable=False),
        sa.Column("capability", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), server_default="prepared", nullable=False),
        sa.Column("shadow", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("probe_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("escalated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("verified_not_applied", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("failure_reason", sa.String(255), server_default="", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_ai_execution_records_tenant_idempotency"
        ),
        schema="public",
    )
    op.create_index(
        "ix_ai_execution_records_tenant_status",
        "ai_execution_records",
        ["tenant_id", "status"],
        schema="public",
    )
    op.create_index(
        "ix_ai_execution_records_tenant_task",
        "ai_execution_records",
        ["tenant_id", "task_id"],
        schema="public",
    )
    for table in reversed(_TABLES):
        _rls(table)


def downgrade() -> None:
    for table in _TABLES:
        op.drop_table(table, schema="public")
