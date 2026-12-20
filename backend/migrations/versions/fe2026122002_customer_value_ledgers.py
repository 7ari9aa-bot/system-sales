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

The three entry ledgers are append-only in two layers, the
``customer_ledger`` shape (fe2026112005): the application role is
granted SELECT and INSERT only (``scripts/provision.py`` re-freezes
UPDATE/DELETE after its blanket grant), and a row trigger refuses
UPDATE for every role and DELETE outside tenant offboarding. The
offboarding guarded function is extended with tenant-scoped deletes
for the three ledgers, following fe2026120803.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.versions.fe2026120317_offboarding_guard_and_grant_helpers import (
    _GUARDED_FUNCTION_SQL,
)
from migrations.versions.fe2026120803_offboarding_guarded_hardened_tables import (
    _ANCHOR as _GUARDED_ANCHOR,
)
from migrations.versions.fe2026120803_offboarding_guarded_hardened_tables import (
    _EXTRA_DELETES as _GUARDED_EXTRA_DELETES_0803,
)
from migrations.versions.fe2026120803_offboarding_guarded_hardened_tables import (
    _FUNCTION_TABLES as _GUARDED_FUNCTION_TABLES_0803,
)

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

#: Append-only ledgers: SELECT + INSERT for the application role, a
#: trigger behind the grants, and guarded offboarding deletes.
_LEDGER_TABLES = ("store_credit_entries", "gift_card_entries", "loyalty_entries")

_APPEND_ONLY_FN = "customer_value_ledger_append_only"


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
    if table in _LEDGER_TABLES:
        # Append-only: SELECT and INSERT only, and an explicit REVOKE so
        # default privileges cannot hand UPDATE/DELETE back.
        grants = (
            f"        GRANT SELECT, INSERT ON {table} TO sales_app;\n"
            f"        REVOKE UPDATE, DELETE ON {table} FROM sales_app;\n"
        )
    else:
        grants = f"        GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO sales_app;\n"
    op.execute(
        "DO $$\nBEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN\n"
        + grants
        + "    END IF;\nEND\n$$;"
    )


_SCHEMA_ORDER = {"apparel": 0, "platform": 1, "public": 2}
_FUNCTION_SEARCH_PATH = "apparel, platform, public, pg_temp"

#: Inserted into the guarded body (after the fe2026120803 deletes):
#: the three customer-value ledgers, tenant-scoped. The append-only
#: trigger admits DELETE while the tenant is offboarding/deleted, which
#: is exactly the state the guarded function already asserted.
_LEDGER_DELETES = """                -- fe2026122002: customer-value ledgers
                -- (append-only; DELETE revoked from sales_app).
                DELETE FROM public.store_credit_entries
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.gift_card_entries
                    WHERE tenant_id = p_tenant_id;
                DELETE FROM public.loyalty_entries
                    WHERE tenant_id = p_tenant_id;
"""


def _table_schemas(tables: Collection[str]) -> dict[str, str]:
    """Live schema per table across apparel/platform/public (fe2026120803)."""
    bind = op.get_bind()
    if bind is None:
        return {}
    rows = bind.execute(
        sa.text(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema IN ('apparel', 'platform', 'public') "
            "AND table_name = ANY(:tables)"
        ),
        {"tables": list(tables)},
    )
    found: dict[str, str] = {}
    for schema, table in rows:
        if table not in found or _SCHEMA_ORDER[schema] < _SCHEMA_ORDER[found[table]]:
            found[table] = schema
    return found


def _guarded_function_sql(*, extended: bool) -> str:
    sql = _GUARDED_FUNCTION_SQL
    assert _GUARDED_ANCHOR in sql, "fe2026122002: guarded body anchor drifted"
    extra = _GUARDED_EXTRA_DELETES_0803 + (_LEDGER_DELETES if extended else "")
    sql = sql.replace(_GUARDED_ANCHOR, extra + _GUARDED_ANCHOR, 1)
    tables = tuple(_GUARDED_FUNCTION_TABLES_0803) + _LEDGER_TABLES
    schemas = _table_schemas(tables)
    for table in tables:
        if schemas.get(table) == "apparel":
            sql = sql.replace(f"public.{table}", f"apparel.{table}")
    return sql.replace(
        "SET search_path = public, pg_temp",
        f"SET search_path = {_FUNCTION_SEARCH_PATH}",
    )


def _apply_guarded_function(*, extended: bool) -> None:
    op.execute(_guarded_function_sql(extended=extended))
    op.execute("REVOKE ALL ON FUNCTION public.offboarding_delete_guarded_rows(uuid) FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sales_app') THEN
                GRANT EXECUTE ON FUNCTION
                    public.offboarding_delete_guarded_rows(uuid) TO sales_app;
            END IF;
        END $$;
        """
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
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_store_credit_accounts_currency"),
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
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_store_credit_entries_currency"),
        sa.CheckConstraint(
            "kind IN ('issue','redeem','adjust','refund','no_receipt_return','loyalty_redemption')",
            name="ck_store_credit_entries_kind",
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
        sa.CheckConstraint("initial_amount <= 100000", name="ck_gift_cards_initial_within_limit"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_gift_cards_currency"),
        sa.CheckConstraint(
            "status IN ('active','redeemed','void','expired')", name="ck_gift_cards_status"
        ),
        sa.CheckConstraint(
            "expires_at IS NULL OR expires_at > created_at", name="ck_gift_cards_expiry_future"
        ),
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
        sa.Column("currency", sa.String(3), server_default="EGP", nullable=False),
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
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_gift_card_entries_currency"),
        sa.CheckConstraint(
            "kind IN ('issue','redeem','refund','void','expire')", name="ck_gift_card_entries_kind"
        ),
        sa.CheckConstraint(
            "balance_after >= 0", name="ck_gift_card_entries_balance_after_non_negative"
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
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_loyalty_programs_currency"),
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
        # No points_balance >= 0 check: an earn clawback on a cancelled/
        # refunded order may drive the balance negative (a debt future
        # earnings offset) rather than blocking the refund.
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
            "kind IN ('earn','redeem','adjust','earn_reversal')",
            name="ck_loyalty_entries_kind",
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
        sa.CheckConstraint(
            "credit_amount <= 100000", name="ck_no_receipt_returns_credit_within_limit"
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_no_receipt_returns_currency"),
        sa.CheckConstraint(
            "condition IN ('sellable','damaged')", name="ck_no_receipt_returns_condition"
        ),
    )
    op.create_index(
        "ix_no_receipt_returns_tenant_customer_created",
        "no_receipt_returns",
        ["tenant_id", "customer_id", "created_at"],
    )

    for table in _TABLES:
        _secure(table)

    # Append-only trigger behind the grants: UPDATE is refused for every
    # role; DELETE only while the tenant is offboarding/deleted (or gone,
    # the cascade case) — the guarded function below is the one caller.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.{_APPEND_ONLY_FN}() RETURNS trigger
        LANGUAGE plpgsql AS $guard$
        DECLARE
            _state text;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT lifecycle_state INTO _state
                  FROM public.tenants WHERE id = OLD.tenant_id;
                IF NOT FOUND OR _state IN ('offboarding', 'deleted') THEN
                    RETURN OLD;
                END IF;
            END IF;
            RAISE EXCEPTION
                'customer value ledger entry % cannot be %: post a reversal instead',
                OLD.id, TG_OP
                USING HINT = 'the ledger is append-only';
        END
        $guard$
        """
    )
    for table in _LEDGER_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {_APPEND_ONLY_FN} ON {table}")
        op.execute(
            f"CREATE TRIGGER {_APPEND_ONLY_FN} "
            f"BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION public.{_APPEND_ONLY_FN}()"
        )

    _apply_guarded_function(extended=True)


def downgrade() -> None:
    _apply_guarded_function(extended=False)
    for table in _LEDGER_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {_APPEND_ONLY_FN} ON {table}")
    op.execute(f"DROP FUNCTION IF EXISTS public.{_APPEND_ONLY_FN}()")
    for table in reversed(_TABLES):
        op.drop_table(table)
