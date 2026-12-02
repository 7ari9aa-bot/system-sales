"""F-08 — the empty-window note, checked without a database.

The database scenarios live in ``test_empty_window_reports_the_record.py`` (they run in CI and
skip where no app database URL is configured). This file pins the part that decides what the
model is told, so it can be proven here and mutated: which windows get a note, what the note
says, and that the note is wired into both number paths.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime

import pytest

from app.modules.ai.agents.sales_intelligence import tools as si_tools

START = datetime(2026, 11, 2, tzinfo=UTC)
END = datetime(2026, 12, 2, tzinfo=UTC)


class _Row:
    def __init__(self, in_window, total, first, last):
        self.in_window = in_window
        self.total = total
        self.first = first
        self.last = last


class _Result:
    def __init__(self, row):
        self._row = row

    def one(self):
        return self._row


class _Session:
    """Just enough of an AsyncSession: records the SQL and returns one aggregate row."""

    def __init__(self, row):
        self.row = row
        self.sql = ""
        self.params = {}

    async def execute(self, statement, params=None):
        self.sql = str(statement)
        self.params = params or {}
        return _Result(self.row)


async def _note(row):
    session = _Session(row)
    note = await si_tools._shop_record_note(
        session, "11111111-1111-1111-1111-111111111111", start=START, end=END, days=30
    )
    return note, session


@pytest.mark.asyncio
async def test_an_empty_window_over_a_full_record_produces_the_note():
    """17 September 2026 is the real production day: 1,112.98 with nothing in the last 30 days."""
    sept = datetime(2026, 9, 17, 9, 0, tzinfo=UTC)
    note, _ = await _note(_Row(0, 1, sept, sept))

    assert note is not None
    assert note["orders_outside_the_window"] == 1
    assert note["record_first_day"] == "2026-09-17"
    assert note["record_last_day"] == "2026-09-17"
    assert "no orders at all in the last 30 day(s)" in note["note"]
    assert "2026-09-17" in note["note"]
    assert "never report an empty window as an empty shop" in note["note"]


@pytest.mark.asyncio
async def test_a_window_that_holds_orders_produces_no_note():
    note, _ = await _note(
        _Row(4, 4, datetime(2026, 11, 20, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))
    )

    assert note is None, "a normal question grew an extra block it does not need"


@pytest.mark.asyncio
async def test_a_shop_with_no_orders_at_all_produces_no_note():
    note, _ = await _note(_Row(0, 0, None, None))

    assert note is None, "an empty shop has no range to report, so nothing may be invented"


@pytest.mark.asyncio
async def test_the_read_is_scoped_to_the_shop_and_ignores_deleted_orders():
    """The aggregate must never count another shop's orders or a soft-deleted one."""
    _, session = await _note(
        _Row(0, 3, datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 9, 2, tzinfo=UTC))
    )

    assert "tenant_id = :tenant_id" in session.sql
    assert "deleted_at IS NULL" in session.sql
    assert session.params["tenant_id"] == "11111111-1111-1111-1111-111111111111"
    assert session.params["start"] == START and session.params["end"] == END


def test_both_number_paths_carry_the_note():
    """Wiring guard: the note is useless if the metric or comparison path forgets to attach it."""
    for name in ("_si_get_metric", "_si_compare_periods"):
        source = inspect.getsource(getattr(si_tools, name))
        assert "_shop_record_note(" in source, f"{name} never asks what the shop's record holds"
        assert "outside_the_window" in source, f"{name} drops the note it just computed"


def test_the_note_is_a_deterministic_read_not_a_model_call():
    """No provider call may sit in this path: it is one indexed aggregate."""
    source = inspect.getsource(si_tools._shop_record_note)
    assert "gateway" not in source and "completion" not in source
    assert source.count("await session.execute(") == 1
