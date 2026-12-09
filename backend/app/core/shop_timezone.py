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
"""

from __future__ import annotations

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
