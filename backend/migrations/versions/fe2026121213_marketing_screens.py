"""Brand Marketing screens: library, brand brain, insights, grants.

Revision ID: fe2026121213
Revises: fe2026121212
Create Date: 2026-12-12

Tenant tables, FORCE RLS, sales_app grants, DELETION_MANIFEST entries.
Writers behind MARKETING_BRAND_WORKSPACE (default off).

Renumbered fe2026121209 -> fe2026121213 (2026-12-12), above the
published fe2026121211; see fe2026121212. Never applied under the
old ID.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121213"
down_revision: str | None = "fe2026121212"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = (
    "marketing_library_assets",
    "marketing_brand_constitutions",
    "marketing_feedback_events",
    "marketing_experiments",
    "marketing_cost_events",
    "marketing_assistant_grants",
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
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
    ]


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True),
        server_default=sa.text("now()"), nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "marketing_library_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(), *_ws(),
        sa.Column("kind", sa.String(15), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("storage_ref", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("product_id", sa.String(127), nullable=True),
        sa.Column("rights_status", sa.String(15), server_default="unknown", nullable=False),
        sa.Column("rights_note", sa.Text(), nullable=True),
        sa.Column("check_status", sa.String(15), server_default="unchecked", nullable=False),
        sa.Column("usage_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(200), nullable=False),
        *_ts(),
        sa.CheckConstraint(
            "kind IN ('original', 'generated', 'rendered', 'template')",
            name="ck_marketing_library_assets_kind"),
        sa.CheckConstraint(
            "rights_status IN ('owned', 'licensed', 'unknown', 'restricted')",
            name="ck_marketing_library_assets_rights"),
        sa.CheckConstraint(
            "check_status IN ('ok', 'unreadable', 'unchecked')",
            name="ck_marketing_library_assets_check"),
        schema="public",
    )
    op.create_table(
        "marketing_brand_constitutions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(), *_ws(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(15), server_default="draft", nullable=False),
        sa.Column("layers", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("golden_set", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.UniqueConstraint(
            "tenant_id", "version", name="uq_marketing_brand_constitutions_tenant_version"),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'superseded')",
            name="ck_marketing_brand_constitutions_status"),
        schema="public",
    )
    op.create_table(
        "marketing_feedback_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("spec_id", sa.String(127), nullable=True),
        sa.Column("kind", sa.String(31), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor_kind", sa.String(15), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("detail", postgresql.JSONB(), server_default="{}", nullable=False),
        _created(),
        schema="public",
    )
    op.create_table(
        "marketing_experiments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(), *_ws(),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("metric", sa.String(127), nullable=False),
        sa.Column("status", sa.String(15), server_default="planned", nullable=False),
        sa.Column("result", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        *_ts(),
        sa.CheckConstraint(
            "status IN ('planned', 'running', 'done', 'stopped')",
            name="ck_marketing_experiments_status"),
        schema="public",
    )
    op.create_table(
        "marketing_cost_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("role", sa.String(63), nullable=False),
        sa.Column("model_id", sa.String(127), nullable=True),
        sa.Column("spec_id", sa.String(127), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("price_verification", sa.String(31),
                  server_default="unverified", nullable=False),
        sa.Column("request_ref", sa.String(127), nullable=True),
        _created(),
        schema="public",
    )
    op.create_table(
        "marketing_assistant_grants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("capability", sa.String(63), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("granted_by", sa.String(200), nullable=False),
        *_ts(),
        sa.UniqueConstraint(
            "tenant_id", "capability", name="uq_marketing_assistant_grants_tenant_cap"),
        schema="public",
    )
    for table, columns in (
        ("marketing_library_assets", ("tenant_id", "workspace_id", "location_id", "sha256")),
        ("marketing_brand_constitutions", ("tenant_id", "workspace_id", "location_id")),
        ("marketing_feedback_events", ("tenant_id", "spec_id")),
        ("marketing_experiments", ("tenant_id", "workspace_id", "location_id")),
        ("marketing_cost_events", ("tenant_id", "spec_id")),
        ("marketing_assistant_grants", ("tenant_id",)),
    ):
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column], schema="public")
    op.create_index(
        "ix_marketing_library_assets_tenant_kind",
        "marketing_library_assets", ["tenant_id", "kind"], schema="public",
    )
    for table in _TABLES:
        _rls(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table, schema="public")
