"""Analytics phase 0+1: daily aggregates, inventory snapshot, chat->order link.

Revision ID: fe2026120902
Revises: fe2026120901
Create Date: 2026-12-09

New tenant tables (daily sales/variant rollups, daily inventory snapshot,
rollup watermarks) each created WITH row-level security in this same
migration, per the seasons/collections precedent — the boot reconciler
refuses a tenant table without it. All start empty; the rollup job fills
them idempotently and backfill is a re-run over a date range, so nothing
changes for a shop until the job runs.

``orders.conversation_id`` is the phase-0 capture fix for chat->order
attribution: nullable, no FK (orders must not import conversations),
NULL on every legacy row. The chat funnel reports link coverage instead
of guessing attribution for unlinked orders.

Downgrade drops exactly what this migration added.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026120902"
down_revision: str | None = "fe2026120901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = (
    "analytics_daily_sales",
    "analytics_daily_variant",
    "analytics_inventory_snapshot_daily",
    "analytics_rollup_watermarks",
)


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    op.execute(
        f"""CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = {_TENANT_GUARD})
            WITH CHECK (tenant_id = {_TENANT_GUARD})"""
    )
    op.execute(
        f"""DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO sales_app;
          END IF;
        END
        $$"""
    )


def _tenant_fk() -> sa.Column:
    return sa.Column(
        "tenant_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _id() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "analytics_daily_sales",
        _id(),
        _tenant_fk(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(31), nullable=False, server_default="unrecorded"),
        sa.Column("orders_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("units", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_item_revenue", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("discount_total", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "tenant_id", "day", "channel", name="ix_analytics_daily_sales_tenant_day"
        ),
    )
    op.create_table(
        "analytics_daily_variant",
        _id(),
        _tenant_fk(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("units_sold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("units_returned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_revenue", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("cost", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("units_without_cost", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "tenant_id", "day", "variant_id", name="ix_analytics_daily_variant_tenant_day"
        ),
    )
    op.create_table(
        "analytics_inventory_snapshot_daily",
        _id(),
        _tenant_fk(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("warehouse_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("on_hand", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("value_at_cost", sa.Numeric(18, 2), nullable=True),
        sa.UniqueConstraint(
            "tenant_id",
            "day",
            "variant_id",
            "warehouse_id",
            name="ix_analytics_inventory_snapshot_tenant_day",
        ),
    )
    op.create_table(
        "analytics_rollup_watermarks",
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("rolled_through", sa.Date(), nullable=True),
        sa.Column("snapshot_through", sa.Date(), nullable=True),
    )
    for table in _TABLES:
        _rls(table)
    op.add_column(
        "orders", sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_index(
        "ix_orders_tenant_conversation", "orders", ["tenant_id", "conversation_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_orders_tenant_conversation", table_name="orders")
    op.drop_column("orders", "conversation_id")
    for table in reversed(_TABLES):
        op.drop_table(table)
