"""Each voice row of the matrix, pinned to the test that actually proves it.

The voice package already holds 300+ DB-backed tests, so the honest move is not to rewrite them as
scenario tests but to say, row by row, which existing test keeps that row's promise, and to make
that statement checkable. A mapping that rots is worse than none: a row would look covered while
the test it names was renamed, deleted or skipped. So every pointer is verified here by parsing the
file it names, and a voice row with no pointer fails outright.

Two rows are proven in the frontend (the microphone prompt never opens a paid call), so their
pointers cross into `frontend/` and are checked as text rather than as Python nodes.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
SCENARIOS = Path(__file__).resolve().parent / "scenarios.py"

#: row id -> (path relative to the repo root, python test node or frontend test title)
#: A node of None means the module's own docstring carries the decision and the module is the proof.
PROMISES: dict[str, tuple[str, str | None]] = {
    "voice-01": (
        "backend/tests/voice/test_voice_turn_row.py",
        "test_a_spoken_turn_leaves_one_row",
    ),
    "voice-02": (
        "backend/tests/voice/test_voice_bargein_provider.py",
        "test_the_caller_audio_keeps_flowing_so_the_provider_hears_the_barge_in",
    ),
    "voice-03": (
        "backend/tests/voice/test_voice_media_lost_event.py",
        "test_a_drop_is_announced_as_its_own_moment_not_as_an_ending",
    ),
    "voice-04": (
        "backend/tests/voice/test_voice_provider_protocol_error.py",
        "test_a_protocol_error_closes_the_call_with_its_own_reason",
    ),
    "voice-05": (
        "backend/tests/assistant/test_both_scenarios.py",
        "test_both_07_the_call_stops_at_what_the_typed_turns_left",
    ),
    "voice-06": (
        "backend/tests/voice/test_voice_reconnect_db.py",
        "test_a_redial_with_the_same_key_continues_the_open_call",
    ),
    "voice-07": (
        "backend/tests/voice/test_voice_single_call_per_session.py",
        "test_a_second_socket_ends_the_first_call_and_owns_the_session",
    ),
    "voice-08": (
        "backend/tests/voice/test_voice_call_duration_cap.py",
        "test_the_lease_never_outlives_the_cap",
    ),
    "voice-09": (
        "backend/tests/voice/test_voice_route_contract_matrix.py",
        "test_every_http_route_asks_the_plan_and_the_permission",
    ),
    "voice-10": (
        "backend/tests/voice/test_voice_route_contract_matrix.py",
        "test_every_http_route_asks_the_plan_and_the_permission",
    ),
    "voice-11": (
        "frontend/src/voice/browserCall.test.js",
        "never opens the voice socket when the mic is refused",
    ),
    "voice-12": (
        "backend/tests/voice/test_voice_transcript_frames.py",
        "test_a_silent_turn_sends_nothing",
    ),
    "voice-13": (
        "backend/tests/voice/test_conversation_link.py",
        "test_a_card_is_never_spoken_to_a_provider",
    ),
    "voice-14": (
        "backend/tests/voice/test_voice_close_is_compare_and_set.py",
        "test_two_closes_at_once_end_the_call_once",
    ),
    "voice-15": (
        "backend/tests/voice/test_voice_foundation.py",
        "test_expired_session_is_refused",
    ),
}


def _matrix_voice_rows() -> list[str]:
    return sorted(set(re.findall(r'id="(voice-\d+)"', SCENARIOS.read_text())))


def _python_nodes(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _js_titles(path: Path) -> set[str]:
    return set(re.findall(r"""(?:it|test)\(\s*["'`](.+?)["'`]""", path.read_text()))


def test_every_voice_row_names_the_test_that_proves_it() -> None:
    rows = _matrix_voice_rows()
    assert rows, "the matrix has no voice rows"
    unproven = [row for row in rows if row not in PROMISES]
    assert not unproven, f"voice rows with no proof pointer: {', '.join(unproven)}"


def test_no_pointer_names_a_row_that_left_the_matrix() -> None:
    stale = sorted(set(PROMISES) - set(_matrix_voice_rows()))
    assert not stale, f"pointers to rows that no longer exist: {', '.join(stale)}"


@pytest.mark.parametrize("row", sorted(PROMISES))
def test_the_named_test_still_exists_and_still_carries_the_row(row: str) -> None:
    relative, node = PROMISES[row]
    path = REPO / relative
    assert path.is_file(), f"{row} points at a file that is gone: {relative}"

    if node is None:
        return

    titles = _js_titles(path) if path.suffix == ".js" else _python_nodes(path)
    assert node in titles, f"{row} points at {node}, which is not in {relative}"

    # A skipped test proves nothing, and the row would still read as covered.
    body = path.read_text()
    marker = re.compile(
        rf"(skip|skipif|xfail)[^\n]*\n(?:[^\n]*\n){{0,3}}[^\n]*{re.escape(node)}",
    )
    assert not marker.search(body), f"{row}'s proof {node} is skipped in {relative}"
