"""Arabic-folded FTS + pg_trgm product candidates (fe2026121208).

Three layers, honestly labelled:

- Unit: the fold, the tsquery builder, compact codes — no database.
- Static: the migration literals stay equal to the SQL builders, the
  migration is additive with a real downgrade, and no price/stock ever
  enters a search expression.
- DB (``tenant_ctx``): the candidate arms against real rows — spelling
  variants, synonyms, a one-letter typo, exact SKU/barcode identity,
  brand recall, product+variant word split, and tenant isolation.
  Without a database these skip with conftest's message; under
  REQUIRE_DB=1 that skip is a failure, as it should be.
"""

from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.product_search_candidates import (
    build_tsquery,
    fetch_product_candidates,
    query_tokens,
)
from app.core.sql import (
    arabic_norm_sql,
    compact_code_text,
    normalize_search_text,
    weighted_norm_ts_sql,
)

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "migrations" / "versions" / "fe2026121208_product_search_norm_fts_trgm.py"
MODELS = BACKEND / "app" / "modules" / "catalog" / "models.py"


# --- unit -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "folded"),
    [
        ("فستان أحمر إيطالي", "فستان احمر ايطالي"),  # hamza forms
        ("حقيبة شتوى بيچ", "حقيبه شتوي بيج"),  # taa marbuta, maqsura, cheh
        ("مِعطف فُستان", "معطف فستان"),  # tashkeel
        ("R-٠٠٢٩٩٩ Premium", "r-002999 premium"),  # Arabic-Indic digits, case
        ("۱۲۳٤٥٦", "123456"),  # Persian + Arabic-Indic digits
    ],
)
def test_normalize_search_text_folds_what_shops_type(typed, folded):
    assert normalize_search_text(typed) == folded


def test_query_tokens_drop_tsquery_syntax():
    # Search-box text is data, never tsquery syntax.
    assert query_tokens("قميص & (أحمر) | !x:*") == ["قميص", "احمر", "x"]
    assert query_tokens("   ") == []
    assert build_tsquery("&|!():*") is None


def test_build_tsquery_ands_words_ors_synonyms_prefixes_long_words():
    tsq = build_tsquery("قميص beige M")
    assert tsq is not None
    clauses = tsq.split(" & ")
    assert clauses[0] == "قميص:*"
    # beige recalls the folded Arabic forms too, as one OR clause.
    assert clauses[1].startswith("(") and "beige:*" in clauses[1] and "بيج:*" in clauses[1]
    # A size letter means itself — no prefix widening.
    assert clauses[2] == "m"


def test_compact_code_ignores_separators_and_digit_script():
    assert compact_code_text("R ٠٠٢-999") == compact_code_text("r-002999") == "r002999"
    assert compact_code_text("6221 0012") == "62210012"


def test_flag_defaults_off():
    # Flag off = today's search behaviour; wiring is a later, deliberate act.
    assert Settings.model_fields["product_search_fts_trgm_enabled"].default is False


# --- static -----------------------------------------------------------------


def _migration_module():
    spec = importlib.util.spec_from_file_location("fe2026121208", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_and_model_expressions_match_the_sql_builder():
    module = _migration_module()
    assert module.revision == "fe2026121208"
    assert module.down_revision == "fe2026121207"
    assert module._SEARCH_NORM_TS["products"] == weighted_norm_ts_sql(
        [("title", "A"), ("slug", "A"), ("material", "B"), ("season", "B"), ("description", "C")]
    )
    assert module._SEARCH_NORM_TS["product_variants"] == weighted_norm_ts_sql(
        [
            ("title", "A"),
            ("sku", "A"),
            ("jsonb_path_query_array(coalesce(option_values, '{}'::jsonb), '$.*')::text", "B"),
        ]
    )
    # Folded-text columns carry the same fold, pinned the same way.
    for (table, column), expr in module._NORM_TEXT.items():
        source_column = {"title_norm": "title", "sku_norm": "sku", "name_norm": "name"}[column]
        assert expr == arabic_norm_sql(source_column), (table, column)
    # The ORM builds both vectors through the same builder — no third copy.
    models = MODELS.read_text(encoding="utf-8")
    assert models.count("weighted_norm_ts_sql(") == 2
    assert models.count("arabic_norm_sql(") == 5
    assert "search_norm_ts" in models


def test_search_text_never_carries_price_or_stock():
    module = _migration_module()
    source = MIGRATION.read_text(encoding="utf-8")
    for expr in module._SEARCH_NORM_TS.values():
        for forbidden in ("price", "stock", "quantity", "cost"):
            assert forbidden not in expr
    for forbidden in ("price", "stock_quantity"):
        assert forbidden not in source.split('"""', 2)[-1]


def test_migration_is_additive_with_a_real_downgrade():
    source = MIGRATION.read_text(encoding="utf-8")
    upgrade, downgrade = source.split("def downgrade", 1)
    assert "DROP" not in upgrade.replace("IF NOT EXISTS", "")
    assert "search_norm_ts" in downgrade
    assert downgrade.count("DROP INDEX IF EXISTS") >= 9
    assert "drop_column" in downgrade
    # No new table: no new RLS/offboarding surface to register.
    assert "create_table" not in source


# --- DB ---------------------------------------------------------------------


async def _seed(db, tenant_id):
    from app.modules.catalog.models import Brand, Product, ProductIdentifier, ProductVariant

    brand = Brand(tenant_id=tenant_id, name="أديداس")
    db.add(brand)
    await db.flush()
    shirt = Product(
        tenant_id=tenant_id,
        title="قميص كتان أحمر",
        slug=f"shirt-{uuid.uuid4().hex[:8]}",
        material="كتان",
        status="active",
        brand_id=brand.id,
    )
    blouse = Product(
        tenant_id=tenant_id,
        title="بلوزة بيج",
        slug=f"blouse-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add_all([shirt, blouse])
    await db.flush()
    variant = ProductVariant(
        tenant_id=tenant_id,
        product_id=shirt.id,
        sku="R-002999",
        title="قميص كتان أحمر",
        option_values={"color": "أحمر", "size": "M"},
        price=Decimal("150.00"),
    )
    db.add(variant)
    await db.flush()
    db.add(
        ProductIdentifier(
            tenant_id=tenant_id, variant_id=variant.id, type="barcode", value="6221001234567"
        )
    )
    await db.flush()
    return shirt, blouse


async def test_candidates_recall_spelling_synonym_typo_and_brand(db, tenant_ctx):
    shirt, blouse = await _seed(db, tenant_ctx.tenant_id)

    async def ids(query):
        hits = await fetch_product_candidates(db, tenant_ctx.tenant_id, query)
        return [h.product_id for h in hits]

    assert shirt.id in await ids("قميص احمر")  # hamza-less spelling, FTS arm
    assert blouse.id in await ids("beige")  # English colour, synonym arm
    assert shirt.id in await ids("قميس")  # one-letter typo, trigram arm
    assert shirt.id in await ids("اديداس")  # brand name, folded
    assert shirt.id in await ids("قميص M")  # word split product/variant


async def test_candidates_exact_code_identity(db, tenant_ctx):
    shirt, _ = await _seed(db, tenant_ctx.tenant_id)
    for query in ("R 002999", "r-٠٠٢٩٩٩", "6221001234567"):
        hits = await fetch_product_candidates(db, tenant_ctx.tenant_id, query)
        assert hits and hits[0].product_id == shirt.id, query
        assert hits[0].exact_code is True, query


async def test_candidates_are_tenant_isolated(db, tenant_ctx):
    shirt, _ = await _seed(db, tenant_ctx.tenant_id)
    hits = await fetch_product_candidates(db, uuid.uuid4(), "قميص احمر")
    assert shirt.id not in [h.product_id for h in hits]
    assert hits == []
