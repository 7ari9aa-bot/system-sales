"""A shop's own code belongs to its workspace, not to the whole account.

The audit (§8) found seven keys — brand name, product slug, variant SKU, warehouse code, POS
profile code, register code, price-list code — scoped to ``tenant_id`` alone. A second branch of
the same shop therefore could not open a "Basics" brand or reuse a SKU, which is the whole point
of running branches. These tests hold the model and the migration to the same shape, and prove the
migration is reversible.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Index

from app.applications.apparel.modules.catalog import models as catalog_models
from app.applications.apparel.modules.inventory import models as inventory_models
from app.applications.apparel.modules.pos import models as pos_models
from app.applications.apparel.modules.pricing import models as pricing_models

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
MIGRATION_FILE = MIGRATIONS / "fe2026112902_workspace_scoped_uniques.py"
NIL_UUID = "00000000-0000-0000-0000-000000000000"

#: Every table the models define, so metadata lookups below find all of them.
MODEL_TABLES = [
    module.Base.metadata.tables
    for module in (catalog_models, inventory_models, pos_models, pricing_models)
]


def _load_migration() -> Any:
    spec = importlib.util.spec_from_file_location("fe2026112902", MIGRATION_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _table(name: str):
    for tables in MODEL_TABLES:
        if name in tables:
            return tables[name]
    raise AssertionError(f"{name} is not in the models' metadata")


def _index(table_name: str, index_name: str) -> Index:
    for index in _table(table_name).indexes:
        if index.name == index_name:
            return index
    raise AssertionError(f"{table_name} has no index named {index_name}")


def test_the_migration_names_the_seven_keys_it_scopes() -> None:
    migration = _load_migration()
    assert migration.revision == "fe2026112902"
    assert migration.down_revision == "fe2026112901"
    assert len(migration.KEYS) == 7
    assert {table for table, *_ in migration.KEYS} == {
        "brands",
        "products",
        "product_variants",
        "warehouses",
        "pos_profiles",
        "pos_registers",
        "price_lists",
    }


@pytest.mark.parametrize(
    ("table_name", "index_name", "column"),
    [
        ("brands", "uq_brands_tenant_workspace_name", "name"),
        ("products", "uq_products_tenant_workspace_slug", "slug"),
        ("product_variants", "uq_product_variants_tenant_workspace_sku", "sku"),
        ("warehouses", "uq_warehouses_tenant_workspace_code", "code"),
        ("pos_profiles", "uq_pos_profiles_tenant_workspace_code", "code"),
        ("pos_registers", "uq_pos_registers_tenant_workspace_code", "code"),
        ("price_lists", "uq_price_lists_tenant_workspace_code", "code"),
    ],
)
def test_the_model_key_carries_the_workspace(table_name: str, index_name: str, column: str) -> None:
    """Unique per (account, workspace, value) — with the NULL workspace coalesced, not ignored."""
    index = _index(table_name, index_name)
    assert index.unique is True
    rendered = [str(expression) for expression in index.expressions]
    assert len(rendered) == 3, rendered
    assert "tenant_id" in rendered[0]
    assert "COALESCE" in rendered[1].upper()
    assert "workspace_id" in rendered[1]
    assert NIL_UUID in rendered[1]
    assert column in rendered[2]


@pytest.mark.parametrize(
    ("table_name", "old_constraint"),
    [
        ("brands", "uq_brands_tenant_name"),
        ("products", "uq_products_tenant_slug"),
        ("product_variants", "uq_product_variants_tenant_sku"),
        ("warehouses", "uq_warehouses_tenant_code"),
        ("pos_profiles", "uq_pos_profiles_tenant_code"),
        ("pos_registers", "uq_pos_registers_tenant_code"),
        ("price_lists", "uq_price_lists_tenant_code"),
    ],
)
def test_the_account_wide_key_is_gone(table_name: str, old_constraint: str) -> None:
    """Two workspaces may hold the same value, so the tenant-only key cannot stay."""
    names = {constraint.name for constraint in _table(table_name).constraints}
    assert old_constraint not in names


def test_the_migration_and_the_models_name_the_same_keys() -> None:
    migration = _load_migration()
    declared = {(table, new, column) for table, _old, new, column in migration.KEYS}
    in_models = {
        (table.name, index.name, str(index.expressions[2]).strip().split(".")[-1])
        for table in (_table(name) for name in {t for t, *_ in migration.KEYS})
        for index in table.indexes
        if index.unique and "COALESCE" in str(index.expressions[1]).upper()
    }
    assert declared == in_models


def test_upgrade_replaces_each_constraint_with_a_scoped_index(monkeypatch) -> None:
    migration = _load_migration()
    sql: list[str] = []
    dropped: list[tuple[str, str]] = []

    monkeypatch.setattr("alembic.op.execute", lambda statement: sql.append(str(statement)))
    monkeypatch.setattr(
        "alembic.op.drop_constraint",
        lambda name, table, **kwargs: dropped.append((table, name)),
    )
    migration.upgrade()

    assert dropped == [(table, old) for table, old, _new, _column in migration.KEYS]
    assert len(sql) == 7
    for statement, (_table_name, _old, new, column) in zip(sql, migration.KEYS, strict=True):
        assert f"CREATE UNIQUE INDEX {new} ON" in statement
        assert "COALESCE(workspace_id" in statement
        assert statement.rstrip().endswith(f", {column})")


def test_downgrade_puts_the_account_wide_keys_back(monkeypatch) -> None:
    """Reversible: the old constraint returns and the scoped index goes away."""
    migration = _load_migration()
    sql: list[str] = []
    restored: list[tuple[str, str, list[str]]] = []

    monkeypatch.setattr("alembic.op.execute", lambda statement: sql.append(str(statement)))
    monkeypatch.setattr(
        "alembic.op.create_unique_constraint",
        lambda name, table, columns, **kwargs: restored.append((table, name, list(columns))),
    )
    migration.downgrade()

    assert [(table, old) for table, old, _columns in restored] == [
        (table, old) for table, old, _new, _column in reversed(migration.KEYS)
    ]
    assert all(
        columns == ["tenant_id", column]
        for columns, (*_, column) in zip(
            (columns for _table_name, _old, columns in restored),
            reversed(migration.KEYS),
            strict=True,
        )
    )
    assert len(sql) == 7
    assert all(statement.startswith("DROP INDEX IF EXISTS uq_") for statement in sql)


def test_purchase_order_and_expense_numbers_stay_account_wide_on_purpose() -> None:
    """The report lists them too, but their numbers come from one counter per account.

    Scoping the key alone would not let two workspaces hold the same number while
    ``document_counters`` keeps handing out one sequence, so they stay as they are until the
    counter itself is scoped. This test records that decision rather than leaving it implicit.
    """
    migration = _load_migration()
    tables = {table for table, *_ in migration.KEYS}
    assert "purchase_orders" not in tables
    assert "expenses" not in tables
