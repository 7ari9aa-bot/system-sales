"""Arabic-folded FTS + pg_trgm candidate indexes for product search.

Revision ID: fe2026121208
Revises: fe2026121207
Create Date: 2026-12-12

Inventory this builds on (main 52137bc8): ``products.search_ts`` (title 'A',
description 'B', UNfolded) with a GIN index from b2e3d4f5a6c7, and raw-title
pg_trgm GIN indexes on products/product_variants from fe2026101714. What was
missing, and all this revision adds:

- A folded vector: ``search_norm_ts`` on products (title/slug 'A',
  material/season 'B', description 'C') and product_variants (title/SKU 'A',
  option VALUES 'B' — colour/size as stored, keys excluded). The fold
  (hamza/taa-marbuta/alef-maqsura/cheh, tashkeel, Arabic-Indic digits, Latin
  case) is the immutable expression ``app.core.sql.arabic_norm_sql`` emits,
  carried here as a literal because a migration must replay without app code;
  tests/test_product_search_fts_trgm.py pins the two equal. Unfolded, FTS
  could never match «احمر» against a title stored «أحمر» — the exact spelling
  gap the cashier search already bridges with regexes.
- Folded text columns (``title_norm``/``sku_norm``/``name_norm``) with
  pg_trgm GIN indexes, so the typo arm scores folded text on both sides.
  Stored columns, not expression indexes, on purpose: measured on 3k rows,
  the planner prefers a seq scan over the trigram index at catalogue scale
  and then pays the fold's regexp_replace on every row (~108ms vs ~2.4ms
  index-backed, throttled CPU). A stored fold is computed once on write;
  the scan that remains only pays word_similarity.
- Compact-code btree indexes (tenant_id, separators-stripped SKU / identifier
  value) so ``R ٠٠٢٩٩٩`` resolves to ``R-002999`` by identity, not similarity.

No price, no stock, no money anywhere in these expressions: names, codes and
attributes only. Price/stock are structured facts read from their own tables;
folding them into search text would let a stale index guess at facts.

No new table, so no new RLS policy or offboarding manifest entry: the columns
and indexes live on existing tenant-scoped tables and inherit their FORCE RLS
and tenant deletion. Additive and backward-compatible — old code ignores the
new columns; the existing ``search_ts`` and raw trgm indexes stay untouched
for their current callers. Downgrade drops exactly what upgrade added (the
pg_trgm extension stays, as fe2026101714 left it).

Cost note, same as b2e3d4f5a6c7: STORED generated columns rewrite their table
under ACCESS EXCLUSIVE. Replay on a database with live traffic accordingly.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "fe2026121208"
down_revision: str | None = "fe2026121207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# table -> GENERATED ALWAYS expression. Literals on purpose (see docstring);
# the op.add_column calls below spell their table names literally too, so the
# AST column-parity guard in test_migrations.py can see them.
_SEARCH_NORM_TS: dict[str, str] = {
    "products": (
        "(setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(title, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'A') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(slug, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'A') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(material, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'B') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(season, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'B') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(description, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'C'))"
    ),
    "product_variants": (
        "(setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(title, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'A') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(sku, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'A') || "
        "setweight(to_tsvector('simple', lower(translate(regexp_replace(coalesce(jsonb_path_query_array(coalesce(option_values, '{}'::jsonb), '$.*')::text, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))), 'B'))"
    ),
}

# (table, column) -> folded-text GENERATED expression, same literal rule.
_NORM_TEXT: dict[tuple[str, str], str] = {
    ("products", "title_norm"): "lower(translate(regexp_replace(coalesce(title, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))",
    ("product_variants", "title_norm"): "lower(translate(regexp_replace(coalesce(title, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))",
    ("product_variants", "sku_norm"): "lower(translate(regexp_replace(coalesce(sku, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))",
    ("brands", "name_norm"): "lower(translate(regexp_replace(coalesce(name, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))",
    ("categories", "name_norm"): "lower(translate(regexp_replace(coalesce(name, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789'))",
}


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.add_column(
        "products",
        sa.Column(
            "search_norm_ts",
            postgresql.TSVECTOR,
            sa.Computed(_SEARCH_NORM_TS["products"], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "product_variants",
        sa.Column(
            "search_norm_ts",
            postgresql.TSVECTOR,
            sa.Computed(_SEARCH_NORM_TS["product_variants"], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "products",
        sa.Column(
            "title_norm",
            sa.Text,
            sa.Computed(_NORM_TEXT[("products", "title_norm")], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "product_variants",
        sa.Column(
            "title_norm",
            sa.Text,
            sa.Computed(_NORM_TEXT[("product_variants", "title_norm")], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "product_variants",
        sa.Column(
            "sku_norm",
            sa.Text,
            sa.Computed(_NORM_TEXT[("product_variants", "sku_norm")], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "brands",
        sa.Column(
            "name_norm",
            sa.Text,
            sa.Computed(_NORM_TEXT[("brands", "name_norm")], persisted=True),
            nullable=True,
        ),
    )
    op.add_column(
        "categories",
        sa.Column(
            "name_norm",
            sa.Text,
            sa.Computed(_NORM_TEXT[("categories", "name_norm")], persisted=True),
            nullable=True,
        ),
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_products_search_norm_ts ON products USING gin (search_norm_ts)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_product_variants_search_norm_ts ON product_variants USING gi"
        "n (search_norm_ts)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_products_title_norm_trgm ON products USING gin (title_norm g"
        "in_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_product_variants_title_norm_trgm ON product_variants USING g"
        "in (title_norm gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_product_variants_sku_norm_trgm ON product_variants USING gin"
        " (sku_norm gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_brands_name_norm_trgm ON brands USING gin (name_norm gin_trg"
        "m_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_categories_name_norm_trgm ON categories USING gin (name_norm"
        " gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_product_variants_sku_compact ON product_variants (tenant_id,"
        " (regexp_replace(lower(translate(regexp_replace(coalesce(sku, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789')), '[-/ ]', '', 'g')))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_product_identifiers_value_compact ON product_identifiers (te"
        "nant_id, (regexp_replace(lower(translate(regexp_replace(coalesce(value, ''), '[ًٌٍَُِّْٰـ]', '', 'g'), 'أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'ااااهييوج01234567890123456789')), '[-/ ]', '', 'g')))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_product_identifiers_value_compact")
    op.execute("DROP INDEX IF EXISTS ix_product_variants_sku_compact")
    op.execute("DROP INDEX IF EXISTS ix_categories_name_norm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_brands_name_norm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_product_variants_sku_norm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_product_variants_title_norm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_products_title_norm_trgm")
    op.execute("DROP INDEX IF EXISTS ix_product_variants_search_norm_ts")
    op.execute("DROP INDEX IF EXISTS ix_products_search_norm_ts")
    op.drop_column("categories", "name_norm")
    op.drop_column("brands", "name_norm")
    op.drop_column("product_variants", "sku_norm")
    op.drop_column("product_variants", "title_norm")
    op.drop_column("products", "title_norm")
    op.drop_column("product_variants", "search_norm_ts")
    op.drop_column("products", "search_norm_ts")
