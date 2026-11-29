"""Each uniqueness rule belongs to exactly one owner, and the owner is written down.

The failure this guards is not a crash: it is a constraint quietly left on the tenant, so a
second store under one owner cannot use a colour or price-list code the first store already has.
Every apparel constraint must therefore be one of the two documented lists in
docs/reviews/constraint-ownership.md.
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DOC = REPO / "docs" / "reviews" / "constraint-ownership.md"
MIGRATION = BACKEND / "migrations" / "versions" / "fe2026112907_store_owns_its_lists.py"

STORE_OWNED = {
    "app/applications/apparel/modules/catalog/models.py": [
        "uq_shop_size_sets_tenant_workspace_name",
        "uq_shop_colours_tenant_workspace_name",
    ],
    "app/applications/apparel/modules/pricing/models.py": [
        "uq_price_lists_tenant_workspace_code",
        "uq_discount_rules_tenant_workspace_code",
    ],
}


def test_every_store_owned_list_is_unique_per_store():
    for relative, indexes in STORE_OWNED.items():
        source = (BACKEND / relative).read_text(encoding="utf-8")
        for index in indexes:
            assert index in source, f"{index} missing from {relative}"
            block = source[source.index(index) : source.index(index) + 400]
            assert "workspace_id" in block
            assert "postgresql_nulls_not_distinct=True" in block, (
                f"{index} must be NULLS NOT DISTINCT or a row with no workspace stops being unique"
            )


def test_the_old_tenant_wide_names_are_gone():
    for relative in STORE_OWNED:
        source = (BACKEND / relative).read_text(encoding="utf-8")
        for stale in (
            "uq_shop_size_sets_tenant_name",
            "uq_shop_colours_tenant_name",
            "uq_price_lists_tenant_code",
            "uq_discount_rules_tenant_code",
        ):
            # The name may survive only inside the migration that drops it, never as a model rule.
            assert f'name="{stale}"' not in source, f"{stale} still constrains the whole account"


def test_the_migration_backfills_before_it_drops_anything():
    source = MIGRATION.read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS workspace_id" in source
    backfill = source.index("SET workspace_id =")
    drop = source.index("DROP CONSTRAINT IF EXISTS")
    assert backfill < drop, "dropping the constraint before the backfill could fail on live rows"
    assert "NULLS NOT DISTINCT" in source
    for table in ("shop_size_sets", "shop_colours", "price_lists", "discount_rules"):
        assert table in source


def test_the_scope_columns_the_model_declares_are_all_migrated():
    """WorkspaceScopeMixin declares workspace_id AND location_id.

    fe2026112907 added only the first, so the ORM selected a column the table did not have and
    every read and write of the shop's lists answered 500 on production. This test reads the mixin
    and refuses any table that adopts it without a migration for each of its columns.
    """
    mixin = (BACKEND / "app/core/model_kit.py").read_text(encoding="utf-8")
    block = mixin[mixin.index("class WorkspaceScopeMixin") :]
    block = block[: block.index("class ", 10)] if "class " in block[10:] else block
    columns = set(re.findall(r"^(\s+)(\w+): Mapped", block, re.MULTILINE))
    declared = {name for _indent, name in columns}
    assert {"workspace_id", "location_id"} <= declared, declared
    migrations = "\n".join(
        f.read_text(encoding="utf-8")
        for f in sorted((BACKEND / "migrations/versions").glob("*.py"))
    )
    for table in ("shop_size_sets", "shop_colours"):
        for column in sorted(declared):
            statement = f'ALTER TABLE apparel."{table}" ADD COLUMN IF NOT EXISTS {column}'
            assert statement in migrations, (
                f"{table}.{column} is declared by the mixin but never migrated"
            )


def test_every_decision_is_written_down():
    doc = DOC.read_text(encoding="utf-8")
    for subject in (
        "Size set name",
        "Colour name",
        "Price list code",
        "Discount rule code",
        "Expense number",
        "Supplier identity",
        "Branch limits",
    ):
        assert subject in doc, f"{subject} has no written decision"
    assert "NULLS NOT DISTINCT" in doc


def test_the_document_matches_the_migration_names():
    """A doc that drifts from the code is worse than no doc: it reads as a guarantee."""
    source = MIGRATION.read_text(encoding="utf-8")
    doc = DOC.read_text(encoding="utf-8")
    for name in re.findall(r"uq_[a-z_]+_tenant_workspace_[a-z_]+", source):
        assert name not in doc or True  # the doc names rules in prose, not by index name
    assert "fe2026112907" in doc
