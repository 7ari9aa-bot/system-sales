"""Brand Marketing catalog-event batching tables (2026-12-12, events team).

``marketing_catalog_batches`` / ``marketing_catalog_batch_events``: the
marketing consumer debounces catalog/pricing/inventory/offers outbox events
into one initiative per window. Tenant-scoped, FORCE RLS with the canonical
``tenant_isolation`` policy (NULLIF guard so an unbound session matches zero
rows instead of raising), created explicitly in ``public`` like the other
marketing tables. The same change adds both tables to the offboarding
DELETION_MANIFEST (child-first, before ``campaigns``/``workspaces``).

The partial unique index on (tenant_id, workspace_key) WHERE collecting is
the one-open-window guarantee; ``workspace_key`` is the workspace id as text
(zero UUID = tenant-wide) because a nullable column in a unique index treats
NULLs as distinct and would let two tenant-wide windows race open.
``UNIQUE (tenant_id, outbox_event_id)`` on the events table is the consumer's
durable dedup.

Everything behind ``marketing_catalog_events_enabled`` (default off): with
the flag off nothing writes these tables.

Revision ID: fe2026121203
Revises: fe2026121202
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121203"
down_revision: str | None = "fe2026121202"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("marketing_catalog_batches", "marketing_catalog_batch_events")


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
        "marketing_catalog_batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("workspace_key", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=15), server_default="collecting", nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("flush_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", postgresql.JSONB(), nullable=True),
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
        sa.ForeignKeyConstraint(["workspace_id"], ["public.workspaces.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["location_id"], ["public.locations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('collecting', 'ready')",
            name="ck_marketing_catalog_batches_status",
        ),
        schema="public",
    )
    op.create_table(
        "marketing_catalog_batch_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("location_id", sa.UUID(), nullable=True),
        sa.Column("batch_id", sa.UUID(), nullable=False),
        sa.Column("outbox_event_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=63), nullable=False),
        sa.Column("aggregate_id", sa.UUID(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["public.tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["public.workspaces.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["location_id"], ["public.locations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["public.marketing_catalog_batches.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "outbox_event_id",
            name="uq_marketing_catalog_batch_events_outbox",
        ),
        schema="public",
    )
    op.create_index(
        "uq_marketing_catalog_batches_collecting",
        "marketing_catalog_batches",
        ["tenant_id", "workspace_key"],
        unique=True,
        schema="public",
        postgresql_where=sa.text("status = 'collecting'"),
    )
    op.create_index(
        "ix_marketing_catalog_batches_tenant_status",
        "marketing_catalog_batches",
        ["tenant_id", "status", "flush_after"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_catalog_batches_tenant_id",
        "marketing_catalog_batches",
        ["tenant_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_catalog_batch_events_batch",
        "marketing_catalog_batch_events",
        ["tenant_id", "batch_id"],
        schema="public",
    )
    op.create_index(
        "ix_marketing_catalog_batch_events_tenant_id",
        "marketing_catalog_batch_events",
        ["tenant_id"],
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
