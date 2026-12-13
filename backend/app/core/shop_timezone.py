"""The shop's clock — one resolution every surface shares.

A tenant row's ``timezone`` is NULL until the owner picks a zone, and NULL
used to fall through to UTC on the notifications screen, in quiet hours,
in the daily summary and in analytics day buckets — an Egyptian shop
(``country_code='EG'``, the column default) silently counted its day in
UTC while its country profile already knew ``Africa/Cairo``.

The shop's zone is therefore: the zone the shop declared, else its
country profile's default zone, else UTC. The country layer is not a
guess about a person; it is the market the shop itself registered in,
the same profile that supplies its currency and dialect defaults.

This module also owns ``resolve_timezone`` — a DIFFERENT resolution with
different semantics, moved here verbatim from
``app.modules.analytics.timekit`` (which re-exports it) so modules that
need the reporting chain do not import analytics to get it. Its chain is
caller -> tenant -> ``ANALYTICS_TIMEZONE`` deployment zone -> UTC, it
validates strictly (an unresolvable stored zone raises instead of
falling through), and it names which layer answered. ``shop_timezone``
above never raises and consults the country profile instead of the
deployment zone. The two are not interchangeable; do not merge them.
"""

from __future__ import annotations

import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.country import get_country


def _resolvable(name: str | None) -> str | None:
    candidate = (name or "").strip()
    if not candidate:
        return None
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return candidate


def shop_timezone(tenant_timezone: str | None, country_code: str | None) -> str:
    """Declared zone -> country profile zone -> UTC. Always resolvable."""
    declared = _resolvable(tenant_timezone)
    if declared is not None:
        return declared
    country = get_country(country_code)
    if country is not None:
        zone = _resolvable(country.default_timezone)
        if zone is not None:
            return zone
    return "UTC"


# --- resolve_timezone: the reporting chain (moved verbatim from
# app.modules.analytics.timekit; that module re-exports these names) ---

REPORTING_TZ_ENV = "ANALYTICS_TIMEZONE"
FALLBACK_TIMEZONE = "UTC"

#: The layers `resolve_timezone` walks, in order. Exported as a tuple so the
#: readers (and the API contract tests) name the same set this module walks.
TIMEZONE_SOURCES: tuple[str, ...] = ("param", "tenant", "deployment", "fallback")


class UnknownTimezoneError(ValueError):
    """An IANA zone name the runtime cannot resolve — refuse rather than
    silently fall back to UTC, which is the bug this module exists to fix."""


class ResolvedTimezone(str):
    """A zone that remembers which layer of the chain answered.

    It IS a string — ``ZoneInfo(zone)``, an ``AT TIME ZONE`` bind and JSON all
    take it unchanged — but the ``source`` is what lets a reader that resolved
    the chain EARLY hand it down without silencing a lower layer.
    ``analytics/router.py`` does exactly that today: it validates the query
    parameter before it has looked at the tenant's row. Without provenance, the
    deployment zone it produces would look like a caller's choice and would mask
    ``tenants.timezone`` — re-creating in one line the gap this closes.
    """

    source: str

    def __new__(cls, value: str, *, source: str) -> ResolvedTimezone:
        if source not in TIMEZONE_SOURCES:
            raise ValueError(f"not a resolution layer: {source!r}")
        instance = super().__new__(cls, value)
        instance.source = source
        return instance


def _validated(candidate: str, source: str) -> ResolvedTimezone:
    name = (candidate or "").strip()
    if not name:
        raise UnknownTimezoneError(f"unknown timezone: {candidate!r}")
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise UnknownTimezoneError(f"unknown timezone: {name!r}") from exc
    return ResolvedTimezone(name, source=source)


def _from_caller(name: str | None) -> str | None:
    """The caller's own zone, or None when the caller deferred.

    A `ResolvedTimezone` whose source is NOT ``param`` was produced by a lower
    layer of this same chain — the caller forwarded it, it did not choose it —
    so the tenant layer still gets to speak.
    """
    if name is None:
        return None
    if isinstance(name, ResolvedTimezone) and name.source != "param":
        return None
    return (str(name)).strip() or None


def resolve_timezone(
    name: str | None = None, *, tenant_timezone: str | None = None
) -> ResolvedTimezone:
    """The zone a merchant's day is counted in, and who said so.

    Order: ``name`` (the caller's own) -> ``tenant_timezone`` (the tenant's
    column) -> ``ANALYTICS_TIMEZONE`` -> UTC. Every layer is validated here, in
    one place: a stored zone that no longer resolves fails closed rather than
    quietly bucketing a Cairo shop in UTC.
    """
    caller = _from_caller(name)
    if caller is not None:
        return _validated(caller, "param")

    tenant = (tenant_timezone or "").strip()
    if tenant:
        return _validated(tenant, "tenant")

    deployment = (os.getenv(REPORTING_TZ_ENV) or "").strip()
    if deployment:
        return _validated(deployment, "deployment")

    return _validated(FALLBACK_TIMEZONE, "fallback")
