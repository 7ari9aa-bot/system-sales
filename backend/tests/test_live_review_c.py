"""Live-review cluster C: shop timezone, digest default/due, analytics labels.

Unit-level pins (no database): the shop clock resolution, the digest
due rule on the shop's local day, and the email master default that
makes the digest mode deliver anything at all.
"""

from __future__ import annotations

from datetime import UTC, datetime


def test_shop_timezone_declared_wins_then_country_then_utc() -> None:
    from app.core.shop_timezone import shop_timezone

    assert shop_timezone("Asia/Riyadh", "EG") == "Asia/Riyadh"
    # The live defect: an EG shop that never picked a zone read UTC on
    # the notifications screen and bucketed analytics by a UTC day.
    assert shop_timezone(None, "EG") == "Africa/Cairo"
    assert shop_timezone("", "SA") == "Asia/Riyadh"
    assert shop_timezone(None, None) == "UTC"
    assert shop_timezone("Not/AZone", "EG") == "Africa/Cairo"


def test_email_master_defaults_on_so_digest_can_deliver() -> None:
    from app.modules.settings.registry import get_definition

    # Push has no delivery path and the personal email switch defaults
    # on; a False workspace master silently disabled the digest mode.
    assert get_definition("notifications.email_enabled").default is True
    assert get_definition("notifications.digest_mode").default == "realtime"


def test_daily_digest_due_on_shops_next_local_day_not_24h() -> None:
    from app.modules.notifications.service import digest_due

    # 23:30 Cairo (21:30 UTC in winter) held; due next Cairo morning,
    # long before 24h of age — and not due later that same Cairo night.
    first = datetime(2026, 12, 9, 21, 30, tzinfo=UTC)
    same_night = datetime(2026, 12, 9, 21, 45, tzinfo=UTC)
    next_morning = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    assert digest_due("daily", first, same_night, "Africa/Cairo") is False
    assert digest_due("daily", first, next_morning, "Africa/Cairo") is True
    # In UTC the same instants are one calendar day apart only at the
    # second check too, but a 01:30 Cairo order (23:30 UTC prior day)
    # must not be due at 03:00 Cairo the same local day.
    early = datetime(2026, 12, 9, 23, 30, tzinfo=UTC)  # 01:30 Cairo Dec 10
    later = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)  # 03:00 Cairo Dec 10
    assert digest_due("daily", early, later, "Africa/Cairo") is False
    assert digest_due("daily", early, later, "UTC") is True  # the old bug


def test_hourly_and_realtime_digest_due() -> None:
    from app.modules.notifications.service import digest_due

    first = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    assert digest_due("hourly", first, datetime(2026, 12, 9, 10, 59, tzinfo=UTC), "UTC") is False
    assert digest_due("hourly", first, datetime(2026, 12, 9, 11, 0, tzinfo=UTC), "UTC") is True
    assert digest_due("realtime", first, first, "UTC") is True
