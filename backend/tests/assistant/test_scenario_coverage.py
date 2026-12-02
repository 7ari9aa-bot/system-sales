"""Every chat row of the matrix has a test that names it.

The matrix is the promise and the tests are the evidence; without this guard a row can be added to
``scenarios.py`` and quietly never implemented. The check is deliberately by name, anywhere under
``tests/``: a row's promise is often kept by a test in another package (the scope boundary lives
with the prompt, the budget with the AI module), and what matters is that some test claims the id.
"""

from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
SCENARIOS = Path(__file__).resolve().parent / "scenarios.py"
ROW_ID = re.compile(r"(?<![a-z])(chat|voice|both)[-_](\d+)(?![0-9])")


def _matrix_ids(prefix: str) -> list[str]:
    return sorted(set(re.findall(rf'id="({prefix}-\d+)"', SCENARIOS.read_text())))


def _claimed_ids() -> set[str]:
    claimed: set[str] = set()
    for path in TESTS.rglob("test_*.py"):
        if path.name == "test_scenario_coverage.py":
            continue
        for family, number in ROW_ID.findall(path.read_text(errors="ignore")):
            claimed.add(f"{family}-{number}")
    return claimed


def test_every_chat_row_has_a_test_that_names_it() -> None:
    ids = _matrix_ids("chat")
    assert ids, "the matrix has no chat rows"
    claimed = _claimed_ids()
    missing = [row for row in ids if row not in claimed]
    assert not missing, f"chat rows without a test: {', '.join(missing)}"
