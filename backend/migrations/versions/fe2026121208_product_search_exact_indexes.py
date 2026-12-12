"""Indexes for the product-search Exact Attribute Engine.

Revision ID: fe2026121208
Revises: fe2026121207
Create Date: 2026-12-12 00:00:00.000000

The exact-attribute filters (app/modules/catalog/services/
exact_attributes.py) are hard conditions read fresh on every search, so
each one needs an index that matches its predicate shape:

- colour/size equality inside ``product_variants.option_values`` under
  every key spelling (color/colour/اللون/لون, size/المقاس/مقاس) —
  functional indexes on the exact normalised expression the query uses
  (trim + case-fold + Arabic letter/digit folds + leading «ال» dropped,
  so «احمر» asked finds «الأحمر» stored). A GIN ``jsonb_path_ops``
  index was measured first and rejected: it serves ``@>`` containment,
  but the engine needs normalised equality, which containment cannot
  express — EXPLAIN showed the GIN index unused.
- material/season and brand/category name equality — the same
  normalised expression; the existing ``ix_products_tenant_season`` /
  ``_material`` are case-sensitive and cannot serve it.
- SKU exact/prefix — (tenant_id, lower(sku)); the unique index is
  case-sensitive. Partial contains recall is a LIKE scan within the
  tenant, bounded by the other hard filters and LIMIT.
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

# Must stay character-identical to _norm_sql in exact_attributes.py:
# PostgreSQL only uses a functional index for a matching expression.
_FOLD_FROM = "أإآٱةىئؤ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹ًٌٍَُِّْٰـ"
_FOLD_TO = "ااااهييو01234567890123456789"


def _norm(expr: str) -> str:
    folded = f"translate(lower(trim(coalesce({expr}, ''))), '{_FOLD_FROM}', '{_FOLD_TO}')"
    return (
        f"(CASE WHEN starts_with({folded}, 'ال') AND length({folded}) > 4 "
        f"THEN substr({folded}, 3) ELSE {folded} END)"
    )


def _option_index(name: str, key: str) -> tuple[str, str]:
    return (
        name,
        f"CREATE INDEX IF NOT EXISTS {name} "
        f"ON product_variants (tenant_id, {_norm(f"option_values->>'{key}'")})",
    )


_INDEXES = (
    _option_index("ix_product_variants_tenant_color_norm", "color"),
    _option_index("ix_product_variants_tenant_colour_norm", "colour"),
    _option_index("ix_product_variants_tenant_color_ar_norm", "اللون"),
    _option_index("ix_product_variants_tenant_color_ar2_norm", "لون"),
    _option_index("ix_product_variants_tenant_size_norm", "size"),
    _option_index("ix_product_variants_tenant_size_ar_norm", "المقاس"),
    _option_index("ix_product_variants_tenant_size_ar2_norm", "مقاس"),
    (
        "ix_products_tenant_material_norm",
        "CREATE INDEX IF NOT EXISTS ix_products_tenant_material_norm "
        f"ON products (tenant_id, {_norm('material')})",
    ),
    (
        "ix_products_tenant_season_norm",
        "CREATE INDEX IF NOT EXISTS ix_products_tenant_season_norm "
        f"ON products (tenant_id, {_norm('season')})",
    ),
    (
        "ix_brands_tenant_name_norm",
        "CREATE INDEX IF NOT EXISTS ix_brands_tenant_name_norm "
        f"ON brands (tenant_id, {_norm('name')})",
    ),
    (
        "ix_categories_tenant_name_norm",
        "CREATE INDEX IF NOT EXISTS ix_categories_tenant_name_norm "
        f"ON categories (tenant_id, {_norm('name')})",
    ),
    (
        "ix_product_variants_tenant_sku_lower",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_tenant_sku_lower "
        "ON product_variants (tenant_id, lower(coalesce(sku, '')))",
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
