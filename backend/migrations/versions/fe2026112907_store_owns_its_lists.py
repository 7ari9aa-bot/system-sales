"""A store's size sets, colours, price lists and offers belong to the store, not the account.

Four uniqueness constraints were still tenant-wide, so a second store under one owner could not
use a colour called "بيج" or a price list coded "retail" because the first store already had one.
That is the same mistake the product slug and SKU carried before fe2026112902, and the rule is
the same: a commercial choice of one shop is that shop's, and only the account-wide things
(identity, subscriptions, numbering sequences) stay on the tenant.

- shop_size_sets and shop_colours gain workspace_id (they had none), backfilled to the account's
  first workspace, which is the store those rows were written for.
- price_lists and discount_rules already carry workspace_id; only the constraint moves.
- Every new unique index is NULLS NOT DISTINCT so a row with no workspace stays unique against
  itself instead of becoming unconstrained.
- Old constraints are dropped after the backfill, and the backfill cannot create a duplicate:
  the old constraint already made each tenant's names and codes unique.

Expense numbering stays on the tenant on purpose (see docs/reviews/constraint-ownership.md): a
document number is a sequence, and one sequence per account is what makes "EXP-2026-0001"
mean one thing in the ledger.

Revision ID: fe2026112907
Revises: fe2026112906
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112907"
down_revision = "fe2026112906"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. the two tables that never had a workspace column
    op.execute("ALTER TABLE shop_size_sets ADD COLUMN IF NOT EXISTS workspace_id UUID")
    op.execute("ALTER TABLE shop_colours ADD COLUMN IF NOT EXISTS workspace_id UUID")
    for table, constraint in (
        ("shop_size_sets", "fk_shop_size_sets_workspace"),
        ("shop_colours", "fk_shop_colours_workspace"),
    ):
        if not _has_constraint(table, constraint):
            op.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
                "FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE"
            )
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_workspace_id ON {table} (workspace_id)")

    # 2. the rows that exist were written for the account's first store
    for table in ("shop_size_sets", "shop_colours"):
        op.execute(
            f"""
            UPDATE {table} t
            SET workspace_id = (
                SELECT w.id FROM workspaces w
                WHERE w.tenant_id = t.tenant_id
                ORDER BY w.created_at ASC
                LIMIT 1
            )
            WHERE t.workspace_id IS NULL
            """
        )

    # 3. out with the tenant-wide constraints, in with the store-scoped indexes
    for table, name, index, column in (
        (
            "shop_size_sets",
            "uq_shop_size_sets_tenant_name",
            "uq_shop_size_sets_tenant_workspace_name",
            "name",
        ),
        (
            "shop_colours",
            "uq_shop_colours_tenant_name",
            "uq_shop_colours_tenant_workspace_name",
            "name",
        ),
        (
            "price_lists",
            "uq_price_lists_tenant_code",
            "uq_price_lists_tenant_workspace_code",
            "code",
        ),
        (
            "discount_rules",
            "uq_discount_rules_tenant_code",
            "uq_discount_rules_tenant_workspace_code",
            "code",
        ),
    ):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {index} "
            f"ON {table} (tenant_id, workspace_id, {column}) NULLS NOT DISTINCT"
        )


def downgrade() -> None:
    for table, name, index, column in (
        (
            "shop_size_sets",
            "uq_shop_size_sets_tenant_name",
            "uq_shop_size_sets_tenant_workspace_name",
            "name",
        ),
        (
            "shop_colours",
            "uq_shop_colours_tenant_name",
            "uq_shop_colours_tenant_workspace_name",
            "name",
        ),
        (
            "price_lists",
            "uq_price_lists_tenant_code",
            "uq_price_lists_tenant_workspace_code",
            "code",
        ),
        (
            "discount_rules",
            "uq_discount_rules_tenant_code",
            "uq_discount_rules_tenant_workspace_code",
            "code",
        ),
    ):
        op.execute(f"DROP INDEX IF EXISTS {index}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} UNIQUE (tenant_id, {column})")


def _has_constraint(table: str, name: str) -> bool:
    """True when the constraint is already there, so a re-run of this migration is harmless."""
    from sqlalchemy import text

    bind = op.get_bind()
    return bool(
        bind.execute(
            text(
                "SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
                "WHERE t.relname = :table AND c.conname = :name"
            ),
            {"table": table, "name": name},
        ).first()
    )
