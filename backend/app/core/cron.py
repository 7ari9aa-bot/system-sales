"""A five-field cron expression, evaluated in UTC: a CORE capability.

Moved here from ``app.modules.automation.schedule`` when a second module needed
it: section 14's Scheduled reports fires on a clock too, and an analytics ->
automation import would have been a new cross-module edge for a pure function
that owns no tables and touches no session. A cron parser is a capability, not
a domain, so it lives in ``app.core`` beside the other capabilities every module
may use. ``app.modules.automation.schedule`` re-exports every name below, so no
caller or test path changed.

Two decisions are deliberate:

* **Five fields, not six.** Second-level schedules buy nothing for shop
  automation and cost a parser nobody can read. ``minute hour day month
  weekday`` is the shape a merchant already knows from every other tool.
* **UTC, always.** A schedule stored in local time silently shifts twice a year
  and twice as many ways once a branch in another country is added. The page
  states the timezone instead of pretending to guess it.

Day-of-month and day-of-week follow the cron convention every implementation
shares: when BOTH are restricted the day matches if EITHER does. Reading that
as AND makes ``0 9 1 * 1`` mean "the first that is also a Monday", which is not
what the person who wrote it meant.

The parser is pure (no session, no clock beyond the argument) so the whole
surface is testable without a database, which is how it is tested here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

#: (name, low, high) in field order. Day-of-week is 0=Sunday and 7 is accepted
#: as a second spelling of Sunday, because both spellings are in the wild.
_FIELDS: tuple[tuple[str, int, int], ...] = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day of month", 1, 31),
    ("month", 1, 12),
    ("day of week", 0, 7),
)

#: How far ahead ``next_after`` will look before refusing. Eight years covers
#: every legal expression including 29 February, which can wait up to eight
#: years between leap days when paired with a weekday restriction.
_HORIZON_DAYS = 366 * 8


class CronError(ValueError):
    """The expression cannot be understood. The message names the field."""


@dataclass(frozen=True)
class CronSpec:
    """A parsed expression. Every set is already expanded, never a range."""

    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    day_restricted: bool
    weekday_restricted: bool
    text: str

    def matches_day(self, moment: datetime) -> bool:
        if moment.month not in self.months:
            return False
        day_ok = moment.day in self.days
        # Python: Monday=0 … Sunday=6. Cron: Sunday=0 … Saturday=6.
        weekday_ok = ((moment.weekday() + 1) % 7) in self.weekdays
        if self.day_restricted and self.weekday_restricted:
            return day_ok or weekday_ok
        if self.day_restricted:
            return day_ok
        if self.weekday_restricted:
            return weekday_ok
        return True


def _parse_field(text: str, name: str, low: int, high: int) -> tuple[frozenset[int], bool]:
    """Expand one field. Returns (values, restricted) — ``*`` is not restricted."""
    values: set[int] = set()
    restricted = False
    for term in text.split(","):
        term = term.strip()
        if not term:
            raise CronError(f"{name}: empty term")
        step = 1
        if "/" in term:
            base, _, step_text = term.partition("/")
            try:
                step = int(step_text)
            except ValueError as exc:
                raise CronError(f"{name}: '{step_text}' is not a step") from exc
            if step < 1:
                raise CronError(f"{name}: step must be at least 1")
            term = base.strip()
        if term == "*":
            start, end = low, high
        elif "-" in term:
            start_text, _, end_text = term.partition("-")
            try:
                start, end = int(start_text), int(end_text)
            except ValueError as exc:
                raise CronError(f"{name}: '{term}' is not a range") from exc
        else:
            try:
                start = int(term)
            except ValueError as exc:
                raise CronError(f"{name}: '{term}' is not a number") from exc
            # ``5/15`` means "from 5 to the end, every 15" — the same reading as
            # ``5-59/15``, which is what people mean when they write it.
            end = high if step > 1 else start
        if start < low or end > high:
            raise CronError(f"{name}: {start}-{end} is outside {low}-{high}")
        if start > end:
            raise CronError(f"{name}: range {start}-{end} runs backwards")
        values.update(range(start, end + 1, step))
        if not (term == "*" and step == 1):
            restricted = True
    if not values:
        raise CronError(f"{name}: matches nothing")
    return frozenset(values), restricted


def parse_cron(expression: str) -> CronSpec:
    """Parse ``minute hour day month weekday``. Raises :class:`CronError`."""
    if not isinstance(expression, str):
        raise CronError("expression must be text")
    parts = expression.split()
    if len(parts) != 5:
        raise CronError(f"expected five fields (minute hour day month weekday), got {len(parts)}")
    parsed = [
        _parse_field(parts[index], name, low, high)
        for index, (name, low, high) in enumerate(_FIELDS)
    ]
    minutes, _ = parsed[0]
    hours, _ = parsed[1]
    days, day_restricted = parsed[2]
    months, _ = parsed[3]
    weekdays_raw, weekday_restricted = parsed[4]
    # 7 is Sunday, spelled the other way. Collapsed here so no caller has to
    # remember that two numbers mean the same day.
    weekdays = frozenset(0 if value == 7 else value for value in weekdays_raw)
    return CronSpec(
        minutes=minutes,
        hours=hours,
        days=days,
        months=months,
        weekdays=weekdays,
        day_restricted=day_restricted,
        weekday_restricted=weekday_restricted,
        text=" ".join(parts),
    )


def next_after(spec: CronSpec, after: datetime) -> datetime:
    """First occurrence strictly after ``after``, in UTC.

    ``after`` is converted to UTC and truncated to the minute, then the search
    walks days (not minutes): a yearly expression costs ~365 day steps instead
    of half a million minute steps, and the hour/minute choice inside a matching
    day is a direct lookup in the sorted sets.
    """
    reference = after.astimezone(UTC) if after.tzinfo else after.replace(tzinfo=UTC)
    candidate = reference.replace(second=0, microsecond=0) + timedelta(minutes=1)
    hours = sorted(spec.hours)
    minutes = sorted(spec.minutes)
    limit = candidate + timedelta(days=_HORIZON_DAYS)
    while candidate < limit:
        if spec.matches_day(candidate):
            for hour in hours:
                if hour < candidate.hour:
                    continue
                for minute in minutes:
                    if hour == candidate.hour and minute < candidate.minute:
                        continue
                    return candidate.replace(hour=hour, minute=minute, second=0, microsecond=0)
        candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
    raise CronError(f"no occurrence within {_HORIZON_DAYS // 366} years of {reference.date()}")


def next_run_at(expression: str, after: datetime) -> datetime:
    """Convenience: parse and compute in one step."""
    return next_after(parse_cron(expression), after)
