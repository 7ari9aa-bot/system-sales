"""Brand Marketing studio persistence: specs/revisions/artifacts/approvals.

Revision ID: fe2026121205
Revises: fe2026121204
Create Date: 2026-12-12

Tenant tables with FORCE RLS (canonical tenant_isolation policy), sales_app
grants, and DELETION_MANIFEST entries (child-first) in identity offboarding.
Writers sit behind the marketing_studio flag (default off), so creating the
tables changes no behaviour. Rendered bytes never live in Postgres: artifacts
store hashes + storage refs only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121205"
down_revision: str | None = "fe2026121204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = (
    "marketing_studio_specs",
    "marketing_studio_revisions",
    "marketing_studio_artifacts",
    "marketing_studio_approvals",
)
_SPEC_STATUSES = (
    "draft, in_review, changes_requested, approved, rejected, scheduled, published, cancelled"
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


def _tenant_fk() -> sa.Column:
    return sa.Column(
        "tenant_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("public.tenants.id", ondelete="CASCADE"),
        nullable=False,
    )


def _spec_fk() -> sa.Column:
    return sa.Column(
        "spec_row_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("public.marketing_studio_specs.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "marketing_studio_specs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_fk(),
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
        sa.Column("spec_id", sa.String(127), nullable=False),
        sa.Column("status", sa.String(24), server_default="draft", nullable=False),
        sa.Column("current_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("spec_canonical", postgresql.JSONB(), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("compile_hash", sa.String(64), nullable=True),
        sa.Column("facts_fingerprint", sa.String(64), nullable=True),
        sa.Column("product_id", sa.String(127), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("authored_by", sa.String(200), nullable=False),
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
        sa.UniqueConstraint("tenant_id", "spec_id", name="uq_marketing_studio_specs_tenant_spec"),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s.strip()}'" for s in _SPEC_STATUSES.split(",")) + ")",
            name="ck_marketing_studio_specs_status",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_studio_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_fk(),
        _spec_fk(),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("parent_revision_hash", sa.String(64), nullable=True),
        sa.Column("revision_hash", sa.String(64), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("author", sa.String(200), nullable=False),
        sa.Column("diff", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("spec_canonical", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "spec_row_id",
            "revision_number",
            name="uq_marketing_studio_revisions_tenant_spec_rev",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_studio_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_fk(),
        _spec_fk(),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(31), nullable=False),
        sa.Column("target_format", sa.String(31), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("artifact_hash", sa.String(64), nullable=False),
        sa.Column("renderer_version", sa.String(63), nullable=False),
        sa.Column("storage_ref", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "spec_row_id",
            "revision_number",
            "channel",
            "target_format",
            "artifact_hash",
            name="uq_marketing_studio_artifacts_tenant_spec_rev_target",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_studio_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant_fk(),
        _spec_fk(),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("compile_hash", sa.String(64), nullable=True),
        sa.Column("facts_fingerprint", sa.String(64), nullable=True),
        sa.Column("artifact_hashes", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("decided_by", sa.String(200), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected', 'changes_requested', 'invalidated')",
            name="ck_marketing_studio_approvals_decision",
        ),
        schema="public",
    )
    # Index names match the ORM metadata exactly (TenantMixin/WorkspaceScopeMixin
    # index=True renders ix_<table>_<column>).
    for table, columns in (
        ("marketing_studio_specs", ("tenant_id", "workspace_id", "location_id", "product_id")),
        ("marketing_studio_revisions", ("tenant_id", "spec_row_id")),
        ("marketing_studio_artifacts", ("tenant_id", "spec_row_id", "artifact_hash")),
        ("marketing_studio_approvals", ("tenant_id", "spec_row_id")),
    ):
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column], schema="public")
    op.create_index(
        "ix_marketing_studio_specs_tenant_status",
        "marketing_studio_specs",
        ["tenant_id", "status"],
        schema="public",
    )
    for table in _TABLES:
        _rls(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{table}")
        op.drop_table(table, schema="public")
