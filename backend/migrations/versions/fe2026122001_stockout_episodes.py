"""Stockout episodes: when a size ran out, and for how long.

Revision ID: fe2026122001
Revises: fe2026121903
Create Date: 2026-12-20

Until now a sold-out size left no measurable trace: the balance said 0,
but nobody could say since when, how often, or how long the shelf stayed
empty — so "we keep running out of M" was an anecdote, not a number.
``stockout_episodes`` records one row per continuous stretch where a
variant had nothing sellable (``on_hand - quarantined``, the shop's own
out-of-stock definition) at one warehouse. It opens on the transition
to zero and closes when sellable stock returns; the partial unique
index makes a second open episode for the same shelf unrepresentable.

No backfill: variants already at zero when this lands get no fabricated
``opened_at``. Their episode starts the next time they sell out after
being stocked, and the decision report names the pre-recording zeros
separately with their duration honestly unknown.

Bare table names throughout: the migration connection's search_path is
the application's (``apparel, platform, public, extensions``), so the
table lands beside ``inventory_balances`` wherever it lives. RLS matches
the canonical shape (FORCE + one ``tenant_isolation`` policy) and the
grant is wrapped in the ``pg_roles`` guard, as in fe2026121803.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122001"
down_revision: str | None = "fe2026121903"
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


def upgrade() -> None:
    op.create_table(
        "stockout_episodes",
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
            "warehouse_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("warehouses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            # clock_timestamp(), not now(): now() is the transaction
            # start. A refill transaction that began before the episode
            # opened would otherwise stamp closed_at < opened_at and
            # abort on ck_stockout_episodes_closed_after_opened, and a
            # long emptying transaction would backdate opened_at before
            # the previous episode closed (overlap). Episode writes
            # happen under the balance row lock, so wall-clock stamps
            # are ordered by the lock.
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cause", sa.String(length=31), nullable=False),
        # No FK on purpose: a pointer into the append-only ledger, like
        # inventory_movements.reference_id.
        sa.Column("opening_movement_id", postgresql.UUID(as_uuid=True), nullable=True),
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
            "closed_at IS NULL OR closed_at >= opened_at",
            name="ck_stockout_episodes_closed_after_opened",
        ),
    )
    op.create_index("ix_stockout_episodes_tenant_id", "stockout_episodes", ["tenant_id"])
    op.create_index("ix_stockout_episodes_workspace_id", "stockout_episodes", ["workspace_id"])
    op.create_index("ix_stockout_episodes_location_id", "stockout_episodes", ["location_id"])
    op.create_index(
        "uq_stockout_episodes_one_open",
        "stockout_episodes",
        ["tenant_id", "warehouse_id", "variant_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_index(
        "ix_stockout_episodes_tenant_opened",
        "stockout_episodes",
        ["tenant_id", "opened_at"],
    )
    op.create_index(
        "ix_stockout_episodes_tenant_variant",
        "stockout_episodes",
        ["tenant_id", "variant_id", "opened_at"],
    )

    op.execute("ALTER TABLE stockout_episodes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE stockout_episodes FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON stockout_episodes "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        _GRANT_SALES_APP.format(
            grant="GRANT SELECT, INSERT, UPDATE, DELETE ON stockout_episodes TO sales_app"
        )
    )


def downgrade() -> None:
    op.drop_table("stockout_episodes")
