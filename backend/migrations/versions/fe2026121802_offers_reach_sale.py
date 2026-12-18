"""Offers reach the sale: usage limits, eligibility pins, redemption ledger.

Revision ID: fe2026121802
Revises: fe2026121801
Create Date: 2026-12-18

The discount engine existed but nothing at the till or in order creation
called it: a coupon could be created and never applied, and there was no
record of a redemption. This revision adds what applying offers safely
needs:

- ``discount_rules.usage_limit`` / ``usage_limit_per_customer`` (NULL =
  unlimited), counted from the ledger below, never a counter column.
- ``discount_rules.warehouse_id`` / ``segment_id`` eligibility pins
  (NULL = every branch / every customer), SET NULL so deleting a branch or
  a segment widens the offer instead of deleting it.
- ``uq_discount_rules_tenant_code`` (from fe2026112614) is dropped. It made
  a code single-use for the life of the shop: creating this season's EID10
  after archiving or expiring last season's died on the unique constraint,
  although the service deliberately allows seasonal reuse and refuses only a
  second ACTIVE holder whose window overlaps. No partial unique index
  replaces it — one on active rows would also refuse a future
  non-overlapping window — so "one live holder at a time" stays a service
  check, with evaluation picking the eligible holder deterministically.
- ``discount_redemptions``: one row per offer taken off one order, written
  in the order's own transaction. ``(tenant_id, order_id, discount_rule_id)``
  is unique, so the same rule cannot redeem twice on the same order even
  outside the idempotency replay. Cancelling flips ``status`` to
  ``reversed``; limits count only ``redeemed`` rows.

Bare table names throughout: the migration connection's search_path is the
application's (``apparel, platform, public, extensions``), so these land
beside ``discount_rules`` wherever it lives. RLS matches the canonical
shape (FORCE + one ``tenant_isolation`` policy) and grants are wrapped in
the ``pg_roles`` guard, as in fe2026112614/fe2026112617.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121802"
down_revision: str | None = "fe2026121801"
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
    # Production diverged from fe2026112614: the (tenant_id, code) unique
    # constraint is absent there and a unique INDEX
    # ``uq_discount_rules_tenant_workspace_code`` on
    # (tenant_id, workspace_id, code) NULLS NOT DISTINCT stands in its
    # place. Both forbid seasonal code reuse, so both go; IF EXISTS keeps
    # fresh databases (constraint only) and production (index only) on the
    # same path. Without this the migration dies on its first statement,
    # the API deploy never completes, and workers crash-loop on the schema
    # guard — which also silences Pipecat voice, since it lives in workers.
    op.execute(
        "ALTER TABLE discount_rules "
        "DROP CONSTRAINT IF EXISTS uq_discount_rules_tenant_code"
    )
    op.execute("DROP INDEX IF EXISTS uq_discount_rules_tenant_workspace_code")
    op.add_column("discount_rules", sa.Column("usage_limit", sa.Integer(), nullable=True))
    op.add_column(
        "discount_rules", sa.Column("usage_limit_per_customer", sa.Integer(), nullable=True)
    )
    op.add_column(
        "discount_rules",
        sa.Column(
            "warehouse_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("warehouses.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "discount_rules",
        sa.Column(
            "segment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("segments.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_discount_rules_usage_limit",
        "discount_rules",
        "usage_limit IS NULL OR usage_limit >= 1",
    )
    op.create_check_constraint(
        "ck_discount_rules_usage_limit_per_customer",
        "discount_rules",
        "usage_limit_per_customer IS NULL OR usage_limit_per_customer >= 1",
    )

    op.create_table(
        "discount_redemptions",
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
            "discount_rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("discount_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("code", sa.String(length=31), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("channel", sa.String(length=31), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="redeemed", nullable=False),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount >= 0", name="ck_discount_redemptions_amount"),
        sa.CheckConstraint(
            "status IN ('redeemed', 'reversed')", name="ck_discount_redemptions_status"
        ),
    )
    op.create_index("ix_discount_redemptions_tenant_id", "discount_redemptions", ["tenant_id"])
    op.create_index(
        "ix_discount_redemptions_workspace_id", "discount_redemptions", ["workspace_id"]
    )
    op.create_index("ix_discount_redemptions_location_id", "discount_redemptions", ["location_id"])
    op.create_unique_constraint(
        "uq_discount_redemptions_order_rule",
        "discount_redemptions",
        ["tenant_id", "order_id", "discount_rule_id"],
    )
    op.create_index(
        "ix_discount_redemptions_tenant_rule",
        "discount_redemptions",
        ["tenant_id", "discount_rule_id", "status"],
    )
    op.create_index(
        "ix_discount_redemptions_tenant_rule_customer",
        "discount_redemptions",
        ["tenant_id", "discount_rule_id", "customer_id", "status"],
    )

    op.execute("ALTER TABLE discount_redemptions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE discount_redemptions FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON discount_redemptions "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        _GRANT_SALES_APP.format(
            grant="GRANT SELECT, INSERT, UPDATE, DELETE ON discount_redemptions TO sales_app"
        )
    )


def downgrade() -> None:
    # Recreating uq_discount_rules_tenant_code at the end of this downgrade
    # FAILS if seasonal reuse has already produced two rules carrying the
    # same code for one tenant (archived/expired beside live). That is the
    # honest outcome: the old schema cannot represent those rows, so the
    # operator must merge or rename the duplicates before downgrading past
    # this revision. Nothing is deleted here to force it through.
    op.drop_table("discount_redemptions")
    op.drop_constraint(
        "ck_discount_rules_usage_limit_per_customer", "discount_rules", type_="check"
    )
    op.drop_constraint("ck_discount_rules_usage_limit", "discount_rules", type_="check")
    op.drop_column("discount_rules", "segment_id")
    op.drop_column("discount_rules", "warehouse_id")
    op.drop_column("discount_rules", "usage_limit_per_customer")
    op.drop_column("discount_rules", "usage_limit")
    op.create_unique_constraint(
        "uq_discount_rules_tenant_code", "discount_rules", ["tenant_id", "code"]
    )
