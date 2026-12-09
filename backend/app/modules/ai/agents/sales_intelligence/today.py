"""What day it is, for the owner assistant: facts the model cannot work out for itself.

ONE period semantics, everywhere (prompt, tool descriptions, ``_period_window``):
a trailing ``days=N`` window is N shop days ENDING NOW, today included up to this
moment (``days=1`` is today so far, never yesterday). A named calendar span that
does not end now — yesterday, last month — is expressed with explicit
``start_date``/``end_date`` (inclusive) on the tools that accept them; a trailing
count cannot isolate it. This module does that arithmetic once, in code, from the
real clock in the shop's zone, so the model never guesses a day count.

It returns FACTS for the model (dates and day counts), never words for the owner,
so it does not create a prepared reply: the model still writes every answer.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

# The ceilings the tools enforce: the sales reads stop at 90 days, the money reads at 366. They are
# stated in the main prompt (they never change), so this block carries only what changes daily.
SALES_MAX_DAYS = 90
MONEY_MAX_DAYS = 366

_DAYS_AR = ("الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")


def _first_of_month(d: date) -> date:
    return d.replace(day=1)


def _first_of_last_month(d: date) -> date:
    return _first_of_month(_first_of_month(d) - timedelta(days=1))


def today_context(now: datetime, zone: ZoneInfo | None = None) -> str:
    """The date block for the system message, computed from ``now`` in the shop's ``zone``.

    ``now`` may carry any zone (the server runs in UTC); ``zone`` is the shop's. When no zone is
    given, the clock's own zone is used.
    """
    if zone is not None:
        now = now.astimezone(zone)
    today = now.date()
    yesterday = today - timedelta(days=1)

    first_this = _first_of_month(today)
    first_last = _first_of_last_month(today)
    last_month_end = first_this - timedelta(days=1)

    # days=N ends now with today included, so "this month" (1st..today so far) is
    # today.day days — on the 1st that is days=1, the partial first day itself.
    this_month_days = today.day

    rows = [
        f"النهارده عند صاحب المحل: {today.isoformat()} ({_DAYS_AR[today.weekday()]}). "
        f"أمس: {yesterday.isoformat()}."
    ]
    rows.append(
        f"أمس لوحده: start_date={yesterday.isoformat()} وend_date={yesterday.isoformat()} "
        "(days=1 هي النهارده لحد دلوقتي، مش أمس)."
    )
    rows.append(
        f"هذا الشهر (من {first_this.isoformat()} لحد دلوقتي، النهارده جزئي): "
        f"days={this_month_days}، أو start_date={first_this.isoformat()} "
        f"وend_date={today.isoformat()}."
    )
    rows.append(
        f"الشهر اللي فات ({first_last.isoformat()} لحد {last_month_end.isoformat()}): "
        f"start_date={first_last.isoformat()} وend_date={last_month_end.isoformat()} "
        "(days متدحرجة لحد دلوقتي مش شهر تقويمي)."
    )
    return "\n".join(rows)


def now_in(zone: ZoneInfo) -> datetime:
    """The current instant in the shop's zone (a seam so tests can pin the clock)."""
    return datetime.now(UTC).astimezone(zone)
