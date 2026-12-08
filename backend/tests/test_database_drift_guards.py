"""Database-layer guards from the 2026-12-08 review (team 2).

Static checks, no database required — each pins a defect that was live or
one re-run away from live, and that no runtime test could see:

1. Migration chain integrity: one head, every down_revision resolves, no
   duplicate revisions. A second head makes `alembic upgrade head` refuse
   at deploy time; a dangling down_revision does the same on fresh builds.
2. provision.py must never reset sales_app to the pre-two-schema
   search_path (`"$user", public, extensions`): commerce tables live in
   `apparel` on production, so that value breaks every bare table name —
   and pgvector needs `extensions` in the path or the `vector` type and
   `<=>` operator do not resolve (Oct-19 telegram silence).
3. fe2026120801's repairs stay guarded (role/table/column existence) —
   it runs in the API start command, so an unguarded step is a crash loop.
4. The drift checker's comparison logic (scripts/check_schema_drift.py).
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
VERSIONS_DIR = BACKEND / "migrations" / "versions"


def _migration_graph() -> dict[str, object]:
    graph: dict[str, object] = {}
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        if path.name.startswith("__"):
            continue
        tree = ast.parse(path.read_text())
        revision = down = None
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and target.id in (
                        "revision",
                        "down_revision",
                    ):
                        value = ast.literal_eval(node.value)
                        if target.id == "revision":
                            revision = value
                        else:
                            down = value
        assert revision, f"{path.name}: no literal revision"
        assert revision not in graph, f"duplicate revision {revision} ({path.name})"
        graph[revision] = down
    return graph


def test_migration_chain_has_exactly_one_head() -> None:
    graph = _migration_graph()
    referenced: set[str] = set()
    for down in graph.values():
        if isinstance(down, (list, tuple)):
            referenced.update(down)
        elif down:
            referenced.add(down)
    heads = sorted(set(graph) - referenced)
    assert len(heads) == 1, f"expected one alembic head, found {heads}"


def test_every_down_revision_resolves() -> None:
    graph = _migration_graph()
    for revision, down in graph.items():
        downs = down if isinstance(down, (list, tuple)) else (down,)
        for target in downs:
            if target is not None:
                assert target in graph, f"{revision} revises missing {target}"


def test_provision_never_resets_the_two_schema_search_path() -> None:
    source = (BACKEND / "scripts" / "provision.py").read_text()
    assert '"$user", public, extensions' not in source
    assert "search_path = apparel, platform, public, extensions" in source


def test_migration_search_path_keeps_extensions_last() -> None:
    source = (BACKEND / "migrations" / "search_path.py").read_text()
    assert 'MIGRATION_SEARCH_PATH = "apparel, platform, public, extensions"' in source


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_drift_reconciliation_migration_is_guarded() -> None:
    captured: list[str] = []

    class _Op:
        def execute(self, sql, *args, **kwargs) -> None:
            if isinstance(sql, str):
                captured.append(sql)

        def __getattr__(self, name: str):
            return lambda *a, **k: None

    module = _load(VERSIONS_DIR / "fe2026120801_db_drift_reconciliation.py")
    module.op = _Op()
    module.upgrade()
    joined = "\n".join(captured)
    # Role, table and column guards: each step must skip, not crash-loop.
    assert "pg_roles WHERE rolname = 'sales_app'" in joined
    assert "to_regclass('public.notification_preferences')" in joined
    assert "information_schema.columns" in joined
    assert "DROP INDEX IF EXISTS" in joined
    assert "NOT convalidated" in joined
    # The search_path it sets is the application's, extensions last.
    assert "apparel, platform, public, extensions" in joined


def test_drift_diff_flags_missing_model_objects_as_errors() -> None:
    module = _load(BACKEND / "scripts" / "check_schema_drift.py")
    errors, warnings = module.diff_model_vs_catalog(
        {"orders": {"id", "tenant_id"}, "gone": {"id"}},
        {"orders": {"id", "tenant_id", "legacy_flag"}, "extra_table": {"id"}},
    )
    assert errors == ["model table missing from database: gone"]
    assert "database column no model maps: orders.legacy_flag" in warnings
    assert "database table no model knows: extra_table" in warnings

    errors, _warnings = module.diff_model_vs_catalog(
        {"orders": {"id", "tenant_id"}}, {"orders": {"id"}}
    )
    assert errors == ["model column missing from database: orders.tenant_id"]
