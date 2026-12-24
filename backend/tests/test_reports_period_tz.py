"""Report bare dates are SHOP days, never UTC days (Cairo dawn defect).

A sale at 00:30 in Cairo belongs to that Cairo day. The profit and
sell-through routers used to parse a bare ``start``/``end`` date as UTC
midnight, shaving the first hours off every period and disagreeing with
the sales-by-day report, which already counts shop days.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.profit_report import _parse, _parse_end

CAIRO = ZoneInfo("Africa/Cairo")


def test_bare_start_date_is_shop_midnight():
    start = _parse("2026-12-24", "start", CAIRO)
    assert start == datetime(2026, 12, 24, tzinfo=CAIRO)
    # 22:00 UTC on the 23rd: a 00:30 Cairo sale on the 24th is inside.
    assert start.astimezone(UTC) == datetime(2026, 12, 23, 22, tzinfo=UTC)


def test_bare_end_date_is_the_whole_shop_day():
    end = _parse_end("2026-12-24", CAIRO)
    assert end == datetime(2026, 12, 25, tzinfo=CAIRO)


def test_explicit_datetime_keeps_its_instant():
    at = _parse("2026-12-24T00:30:00+02:00", "start", CAIRO)
    assert at == datetime(2026, 12, 23, 22, 30, tzinfo=UTC)
    end = _parse_end("2026-12-25T00:00:00+02:00", CAIRO)
    assert end == datetime(2026, 12, 24, 22, tzinfo=UTC)


def test_no_zone_falls_back_to_utc():
    assert _parse("2026-12-24", "start") == datetime(2026, 12, 24, tzinfo=UTC)
    assert _parse_end("2026-12-24") == datetime(2026, 12, 25, tzinfo=UTC)
