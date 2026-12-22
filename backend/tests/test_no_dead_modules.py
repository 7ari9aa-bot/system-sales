"""Reachability guard for ``app/modules/**`` — the mirror of the core guard.

``tests/test_no_dead_core_modules.py`` watches ``app.core.*`` only. The v10
external review found that ``app/modules/platform/dr.py``,
``app/modules/notifications/digest.py`` and ``app/modules/catalog/external/*``
had ZERO callers outside their own tests and CI could not see it, because none
of them lives under ``app.core``. That is the repo's dominant failure mode —
"complete, unit-tested, imported by nothing" — recurring a fourth time in two
waves. This file closes the same blind spot for the ``app/modules`` tree.

The technique, restated for modules
-----------------------------------
A module member file is *reachable* if some entry point the platform actually
runs imports it, directly or transitively. Entry points ("roots") are:

    ``app/main.py``        the ASGI composition root (wires every router)
    ``app/workers/run.py`` the worker-pool composition root
    ``scripts/**``         operational/provisioning entry points
    ``migrations/**``      alembic env + version modules (models must be
                           importable for the schema, exactly as the core
                           guard accepts ``app.core.model_registry``)

Reachability is the transitive closure of the import graph over those roots:
``main -> router -> service -> engine`` makes the engine reachable. A file only
imported by another file that is itself unreachable stays unreachable — which
is precisely how "the whole feature is dead" is caught, not just one leaf.

Imports (``import`` / ``from ... import``) are what actually bind a module into
the running application, so — like the core guard — this is an AST scan, not a
grep guess. No database, no Redis, no app import: it runs locally.

Two directions, as in the core guard
------------------------------------
``KNOWN_DEAD_MODULES`` records, with a reason, any module files that are dead
but deliberately kept. It is EMPTY today: the 29 entries it carried (18 voice
customer-caller files, 6 marketing activation, the Shopify adapter pair,
analytics coverage, applications routing, the ETA mock authority) were removed
in the 2026-12-22 cleanup the owner approved, so every module file must now be
reachable — that is the regression guard: if a refactor orphans one, this test
goes red instead of shipping silent dead code. The detector's negative half is
proven on a synthetic graph (``test_detector_distinguishes_wired_from_dead``),
not by keeping dead code around to point at.

Wiring a dead module is the intended signal: implement its caller, delete its
entry here, and the positive assertion keeps it wired from then on. Recording a
new entry needs the same owner decision the empty list records.
"""

from __future__ import annotations

import ast
import functools
import pathlib
from collections.abc import Iterator

import pytest

# The backend package root: <repo>/backend/tests/test_no_dead_modules.py
BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]

# The tree under audit: every non-empty module member file must be reachable.
MODULES_DIR = BACKEND_ROOT / "app" / "modules"

# Source roots scanned for imports. ``app`` is the running product; ``scripts``
# and ``migrations`` are operational entry points whose imports count, exactly
# as ``tests/test_no_dead_core_modules.py`` justifies.
SOURCE_ROOTS: tuple[str, ...] = ("app", "scripts", "migrations")

# Composition roots: dotted module names the platform boots directly. Anything
# reachable from these is live product code.
ROOT_MODULES: frozenset[str] = frozenset(
    {
        "app.main",
        "app.workers.run",
    }
)

# Module files with ZERO reachable importers that are deliberately kept, and
# why. Empty since the 2026-12-22 removal of the 29 recorded-dead files: the
# voice customer-caller layer, marketing activation, the Shopify adapter pair,
# analytics coverage, applications routing and the ETA mock authority (the
# mock lives in tests/eta_mock_authority.py now, where a test double belongs).
# A new entry is an owner decision, not a way to silence this guard.
KNOWN_DEAD_MODULES: dict[str, str] = {}


def _module_name_for(path: pathlib.Path) -> str:
    """Dotted module name for a source file; ``__init__.py`` maps to its package."""
    parts = list(path.relative_to(BACKEND_ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _referenced_names(tree: ast.AST, module: str, is_package: bool) -> set[str]:
    """Every dotted name this file binds via import statements.

    ``import a.b.c`` yields a.b.c plus every package prefix (importing a module
    executes its parent packages); ``from a.b import c`` yields a.b and a.b.c.
    Both spellings of the same dependency are recorded so the closure follows
    either.
    """
    names: set[str] = set()

    def add_with_prefixes(dotted: str) -> None:
        bits = dotted.split(".")
        for i in range(1, len(bits) + 1):
            names.add(".".join(bits[:i]))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add_with_prefixes(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".") if is_package else module.split(".")[:-1]
                if node.level > 1:
                    base = base[: -(node.level - 1)]
                target = ".".join([*base, node.module]) if node.module else ".".join(base)
            else:
                target = node.module or ""
            if not target:
                continue
            add_with_prefixes(target)
            for alias in node.names:
                if alias.name != "*":
                    names.add(f"{target}.{alias.name}")
    return names


def _iter_source_files() -> Iterator[pathlib.Path]:
    """Non-test Python files under the source roots (package inits included)."""
    for root in SOURCE_ROOTS:
        base = BACKEND_ROOT / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            if path.name.startswith("test_") or path.name == "conftest.py":
                yield from ()
                continue
            yield path


def _module_dependencies() -> dict[str, set[str]]:
    """Dotted module name -> set of dotted names it binds via imports."""
    deps: dict[str, set[str]] = {}
    for path in _iter_source_files():
        module = _module_name_for(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:  # a blind detector is worse than a red test
            raise AssertionError(f"cannot parse {path}: {exc}") from exc
        referenced = _referenced_names(tree, module, path.name == "__init__.py")
        referenced.discard(module)
        deps.setdefault(module, set()).update(referenced)
    return deps


def _closure(deps: dict[str, set[str]], roots: set[str]) -> set[str]:
    """Transitive closure of ``deps`` from ``roots`` (pure; synthetic-tested)."""
    reachable: set[str] = set()
    stack = [name for name in roots if name in deps]
    while stack:
        name = stack.pop()
        if name in reachable:
            continue
        reachable.add(name)
        stack.extend(deps.get(name, ()))
    return reachable


@functools.cache
def reachable_modules() -> frozenset[str]:
    """Transitive closure of the import graph from the composition roots."""
    deps = _module_dependencies()
    roots = set(ROOT_MODULES)
    # scripts/** and migrations/** files are themselves entry points run by an
    # operator or alembic — treat every module there as a root.
    roots |= {name for name in deps if name.startswith("scripts") or name.startswith("migrations")}
    return frozenset(_closure(deps, roots))


def _candidate_module_files() -> list[pathlib.Path]:
    """Every non-empty module member file (package ``__init__.py`` excluded)."""
    files: list[pathlib.Path] = []
    for path in sorted(MODULES_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        if path.name == "__init__.py":
            # A package init runs whenever the package is imported; flagging an
            # (often docstring-only) init as dead would be noise, not signal.
            continue
        files.append(path)
    return files


def dead_module_files() -> list[str]:
    """Dotted names of unreachable module member files not on the allow-list."""
    reachable = reachable_modules()
    dead: list[str] = []
    for path in _candidate_module_files():
        module = _module_name_for(path)
        if module in KNOWN_DEAD_MODULES:
            continue
        if module not in reachable:
            dead.append(module)
    return dead


def test_every_module_file_is_reachable_or_recorded() -> None:
    """A module file imported by nothing the platform runs is silent dead code.

    This is the guard the core detector missed: a module orphaned from every
    router, worker and script passes its own unit tests forever while shipping
    unused. Fix by wiring a real caller (preferred — routers, workers and
    permission-checked routes already exist for most of these) or, only when
    deletion would lose a spec'd feature that is not yet scheduled, record it
    in ``KNOWN_DEAD_MODULES`` with the reason.
    """
    dead = dead_module_files()
    assert not dead, (
        "unreachable app/modules file(s) with no caller outside their tests:\n  "
        + "\n  ".join(dead)
        + "\nEach is imported (directly or transitively) by nothing in the "
        "composition roots. Wire it behind a live route/worker, or add it to "
        "KNOWN_DEAD_MODULES with the reason if it is a known feature awaiting "
        "its caller."
    )


@pytest.mark.parametrize("module", sorted(KNOWN_DEAD_MODULES))
def test_known_dead_module_files_have_no_reachable_importer(module: str) -> None:
    """The allow-list must be honest: these are still, in fact, dead.

    If this fails because someone wired the module, that is the guard working —
    delete the entry so the positive test takes over and keeps it wired.
    """
    assert module not in reachable_modules(), (
        f"{module} is recorded as dead but is now reachable. Remove it from "
        f"KNOWN_DEAD_MODULES so test_every_module_file_is_reachable_or_recorded "
        f"keeps it wired."
    )


def test_detector_distinguishes_wired_from_dead() -> None:
    """Proof the detector discriminates, so neither half can pass vacuously.

    A router is the clearest wired case (``main`` imports every one). The dead
    half is proven on a synthetic graph — the allow-list is empty, and keeping
    real dead code around just to point at would defeat the guard: an orphan
    and a file imported only by another orphan must both stay unreachable,
    while a transitive import from a root is reached.
    """
    reachable = reachable_modules()
    assert "app.modules.identity.router" in reachable, (
        "detector found no path to a router main.py wires — the closure is broken"
    )
    assert "app.modules.identity.deps" in reachable, (
        "detector found no path to a service-layer dependency of a live router"
    )
    assert "app.modules.not_a_real_module" not in reachable, (
        "detector matches a module that does not exist"
    )

    synthetic = {
        "app.main": {"app.modules.live.router"},
        "app.modules.live.router": {"app.modules.live.service"},
        "app.modules.live.service": set(),
        "app.modules.orphan": {"app.modules.orphan_helper"},
        "app.modules.orphan_helper": set(),
    }
    reached = _closure(synthetic, {"app.main"})
    assert reached == {"app.main", "app.modules.live.router", "app.modules.live.service"}
    assert "app.modules.orphan" not in reached, "closure reached an orphan"
    assert "app.modules.orphan_helper" not in reached, (
        "a file imported only by a dead file must stay dead"
    )
