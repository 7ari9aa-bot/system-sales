"""Brand Marketing workspace: brand profile, week plans, control log, chat.

Revision ID: fe2026121207
Revises: fe2026121206
Create Date: 2026-12-12

Tenant tables, FORCE RLS, sales_app grants, DELETION_MANIFEST entries
(child-first). Writers behind MARKETING_BRAND_WORKSPACE (default off).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121207"
down_revision: str | None = "fe2026121206"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = (
    "marketing_brand_profiles",
    "marketing_week_plans",
    "marketing_plan_items",
    "marketing_control_events",
    "marketing_chat_messages",
)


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


def _tenant() -> sa.Column:
    return sa.Column(
        "tenant_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
        nullable=False,
    )


def _ws() -> list[sa.Column]:
    return [
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "location_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.locations.id", ondelete="SET NULL"),
            nullable=True,
        ),
    ]


def _ts() -> list[sa.Column]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "marketing_brand_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        *_ws(),
        sa.Column("status", sa.String(15), server_default="inactive", nullable=False),
        sa.Column("store_name", sa.String(255), nullable=True),
        sa.Column("profile", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("autonomy_level", sa.Integer(), server_default="0", nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.UniqueConstraint(
            "tenant_id", "workspace_id", name="uq_marketing_brand_profiles_tenant_ws"
        ),
        sa.CheckConstraint(
            "status IN ('inactive', 'activating', 'active', 'paused')",
            name="ck_marketing_brand_profiles_status",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_week_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        *_ws(),
        sa.Column("week_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(15), server_default="in_review", nullable=False),
        sa.Column("approved_by", sa.String(200), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded')",
            name="ck_marketing_week_plans_status",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_plan_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("public.marketing_week_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("spec_id", sa.String(127), nullable=True),
        sa.Column("product_id", sa.String(127), nullable=True),
        sa.Column("channel", sa.String(31), nullable=False),
        sa.Column("account_id", sa.String(127), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(15), server_default="planned", nullable=False),
        sa.Column("publish_record_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        *_ts(),
        sa.CheckConstraint(
            "status IN ('planned', 'approved', 'rejected', 'scheduled', "
            "'published', 'cancelled', 'blocked')",
            name="ck_marketing_plan_items_status",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_control_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("actor_kind", sa.String(15), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("action", sa.String(63), nullable=False),
        sa.Column("target_ref", sa.String(200), nullable=True),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("detail", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        schema="public",
    )
    op.create_table(
        "marketing_chat_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("role", sa.String(15), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("provenance", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        schema="public",
    )
    for table, columns in (
        ("marketing_brand_profiles", ("tenant_id", "workspace_id", "location_id")),
        ("marketing_week_plans", ("tenant_id", "workspace_id", "location_id")),
        ("marketing_plan_items", ("tenant_id", "plan_id", "spec_id")),
        ("marketing_control_events", ("tenant_id",)),
        ("marketing_chat_messages", ("tenant_id",)),
    ):
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column], schema="public")
    op.create_index(
        "ix_marketing_week_plans_tenant_week",
        "marketing_week_plans",
        ["tenant_id", "week_start"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_plan_items_tenant_when",
        "marketing_plan_items",
        ["tenant_id", "scheduled_at"],
        schema="public",
    )
    for table in _TABLES:
        _rls(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
        op.drop_table(table, schema="public")
