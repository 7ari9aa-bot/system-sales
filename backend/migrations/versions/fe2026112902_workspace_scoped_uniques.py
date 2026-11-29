"""a shop's own code is unique inside its workspace, not across the whole account

Revision ID: fe2026112902
Revises: fe2026112901

Seven keys were scoped to ``tenant_id`` alone, so the second branch of a shop could not open a
"Basics" brand, reuse a SKU, or name a register "Cairo-1" if another branch already had one. The
key now carries the workspace: the same value is free in another workspace, still unique inside
one, and a row with no workspace (the account's own) is still unique among itself — a plain
``(tenant_id, workspace_id, value)`` constraint would let duplicates through, because Postgres
treats NULL as distinct, so the workspace is coalesced to the nil UUID inside the index.

Two keys the report also lists are NOT here on purpose: purchase-order numbers and expense numbers
come out of ``document_counters`` (one counter per tenant, kind and year), so they stay unique
across the account until that counter itself is scoped — narrowing the key alone would change
nothing while the numbers keep coming from one sequence.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112902"
down_revision = "fe2026112901"
branch_labels = None
depends_on = None

#: ``(table, old constraint, new index, the column that must be unique)``.
KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("brands", "uq_brands_tenant_name", "uq_brands_tenant_workspace_name", "name"),
    ("products", "uq_products_tenant_slug", "uq_products_tenant_workspace_slug", "slug"),
    (
        "product_variants",
        "uq_product_variants_tenant_sku",
        "uq_product_variants_tenant_workspace_sku",
        "sku",
    ),
    ("warehouses", "uq_warehouses_tenant_code", "uq_warehouses_tenant_workspace_code", "code"),
    (
        "pos_profiles",
        "uq_pos_profiles_tenant_code",
        "uq_pos_profiles_tenant_workspace_code",
        "code",
    ),
    (
        "pos_registers",
        "uq_pos_registers_tenant_code",
        "uq_pos_registers_tenant_workspace_code",
        "code",
    ),
    ("price_lists", "uq_price_lists_tenant_code", "uq_price_lists_tenant_workspace_code", "code"),
)


def upgrade() -> None:
    for table, old, new, column in KEYS:
        op.drop_constraint(old, table, type_="unique")
        op.execute(
            f"CREATE UNIQUE INDEX {new} ON {table} "
            f"(tenant_id, COALESCE(workspace_id, '00000000-0000-0000-0000-000000000000'), {column})"
        )


def downgrade() -> None:
    for table, old, new, column in reversed(KEYS):
        op.execute(f"DROP INDEX IF EXISTS {new}")
        op.create_unique_constraint(old, table, ["tenant_id", column])
