"""A branch is an outlet, and the branch limit belongs to outlets.

The plan's branch limit was enforced on WORKSPACES — the businesses inside an account — so a
one-branch plan refused a second business while the real outlets were unlimited, and the shop's
own answer ("I run 3 branches") was stored as a setting that described nothing: no location row
was ever written, so every branch screen read an empty table.

These read the code because the mistake is which table is counted, and the signup path needs a
database to exercise end to end (covered by the production check recorded with the change).
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
HIERARCHY = BACKEND / "app" / "platform" / "identity" / "services" / "hierarchy.py"
AUTH = BACKEND / "app" / "platform" / "identity" / "services" / "auth.py"
MIGRATIONS = BACKEND / "migrations" / "versions"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    """The source of one function, found by AST so indentation and decorators do not matter."""
    source = _source(path)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"{name} not found in {path}")


def test_creating_a_workspace_is_not_gated_on_branch_count():
    body = _function_source(HIERARCHY, "create_workspace")
    assert "organization.max_branches" not in body, (
        "creating a workspace is creating a BUSINESS; the branch limit counts outlets"
    )
    assert "multi_branch" not in body


def test_creating_a_location_checks_the_branch_limit():
    body = _function_source(HIERARCHY, "create_location")
    assert "_assert_branch_allowed" in body


def test_the_limit_counts_locations_of_the_tenant():
    body = _function_source(HIERARCHY, "_assert_branch_allowed")
    assert "select_from(Location)" in body
    assert "Location.tenant_id == tenant_id" in body
    assert "max_branches" in body and "multi_branch" in body


def test_signup_writes_the_branches_it_was_told_about():
    assert "_function_source"  # keeps the helper referenced for readers
    hierarchy = _source(HIERARCHY)
    assert "async def ensure_signup_locations" in hierarchy
    # Idempotent by construction: it tops up to the count instead of inserting blindly.
    body = _function_source(HIERARCHY, "ensure_signup_locations")
    assert "for index in range(int(existing), wanted)" in body

    auth = _source(AUTH)
    assert "ensure_signup_locations" in auth, "the signup answer must reach the outlets"
    assert "count=branches_count" in auth


def test_a_migration_gives_every_existing_workspace_its_branch():
    file = MIGRATIONS / "fe2026112906_branches_are_locations.py"
    assert file.exists(), "existing workspaces still have no branch to show"
    source = file.read_text(encoding="utf-8")
    assert "INSERT INTO locations" in source
    assert "WHERE NOT EXISTS" in source, "a workspace that already named its outlets is untouched"
