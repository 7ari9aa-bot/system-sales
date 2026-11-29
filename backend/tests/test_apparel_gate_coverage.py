"""No apparel router may reach the database without saying who licensed it.

The report's §9 finding was not one missing gate, it was eight routers whose licence and
permission checks were never attached — ai, analytics, conversations, customer_accounts,
einvoice, financial, marketing, taxation — while the six trading routers had them. A gate
that is attached by hand in one place is a gate the next router will miss, so this test
reads ``main`` the way the interpreter does and refuses to let an apparel router be
included while being in neither table: gated, or ungated with a written reason.

It is a static test on purpose: it needs no database, so it can fail in the same second
the mistake is made rather than in a shard twenty minutes later.
"""

from __future__ import annotations

import ast
from pathlib import Path

from app.applications.apparel.permissions import PERMISSIONS
from app.applications.apparel.route_gate import ROUTER_PERMISSIONS, UNGATED_BY_DESIGN

MAIN = Path(__file__).resolve().parents[1] / "app" / "main.py"
APPAREL_IMPORT_PREFIX = "app.applications.apparel"


def _main_tree() -> ast.Module:
    return ast.parse(MAIN.read_text(encoding="utf-8"))


def _apparel_routers() -> set[str]:
    """Every ``*_router`` name ``main`` imports from the apparel application."""
    names: set[str] = set()
    for node in ast.walk(_main_tree()):
        if not isinstance(node, ast.ImportFrom) or node.module is None:
            continue
        if not node.module.startswith(APPAREL_IMPORT_PREFIX):
            continue
        for alias in node.names:
            bound = alias.asname or alias.name
            if bound.endswith("router"):
                names.add(bound)
    return names


def _gated_in_main() -> set[str]:
    """The router names actually handed to ``gate_routers``."""
    gated: set[str] = set()
    for node in ast.walk(_main_tree()):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "gate_routers"):
            continue
        for arg in node.args:
            if not isinstance(arg, ast.Tuple) or len(arg.elts) != 2:
                continue
            router, key = arg.elts
            assert isinstance(router, ast.Name), "gate_routers takes router names, not expressions"
            gated.add(router.id)
            assert isinstance(key, ast.Constant) and key.value == router.id, (
                f"gate_routers({router.id}, {getattr(key, 'value', '?')!r}): the key must be "
                "the router's own name, or the permission lookup finds the wrong entry"
            )
    return gated


def test_every_apparel_router_is_accounted_for() -> None:
    unaccounted = sorted(_apparel_routers() - set(ROUTER_PERMISSIONS) - set(UNGATED_BY_DESIGN))
    assert not unaccounted, (
        "these apparel routers are included with no gate and no written reason: "
        f"{unaccounted} — add them to ROUTER_PERMISSIONS or to UNGATED_BY_DESIGN"
    )


def test_main_gates_exactly_what_the_table_declares() -> None:
    declared = set(ROUTER_PERMISSIONS)
    gated = _gated_in_main()
    assert gated == declared, (
        f"declared but not attached in main: {sorted(declared - gated)}; "
        f"attached but not declared: {sorted(gated - declared)}"
    )


def test_every_gate_names_a_permission_that_exists() -> None:
    known = {p.code for p in PERMISSIONS}
    unknown = sorted({code for code in ROUTER_PERMISSIONS.values() if code not in known})
    assert not unknown, f"gate names a permission the application never declared: {unknown}"


def test_an_ungated_router_says_why() -> None:
    silent = sorted(name for name, reason in UNGATED_BY_DESIGN.items() if not reason.strip())
    assert not silent, f"ungated with no reason: {silent}"


def test_a_router_is_not_both_gated_and_ungated() -> None:
    both = sorted(set(ROUTER_PERMISSIONS) & set(UNGATED_BY_DESIGN))
    assert not both, f"both gated and exempted: {both}"
