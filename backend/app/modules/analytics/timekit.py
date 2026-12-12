"""Merchant-day bucketing for analytics (gap M10, §47/M10 remainder).

Spec §55's read models and the metric registry (``app/modules/platform/metrics.py``)
pin the rule: a calendar-day bucket is the MERCHANT's day, never UTC midnight.
Bucketing a UTC+4 market by UTC shifts every sale before 04:00 local into the
previous day, so a "daily" series is wrong by a few hours at both ends.

Where the zone comes from — ``resolve_timezone``, in ONE order:

1. the caller's own zone (an explicit ``?timezone=`` on the request),
2. ``tenants.timezone`` — the zone THIS merchant declared (§47/M10 remainder:
   the same move §47 made for money, where ``tenants.currency`` replaced a
   Python literal),
3. the DEPLOYMENT's ``ANALYTICS_TIMEZONE``,
4. UTC.

Layers 3-4 are a fallback, not a lie: one zone applied everywhere, NAMED in the
response, is honest in a way a silent UTC bucket is not. A tenant that wants its
own day sets it through the audited ``PUT /tenants/{id}/timezone``; existing
rows are NULL precisely so nothing moves under them.

Every answer also says WHICH layer produced it (`ResolvedTimezone.source`),
because "the merchant's day" and "the deployment's guess about the merchant's
day" are different claims and a reader must not be able to confuse them.

The resolution chain itself now lives in ``app.core.shop_timezone`` —
moved there verbatim so other modules (marketing's week plan) can use it
without importing analytics — and is re-exported here unchanged: the
names below ARE the core objects, not copies. Only the merchant-day
bucketing stays analytics-owned.

`merchant_day` is the single definition of the rule. The SQL in service.py
expresses the same rule with ``AT TIME ZONE``; keep the two in lockstep.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.shop_timezone import (
    FALLBACK_TIMEZONE,
    REPORTING_TZ_ENV,
    TIMEZONE_SOURCES,
    ResolvedTimezone,
    UnknownTimezoneError,
    resolve_timezone,
)

__all__ = [
    "FALLBACK_TIMEZONE",
    "REPORTING_TZ_ENV",
    "TIMEZONE_SOURCES",
    "ResolvedTimezone",
    "UnknownTimezoneError",
    "merchant_day",
    "merchant_day_window",
    "resolve_timezone",
]


def merchant_day(instant: datetime, tz: str | None = None) -> date:
    """The merchant calendar day an instant belongs to.

    A naive instant is read as UTC: every timestamp column in this schema is
    ``timestamptz``, so a naive value only arrives from a hand-written test.
    """
    zone = ZoneInfo(resolve_timezone(tz))
    aware = instant if instant.tzinfo is not None else instant.replace(tzinfo=UTC)
    return aware.astimezone(zone).date()


def merchant_day_window(day: date, tz: str | None = None) -> tuple[datetime, datetime]:
    """The ``[since, until)`` UTC instants covering one merchant calendar day.

    Returned in UTC because every window filter in this codebase compares
    against a ``timestamptz`` column; the day itself is a merchant-day label.
    A day that contains a DST fold has no valid local midnight, which
    ``ZoneInfo`` resolves to an offset guess — acceptable here because a
    merchant-day *bucket* is still well defined by `merchant_day`.
    """
    zone = ZoneInfo(resolve_timezone(tz))
    since = datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(UTC)
    until = (datetime(day.year, day.month, day.day, tzinfo=zone) + timedelta(days=1)).astimezone(
        UTC
    )
    return since, until
