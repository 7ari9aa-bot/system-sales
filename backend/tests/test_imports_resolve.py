"""Every `from app.… import name` names something that actually exists.

`install.py` imported `Tenant` from `app.platform.billing.models`, where it has never lived.
Python only notices at call time, so the tree stayed green while every signup raised
ImportError inside the licence hook and rolled back: no subscription, no inclusions, no
store. A name that exists is cheap to prove and expensive to discover in production, so this
test imports each module once and checks the names it is asked for.

It also keeps the layering honest in passing: importing a module to read its attributes does
not create a runtime dependency, but a name that only exists in the WRONG module fails here
just as loudly as one that does not exist at all.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parent.parent / "app"


def _module_paths():
    return sorted(path for path in APP_ROOT.rglob("*.py") if "__pycache__" not in path.parts)


def _imports(path: Path):
    """(module, [names]) for every `from app.x import a, b` in the file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
            names = [alias.name for alias in node.names if alias.name != "*"]
            if names:
                found.append((node.module, names, node.lineno))
    return found


CASES = [
    (str(path.relative_to(APP_ROOT.parent)), module, name, line)
    for path in _module_paths()
    for module, names, line in _imports(path)
    for name in names
]


def test_the_scan_found_the_tree():
    # A rename or a move that empties the scan would make this file pass for the wrong reason.
    assert len(CASES) > 500


@pytest.mark.parametrize(("source", "module", "name", "line"), CASES)
def test_imported_name_exists(source, module, name, line):
    try:
        imported = importlib.import_module(module)
    except ImportError as failure:  # the module itself is gone
        pytest.fail(f"{source}:{line} imports from {module}, which does not import: {failure}")
    if hasattr(imported, name):
        return
    # `from app.x import y` is also how a SUBMODULE is imported; the attribute only appears
    # once something imports it, so a package that does not re-export it is not a bug.
    try:
        importlib.import_module(f"{module}.{name}")
    except ImportError:
        pass
    else:
        return
    raise AssertionError(
        f"{source}:{line} does `from {module} import {name}`, but {module} has no {name} "
        "and no submodule by that name. This fails only when the line runs, which is how a "
        "signup broke in production."
    )
