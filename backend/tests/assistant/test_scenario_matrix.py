"""The matrix is only worth having if it cannot rot.

These checks are cheap and they run on every push, so a row that loses its acceptance
criterion, a duplicated id, or a whole category that quietly disappears fails here
instead of being discovered when a production question goes wrong.
"""

from __future__ import annotations

from collections import Counter

import pytest

from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS
from tests.assistant.scenarios import (
    BOTH,
    CHAT,
    REQUIRED_CATEGORIES,
    SCENARIOS,
    VOICE,
)

# Every `covers` entry must name something that actually exists: a domain tool
# or the voice module. A row that claims to exercise a tool that is not there is
# a test that proves nothing.
KNOWN_COVERS = {*SI_TOOLS, "voice"}

PREFIX = {CHAT: "chat-", VOICE: "voice-", BOTH: "both-"}


def test_the_matrix_covers_every_family() -> None:
    families = Counter(scenario.family for scenario in SCENARIOS)
    assert set(families) == {CHAT, VOICE, BOTH}
    assert families[CHAT] >= 15
    assert families[VOICE] >= 12
    assert families[BOTH] >= 8


def test_the_matrix_holds_at_least_forty_situations() -> None:
    assert len(SCENARIOS) >= 40


def test_every_id_is_unique_and_names_its_family() -> None:
    ids = [scenario.id for scenario in SCENARIOS]
    duplicates = [key for key, count in Counter(ids).items() if count > 1]
    assert not duplicates, f"duplicated scenario ids: {duplicates}"
    for scenario in SCENARIOS:
        assert scenario.id.startswith(PREFIX[scenario.family]), scenario.id


def test_every_row_states_an_acceptance_criterion() -> None:
    for scenario in SCENARIOS:
        assert scenario.title.strip(), scenario.id
        assert len(scenario.steps.strip()) > 10, scenario.id
        assert len(scenario.data.strip()) > 5, scenario.id
        # An acceptance criterion has to be an observation, not a feeling.
        assert len(scenario.acceptance.strip()) > 20, scenario.id


def test_every_category_of_the_taxonomy_is_exercised() -> None:
    used = {scenario.category for scenario in SCENARIOS}
    unknown = used - set(REQUIRED_CATEGORIES)
    assert not unknown, f"categories outside the taxonomy: {sorted(unknown)}"
    missing = set(REQUIRED_CATEGORIES) - used
    assert not missing, f"categories with no scenario: {sorted(missing)}"


def test_every_claimed_coverage_names_something_that_exists() -> None:
    for scenario in SCENARIOS:
        unknown = set(scenario.covers) - KNOWN_COVERS
        assert not unknown, f"{scenario.id} claims coverage of {sorted(unknown)}"


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_the_row_reads_as_one_situation(scenario) -> None:
    """One row, one situation: the title is short and the acceptance is concrete."""
    assert len(scenario.title) <= 60, scenario.id
    assert scenario.category in REQUIRED_CATEGORIES


def test_a_deferred_row_states_its_reason_and_is_a_strict_xfail() -> None:  # noqa: D401
    """A row that is not green must say why, and its test must fail the day it is fixed.

    Without this, ``deferred`` is a place to park an unfinished row where nobody looks again.
    """
    from pathlib import Path

    tests_root = Path(__file__).resolve().parents[1]
    # The matrix has no deferred row today: both-06 was the last one and it closed when the
    # analytics reads were bound to the active workspace. The guard stays because ``deferred`` is
    # still a field a future row can use — it just no longer demands that something be parked in
    # it. Demanding one would push the next person to defer a row that is actually green.
    deferred = [row for row in SCENARIOS if row.deferred]

    for row in deferred:
        assert row.deferred.strip(), f"{row.id} is deferred with an empty reason"

        owning = [
            path
            for path in tests_root.rglob("test_*.py")
            if path.name != "test_scenario_coverage.py"
            and row.id in path.read_text(errors="ignore")
        ]
        assert owning, f"{row.id} is deferred and no test names it"
        text = "".join(path.read_text(errors="ignore") for path in owning)
        assert "xfail" in text and "strict=True" in text, (
            f"{row.id} is deferred, so its test must be xfail(strict=True) — otherwise nothing "
            "tells us when the defect is gone"
        )
