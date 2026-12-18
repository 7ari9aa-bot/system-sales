"""Website catalog contract, BOPIS fulfillment, draft-cart checkout links.

Revision ID: fe2026121803
Revises: fe2026121802
Create Date: 2026-12-18

Three gaps closed together because they are one selling path:

- The website catalog now exposes every variant (id, own price, own stock)
  in the tenant's currency, so a storefront can sell what it displays. That
  half is code-only; no schema change.
- ``orders`` gains the fulfillment model: ``fulfillment_type``
  (pickup | delivery, NULL = never recorded) and, for pickup
  (buy online, pick up in store), the warehouse the stock is reserved at
  plus the point's name/address snapshotted at booking. A check constraint
  keeps a pickup point off a non-pickup order.
- ``draft_carts``: a basket the merchant builds and sends as a checkout
  link. Only the token's SHA-256 hash is stored. The draft holds no stock;
  checkout reserves atomically and marks the draft completed in the same
  transaction. ``resolve_draft_cart_tenant`` is the minimal SECURITY
  DEFINER surface the public link needs (token hash -> tenant, nothing
  else), mirroring ``resolve_channel_tenant``; after it answers, the
  session is tenant-bound and RLS governs every read/write.

Bare table names throughout: the migration connection's search_path is the
application's (``apparel, platform, public, extensions``), so these land
beside ``orders`` wherever it lives. The resolver function is created in
``public`` (where the other resolvers live) with its own pinned
search_path so its body finds ``draft_carts`` in either schema. RLS
matches the canonical shape (FORCE + one ``tenant_isolation`` policy) and
grants are wrapped in the ``pg_roles`` guard, as in fe2026121802.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121803"
down_revision: str | None = "fe2026121802"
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
    # --- orders: the fulfillment model -----------------------------------
    op.add_column("orders", sa.Column("fulfillment_type", sa.String(length=15), nullable=True))
    op.add_column(
        "orders",
        sa.Column(
            "pickup_warehouse_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("warehouses.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "orders", sa.Column("pickup_point_name", sa.String(length=255), nullable=True)
    )
    op.add_column("orders", sa.Column("pickup_point_address", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_orders_fulfillment_type",
        "orders",
        "fulfillment_type IS NULL OR fulfillment_type IN ('pickup', 'delivery')",
    )
    op.create_check_constraint(
        "ck_orders_pickup_point_only_for_pickup",
        "orders",
        "NOT (pickup_warehouse_id IS NOT NULL "
        "AND fulfillment_type IS DISTINCT FROM 'pickup')",
    )

    # --- draft_carts ------------------------------------------------------
    op.create_table(
        "draft_carts",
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
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=15), server_default="open", nullable=False),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column("customer_phone", sa.String(length=31), nullable=True),
        sa.Column("fulfillment_type", sa.String(length=15), nullable=True),
        sa.Column(
            "pickup_warehouse_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("warehouses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "completed_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
            "status IN ('open', 'completed', 'cancelled', 'expired')",
            name="ck_draft_carts_status",
        ),
        sa.CheckConstraint(
            "fulfillment_type IS NULL OR fulfillment_type IN ('pickup', 'delivery')",
            name="ck_draft_carts_fulfillment_type",
        ),
    )
    op.create_index("ix_draft_carts_tenant_id", "draft_carts", ["tenant_id"])
    op.create_index("ix_draft_carts_workspace_id", "draft_carts", ["workspace_id"])
    op.create_index("ix_draft_carts_location_id", "draft_carts", ["location_id"])
    op.create_unique_constraint("uq_draft_carts_token_hash", "draft_carts", ["token_hash"])
    op.create_index(
        "ix_draft_carts_tenant_status", "draft_carts", ["tenant_id", "status", "created_at"]
    )

    op.execute("ALTER TABLE draft_carts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE draft_carts FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON draft_carts "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        _GRANT_SALES_APP.format(
            grant="GRANT SELECT, INSERT, UPDATE, DELETE ON draft_carts TO sales_app"
        )
    )

    # --- the public link's tenant resolver --------------------------------
    # Minimal surface: a token hash in, a tenant id (or NULL) out. It reads
    # no basket content and answers for cancelled/expired/completed drafts
    # too, so the checkout page can say honestly which state the link is in
    # instead of pretending it never existed.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.resolve_draft_cart_tenant(p_token_hash text)
        RETURNS uuid
        LANGUAGE sql
        STABLE SECURITY DEFINER
        SET search_path TO 'apparel', 'platform', 'public', 'pg_temp'
        AS $function$
            SELECT d.tenant_id
              FROM draft_carts d
             WHERE d.token_hash = p_token_hash
             LIMIT 1
        $function$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.resolve_draft_cart_tenant(text) FROM PUBLIC")
    op.execute(
        _GRANT_SALES_APP.format(
            grant="GRANT EXECUTE ON FUNCTION public.resolve_draft_cart_tenant(text) "
            "TO sales_app"
        )
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.resolve_draft_cart_tenant(text)")
    op.drop_table("draft_carts")
    op.drop_constraint("ck_orders_pickup_point_only_for_pickup", "orders", type_="check")
    op.drop_constraint("ck_orders_fulfillment_type", "orders", type_="check")
    op.drop_column("orders", "pickup_point_address")
    op.drop_column("orders", "pickup_point_name")
    op.drop_column("orders", "pickup_warehouse_id")
    op.drop_column("orders", "fulfillment_type")
