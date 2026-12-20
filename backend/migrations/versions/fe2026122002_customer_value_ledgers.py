"""Customer value ledgers: store credit, gift cards, loyalty, preferences.

Revision ID: fe2026122002
Revises: fe2026122001
Create Date: 2026-12-20

Money the shop owes its customers — store credit, prepaid gift cards and
loyalty points — plus the consented apparel profile (size / colours /
occasions) and no-receipt returns settled as store credit. Each balance
is an account row (locked on write, never negative by check constraint)
with an append-only entry ledger beside it, the inventory-ledger shape.
Gift cards store only the SHA-256 hash of the code.

Bare table names throughout: the migration connection's search_path is
the application's, so the tables land beside ``customers`` wherever it
lives. RLS matches the canonical shape (FORCE + one ``tenant_isolation``
policy) and grants are wrapped in the ``pg_roles`` guard, as in
fe2026122001. No backfill: balances start at zero because no such money
existed before this migration, and inventing opening balances would be
a lie in the ledger.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026122002"
down_revision: str | None = "fe2026122001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_GUARD = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"

_TABLES = (
    "store_credit_accounts",
    "store_credit_entries",
    "gift_cards",
    "gift_card_entries",
    "loyalty_programs",
    "loyalty_accounts",
    "loyalty_entries",
    "customer_preferences",
    "no_receipt_returns",
)


def _tenant_columns() -> list[sa.Column]:
    return [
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
    ]


def _timestamps(*, updated: bool = True) -> list[sa.Column]:
    columns = [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        )
    ]
    if updated:
        columns.append(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            )
        )
    return columns


def _secure(table: str) -> None:
    op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
    op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    op.create_index(f"ix_{table}_location_id", table, ["location_id"])
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {_TENANT_GUARD}) "
        f"WITH CHECK (tenant_id = {_TENANT_GUARD})"
    )
    op.execute(
        "DO $$\nBEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN\n"
        f"        GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO sales_app;\n"
        "    END IF;\nEND\n$$;"
    )


def upgrade() -> None:
    op.create_table(
        "store_credit_accounts",
        *_tenant_columns(),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
        sa.Column("balance", sa.Numeric(14, 2), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "customer_id", "currency", name="uq_store_credit_account_customer"
        ),
        sa.CheckConstraint("balance >= 0", name="ck_store_credit_accounts_balance_non_negative"),
    )
    op.create_index(
        "ix_store_credit_accounts_tenant_customer",
        "store_credit_accounts",
        ["tenant_id", "customer_id"],
    )

    op.create_table(
        "store_credit_entries",
        *_tenant_columns(),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store_credit_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(31), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("reference_type", sa.String(31), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(127), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(updated=False),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_store_credit_entries_idempotency"
        ),
        sa.CheckConstraint("amount <> 0", name="ck_store_credit_entries_amount_non_zero"),
        sa.CheckConstraint(
            "balance_after >= 0", name="ck_store_credit_entries_balance_after_non_negative"
        ),
    )
    op.create_index(
        "ix_store_credit_entries_tenant_customer_created",
        "store_credit_entries",
        ["tenant_id", "customer_id", "created_at"],
    )

    op.create_table(
        "gift_cards",
        *_tenant_columns(),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_last4", sa.String(4), nullable=False),
        sa.Column("initial_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
        sa.Column("status", sa.String(15), server_default="active", nullable=False),
        sa.Column(
            "purchaser_customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "recipient_customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("recipient_name", sa.String(255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(255), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "code_hash", name="uq_gift_cards_tenant_code_hash"),
        sa.CheckConstraint("initial_amount > 0", name="ck_gift_cards_initial_positive"),
        sa.CheckConstraint(
            "balance >= 0 AND balance <= initial_amount",
            name="ck_gift_cards_balance_within_initial",
        ),
    )
    op.create_index(
        "ix_gift_cards_tenant_status_created",
        "gift_cards",
        ["tenant_id", "status", "created_at"],
    )

    op.create_table(
        "gift_card_entries",
        *_tenant_columns(),
        sa.Column(
            "gift_card_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("gift_cards.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(15), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(14, 2), nullable=False),
        sa.Column("reference_type", sa.String(31), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(127), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(updated=False),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_gift_card_entries_idempotency"
        ),
    )
    op.create_index(
        "ix_gift_card_entries_tenant_card_created",
        "gift_card_entries",
        ["tenant_id", "gift_card_id", "created_at"],
    )

    op.create_table(
        "loyalty_programs",
        *_tenant_columns(),
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "points_per_currency_unit", sa.Numeric(10, 4), server_default="1", nullable=False
        ),
        sa.Column("points_per_credit_unit", sa.Integer(), server_default="100", nullable=False),
        sa.Column("min_redeem_points", sa.Integer(), server_default="100", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "currency", name="uq_loyalty_programs_tenant_currency"),
        sa.CheckConstraint(
            "points_per_currency_unit > 0", name="ck_loyalty_programs_earn_rate_positive"
        ),
        sa.CheckConstraint(
            "points_per_credit_unit > 0", name="ck_loyalty_programs_redeem_rate_positive"
        ),
        sa.CheckConstraint(
            "min_redeem_points >= 1", name="ck_loyalty_programs_min_redeem_positive"
        ),
    )

    op.create_table(
        "loyalty_accounts",
        *_tenant_columns(),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("points_balance", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lifetime_earned", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lifetime_redeemed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "customer_id", name="uq_loyalty_accounts_customer"),
        sa.CheckConstraint("points_balance >= 0", name="ck_loyalty_accounts_balance_non_negative"),
    )
    op.create_index(
        "ix_loyalty_accounts_tenant_customer", "loyalty_accounts", ["tenant_id", "customer_id"]
    )

    op.create_table(
        "loyalty_entries",
        *_tenant_columns(),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("loyalty_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(15), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("balance_after", sa.Integer(), nullable=False),
        sa.Column("reference_type", sa.String(31), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("idempotency_key", sa.String(127), nullable=True),
        sa.Column(
            "created_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_timestamps(updated=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_loyalty_entries_idempotency"),
        sa.CheckConstraint("points <> 0", name="ck_loyalty_entries_points_non_zero"),
        sa.CheckConstraint(
            "balance_after >= 0", name="ck_loyalty_entries_balance_after_non_negative"
        ),
    )
    op.create_index(
        "ix_loyalty_entries_tenant_customer_created",
        "loyalty_entries",
        ["tenant_id", "customer_id", "created_at"],
    )

    op.create_table(
        "customer_preferences",
        *_tenant_columns(),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("preferred_size", sa.String(15), nullable=True),
        sa.Column(
            "preferred_colors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "occasions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "consent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("consents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("tenant_id", "customer_id", name="uq_customer_preferences_customer"),
    )
    op.create_index(
        "ix_customer_preferences_tenant_customer",
        "customer_preferences",
        ["tenant_id", "customer_id"],
    )

    op.create_table(
        "no_receipt_returns",
        *_tenant_columns(),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_variants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "warehouse_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("warehouses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("item_description", sa.String(255), nullable=False),
        sa.Column("quantity", sa.Integer(), server_default="1", nullable=False),
        sa.Column("condition", sa.String(15), server_default="sellable", nullable=False),
        sa.Column("credit_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
        sa.Column("restocked", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "store_credit_entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("store_credit_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "approved_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(127), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_no_receipt_returns_idempotency"
        ),
        sa.CheckConstraint("quantity >= 1", name="ck_no_receipt_returns_quantity_positive"),
        sa.CheckConstraint("credit_amount > 0", name="ck_no_receipt_returns_credit_positive"),
    )
    op.create_index(
        "ix_no_receipt_returns_tenant_customer_created",
        "no_receipt_returns",
        ["tenant_id", "customer_id", "created_at"],
    )

    for table in _TABLES:
        _secure(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)
