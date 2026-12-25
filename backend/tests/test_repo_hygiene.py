"""Keep the repository organised: a stale index or a personal path is a test failure.

Three things drifted before this existed: docs were added without being listed anywhere,
helper scripts sat in backend/ root with another developer's Windows paths hard-coded, and
two token guides held real credentials. These checks make the cheap ones permanent.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs"


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True)
    return [p for p in out.stdout.decode().split("\0") if p]


def test_every_top_level_doc_is_in_the_docs_index() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    missing = [
        p.name
        for p in sorted(DOCS.glob("*.md"))
        if p.name != "README.md" and f"({p.name})" not in index
    ]
    assert not missing, f"add these to docs/README.md: {missing}"


def test_docs_index_links_all_resolve() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    broken = [
        t
        for t in re.findall(r"\]\(([^)#]+)\)", index)
        if not t.startswith("http") and not (DOCS / t).exists()
    ]
    assert not broken, f"docs/README.md links to missing paths: {broken}"


def test_backend_root_holds_only_project_files() -> None:
    """Helper scripts belong in backend/scripts/, not next to pyproject.toml."""
    stray = [
        p
        for p in _tracked()
        if p.startswith("backend/")
        and p.count("/") == 1
        and p.endswith((".sh", ".bat", ".ps1", ".log", ".bak"))
    ]
    assert not stray, f"move these into backend/scripts/: {stray}"


def test_no_script_hardcodes_a_personal_machine_path() -> None:
    """A script that only runs from one developer's drive letter is broken for everyone else."""
    pattern = re.compile(r"""["']?[A-Za-z]:[/\\](?:Users|sales system)[/\\]""")
    offenders: list[str] = []
    for rel in _tracked():
        if not rel.endswith((".sh", ".py", ".ps1", ".yml", ".yaml")) or rel.startswith(
            "backend/tests/"
        ):
            continue
        text = (REPO / rel).read_text(encoding="utf-8", errors="ignore")
        offenders += [
            f"{rel}:{i + 1}" for i, ln in enumerate(text.splitlines()) if pattern.search(ln)
        ]
    assert not offenders, f"machine-specific paths: {offenders}"


def test_root_readme_links_resolve() -> None:
    """The first file anyone opens must not point at moved or deleted documents."""
    text = (REPO / "README.md").read_text(encoding="utf-8")
    broken = [
        t
        for t in re.findall(r"\]\(([^)#]+)\)", text)
        if not t.startswith("http") and not (REPO / t).exists()
    ]
    assert not broken, f"README.md links to missing paths: {broken}"


def test_root_readme_names_every_backend_module() -> None:
    """A module added without a line in the README is how the layout went stale before."""
    text = (REPO / "README.md").read_text(encoding="utf-8")
    modules = REPO / "backend" / "app" / "modules"
    missing = [
        p.name
        for p in sorted(modules.iterdir())
        if p.is_dir() and p.name != "__pycache__" and f"`{p.name}`" not in text
    ]
    assert not missing, f"name these modules in README.md: {missing}"


def _modules() -> list[Path]:
    root = REPO / "backend" / "app" / "modules"
    return [p for p in sorted(root.iterdir()) if p.is_dir() and p.name != "__pycache__"]


def test_every_backend_module_has_a_readme() -> None:
    """A module nobody can orient themselves in is how a 3,000-line file goes unnoticed."""
    missing = [p.name for p in _modules() if not (p / "README.md").exists()]
    assert not missing, f"add a README.md to: {missing}"


def test_module_readmes_only_list_tables_that_exist() -> None:
    """A README that names a table the code no longer has is worse than no README."""
    wrong: list[str] = []
    for mod in _modules():
        readme = mod / "README.md"
        if not readme.exists():
            continue
        code = "\n".join(f.read_text(encoding="utf-8", errors="ignore") for f in mod.rglob("*.py"))
        section = readme.read_text(encoding="utf-8").split("## Tables", 1)[-1].split("##", 1)[0]
        for line in section.splitlines():
            match = re.match(r"^- `([a-z_0-9]+)`", line)
            if not match:
                continue
            table = match.group(1)
            # A table kept in the database after its model was removed is
            # documented as dormant on the same line (operations.tasks);
            # that is the README telling the truth, not drift.
            if "dormant; no model" in line:
                continue
            if f'"{table}"' not in code and f"'{table}'" not in code:
                wrong.append(f"{mod.name}.{table}")
    assert not wrong, f"README lists tables missing from the code: {wrong}"


def test_the_backend_tree_is_ruff_formatted() -> None:
    """The format gate belongs in the suite, not only in CI shard 1.

    Three pushes in a row turned main red on `ruff format --check` — a missing blank line
    between two functions and a call the formatter would have joined onto one line — because
    that check ran only on the runner, after the commit was already on main. A developer who
    runs the suite now sees it before pushing.
    """
    ruff = shutil.which("ruff")
    if ruff is None:  # the base install without the dev extra should not fail the suite
        pytest.skip("ruff is not installed")
    result = subprocess.run(
        [ruff, "format", "--check", "app", "tests", "scripts"],
        cwd=REPO / "backend",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        "ruff format --check failed; run `ruff format app tests scripts`:\n"
        f"{result.stdout}{result.stderr}"
    )


def test_main_page_control_files_live_in_the_repo() -> None:
    """Homepage/customers/orders/inbox scope rules must travel with the repo.

    They lived only in a workspace folder outside git (maintainer review
    MNT-05), so a fresh clone carried no approved scope for the four main
    surfaces. Each file opens with one current-status line that wins over
    the accumulated history below it, and the docs index links all four.
    """
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    for name in ("dashboard-home", "customers", "orders", "inbox"):
        page = DOCS / "pages" / f"{name}.md"
        assert page.exists(), f"missing page control file: docs/pages/{name}.md"
        assert f"(pages/{name}.md)" in index, f"docs/README.md does not link pages/{name}.md"
        head = "\n".join(page.read_text(encoding="utf-8").splitlines()[:6])
        assert "الحالة الحالية" in head, f"docs/pages/{name}.md must open with its current status"
