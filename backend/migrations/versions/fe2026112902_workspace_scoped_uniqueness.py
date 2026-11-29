"""A unique key belongs to the workspace that owns the row, not to the whole tenant.

The shop's handle for a product, the SKU on a variant, the POS profile's code and the
purchase order's number were unique per ``tenant``. A tenant is the account: one owner
paying for one or more shops. So the second shop under the same owner could not use the
SKU ``TS-BLK-M`` even though it is a different shop with its own stock, its own shelf and
its own supplier, and the failure arrived as a 409 on a product the owner had every right
to create.

The five keys move to ``(tenant_id, workspace_id, key)``. The subtlety is the row with no
workspace: ``workspace_id`` is nullable, and that NULL means "this row belongs to the whole
tenant", which must stay unique against itself. Postgres treats every NULL as distinct, so
a plain unique index on the three columns would quietly stop constraining those rows and
let the same slug exist twice, tenant-wide. ``NULLS NOT DISTINCT`` (Postgres 15) is what
makes the NULL a value for this index, so the tenant-wide row keeps its old guarantee.

Nothing is deleted: the old constraints are dropped and replaced by indexes over the same
data, so no row can fail the new key that satisfied the old one — every old row is unique
on ``(tenant_id, key)`` and therefore also on the wider tuple.
"""

from __future__ import annotations

from alembic import op

revision = "fe2026112902"
down_revision = "fe2026112901"
branch_labels = None
depends_on = None

#: (table, old constraint, new index, key column)
KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("products", "uq_products_tenant_slug", "uq_products_tenant_workspace_slug", "slug"),
    (
        "product_variants",
        "uq_product_variants_tenant_sku",
        "uq_product_variants_tenant_workspace_sku",
        "sku",
    ),
    ("brands", "uq_brands_tenant_name", "uq_brands_tenant_workspace_name", "name"),
    (
        "pos_profiles",
        "uq_pos_profiles_tenant_code",
        "uq_pos_profiles_tenant_workspace_code",
        "code",
    ),
    (
        "purchase_orders",
        "uq_purchase_orders_tenant_number",
        "uq_purchase_orders_tenant_workspace_number",
        "number",
    ),
)


def _refuse_old_server() -> None:
    """The check belongs in SQL, not in Python: `op.get_bind()` is None in offline mode
    (`alembic upgrade --sql`), and a guard that disappears exactly when someone is
    reviewing the script by hand is not a guard."""
    op.execute(
        """
        DO $$
        BEGIN
            IF current_setting('server_version_num')::int < 150000 THEN
                RAISE EXCEPTION
                    'workspace-scoped uniqueness needs Postgres 15 for NULLS NOT DISTINCT; '
                    'a NULL workspace_id must stay unique against itself and no older '
                    'Postgres can express that in a unique index';
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    _refuse_old_server()
    for table, old_constraint, new_index, column in KEYS:
        op.execute(f'ALTER TABLE apparel."{table}" DROP CONSTRAINT IF EXISTS "{old_constraint}"')
        op.execute(f'DROP INDEX IF EXISTS apparel."{new_index}"')
        op.execute(
            f'CREATE UNIQUE INDEX "{new_index}" ON apparel."{table}" '
            f'(tenant_id, workspace_id, "{column}") NULLS NOT DISTINCT'
        )


def downgrade() -> None:
    for table, old_constraint, new_index, column in KEYS:
        op.execute(f'DROP INDEX IF EXISTS apparel."{new_index}"')
        op.execute(
            f'ALTER TABLE apparel."{table}" ADD CONSTRAINT "{old_constraint}" '
            f'UNIQUE (tenant_id, "{column}")'
        )
