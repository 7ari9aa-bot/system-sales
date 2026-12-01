"""§15 settings center — the automation time trigger's parser.

The Schedules page was pending because the engine fired on events only. It now
stores a five-field cron on the workflow and a poller claims what is due, so the
one thing that must be right before anything else is the expression parser: a
schedule the engine reads differently from the person who wrote it fires at the
wrong hour, and nobody finds out until the notification arrives at 3am.

These tests are pure (no session, no clock beyond the argument) so they run
anywhere, including a sandbox whose interpreter is older than the backend's.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.modules.automation.schedule import CronError, next_after, next_run_at, parse_cron


def _utc(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


# --- what the parser refuses -------------------------------------------------


@pytest.mark.parametrize(
    "expression",
    [
        "",  # nothing at all
        "* * * *",  # four fields
        "* * * * * *",  # six fields (seconds are not supported on purpose)
        "60 * * * *",  # minute out of range
        "* 24 * * *",  # hour out of range
        "* * 0 * *",  # day-of-month starts at 1
        "* * * 13 *",  # month out of range
        "* * * * 8",  # day-of-week out of range
        "10-5 * * * *",  # backwards range
        "*/0 * * * *",  # step of zero
        "abc * * * *",  # not a number
        "1,,2 * * * *",  # empty term
    ],
)
def test_a_expression_the_engine_cannot_compute_is_refused(expression):
    with pytest.raises(CronError):
        parse_cron(expression)


def test_the_refusal_names_the_field_that_is_wrong():
    """A merchant typing 60 in the minute field must be told 'minute', not 'invalid'."""
    with pytest.raises(CronError) as excinfo:
        parse_cron("60 * * * *")
    assert "minute" in str(excinfo.value)


# --- what it computes --------------------------------------------------------


def test_weekly_monday_nine_fires_the_next_monday_nine():
    # 2026-11-27 is a Friday; the next Monday 09:00 is 2026-11-30.
    assert next_run_at("0 9 * * 1", _utc(2026, 11, 27, 15, 51)) == _utc(2026, 11, 30, 9, 0)


def test_a_schedule_never_fires_in_the_past():
    """The result is strictly after the reference, so re-arming cannot loop."""
    reference = _utc(2026, 11, 30, 9, 0)  # exactly the moment it would fire
    assert next_run_at("0 9 * * 1", reference) == _utc(2026, 12, 7, 9, 0)


def test_steps_expand_to_the_quarter_hours():
    spec = parse_cron("*/15 * * * *")
    assert sorted(spec.minutes) == [0, 15, 30, 45]
    assert next_run_at("*/15 * * * *", _utc(2026, 11, 27, 15, 51)) == _utc(2026, 11, 27, 16, 0)


def test_day_of_month_or_weekday_not_and():
    """``0 9 1 * 1`` is the cron convention: the 1st OR a Monday.

    Reading it as AND ("the first that is also a Monday") is the classic bug and
    would make a monthly reminder skip months, so it is pinned here.
    """
    spec = parse_cron("0 9 1 * 1")
    assert spec.day_restricted and spec.weekday_restricted
    assert spec.matches_day(_utc(2026, 12, 1))  # a Tuesday that is the 1st
    assert spec.matches_day(_utc(2026, 12, 7))  # a Monday that is not the 1st
    assert not spec.matches_day(_utc(2026, 12, 8))  # neither


def test_seven_is_also_sunday():
    """Both spellings are in the wild, so both mean Sunday."""
    assert parse_cron("0 9 * * 0").weekdays == parse_cron("0 9 * * 7").weekdays == frozenset({0})


def test_a_bare_number_with_a_step_means_from_that_number_to_the_end():
    """``5/15`` is read as ``5-59/15``, which is what people mean by it."""
    assert sorted(parse_cron("5/15 * * * *").minutes) == [5, 20, 35, 50]


def test_utc_is_applied_to_a_naive_reference():
    """A naive datetime is treated as UTC rather than silently shifting by the host zone."""
    naive = datetime(2026, 11, 27, 15, 51)  # noqa: DTZ001 — the point of the test
    assert next_run_at("0 9 * * 1", naive) == _utc(2026, 11, 30, 9, 0)


def test_a_leap_day_expression_is_reachable():
    """29 February is legal; the horizon has to be long enough to find it."""
    result = next_run_at("0 0 29 2 *", _utc(2026, 3, 1))
    assert result == _utc(2028, 2, 29, 0, 0)


def test_an_impossible_expression_is_refused_rather_than_looping():
    """31 February can never happen: refuse it instead of searching for eight years."""
    spec = parse_cron("0 0 31 2 *")
    with pytest.raises(CronError):
        next_after(spec, _utc(2026, 1, 1))


def test_the_stored_text_is_normalised_whitespace():
    """The page saves what the parser read, so the row cannot carry stray spacing."""
    assert parse_cron("  0   9 *  * 1 ").text == "0 9 * * 1"
