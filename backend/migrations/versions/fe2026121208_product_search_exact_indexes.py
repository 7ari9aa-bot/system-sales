"""Indexes for the product-search Exact Attribute Engine.

Revision ID: fe2026121208
Revises: fe2026121207
Create Date: 2026-12-12 00:00:00.000000

The exact-attribute filters (app/modules/catalog/services/
exact_attributes.py) are hard conditions read fresh on every search, so
each one needs an index that matches its predicate shape:

- colour/size equality inside ``product_variants.option_values`` —
  functional indexes on the exact expressions the query uses
  (``lower(trim(option_values->>'color'))`` and the Arabic key
  spellings). A GIN ``jsonb_path_ops`` index was measured first and
  rejected: it serves ``@>`` containment, but the engine needs
  trim+case-fold equality («m» asked, «M» stored), which containment
  cannot express — EXPLAIN showed the GIN index unused.
- material/season trim+case-fold equality on products — functional
  indexes on the exact expression the query uses; the existing
  ``ix_products_tenant_season``/``_material`` are case-sensitive and
  cannot serve ``lower(trim(...))``.
- barcode value-only lookup — the unique index is
  (tenant_id, type, value), so a value-only probe cannot use its
  leading columns past tenant; (tenant_id, value) closes that.
- availability aggregation per variant — the unique index is
  (tenant_id, warehouse_id, variant_id); summing one variant across
  warehouses needs variant before warehouse.
- price range within a tenant — (tenant_id, price) on variants.

No extension, no new table, no data change: indexes only, so downgrade
is dropping them and the old code paths are untouched either way.
Plain CREATE INDEX (not CONCURRENTLY) matches the house style of the
search migrations (fe2026101714); catalogue tables are small enough
that the brief write lock is acceptable, and IF NOT EXISTS keeps a
re-run after a partial failure safe.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "fe2026121208"
down_revision: str | None = "fe2026121207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    (
        "ix_product_variants_tenant_color_lower",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_color_lower "
        "ON product_variants (tenant_id, lower(trim(coalesce(option_values->>'color', ''))))",
    ),
    (
        "ix_product_variants_tenant_color_ar_lower",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_color_ar_lower "
        "ON product_variants (tenant_id, lower(trim(coalesce(option_values->>'اللون', ''))))",
    ),
    (
        "ix_product_variants_tenant_size_lower",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_size_lower "
        "ON product_variants (tenant_id, lower(trim(coalesce(option_values->>'size', ''))))",
    ),
    (
        "ix_product_variants_tenant_size_ar_lower",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_size_ar_lower "
        "ON product_variants (tenant_id, lower(trim(coalesce(option_values->>'المقاس', ''))))",
    ),
    (
        "ix_products_tenant_material_lower",
        "CREATE INDEX IF NOT EXISTS ix_products_tenant_material_lower "
        "ON products (tenant_id, lower(trim(coalesce(material, ''))))",
    ),
    (
        "ix_products_tenant_season_lower",
        "CREATE INDEX IF NOT EXISTS ix_products_tenant_season_lower "
        "ON products (tenant_id, lower(trim(coalesce(season, ''))))",
    ),
    (
        "ix_product_identifiers_tenant_value",
        "CREATE INDEX IF NOT EXISTS ix_product_identifiers_tenant_value "
        "ON product_identifiers (tenant_id, value)",
    ),
    (
        "ix_inventory_balances_tenant_variant_wh",
        "CREATE INDEX IF NOT EXISTS ix_inventory_balances_tenant_variant_wh "
        "ON inventory_balances (tenant_id, variant_id, warehouse_id)",
    ),
    (
        "ix_product_variants_tenant_price",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_price "
        "ON product_variants (tenant_id, price)",
    ),
)


def upgrade() -> None:
    for _name, ddl in _INDEXES:
        op.execute(ddl)


def downgrade() -> None:
    for name, _ddl in reversed(_INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
