"""Analytics pages redesign: window/comparison rules, annotations, insights.

Pins the research rules in code: today compares to the same weekday last
week up to the same hour (never a full yesterday), month compares to the
previous month's same elapsed time, custom is merchant-day bounded, sparse
data suppresses %/ranking insights, and insight ranking is deterministic
from measured envelopes only.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.modules.analytics import metric_service
from app.modules.analytics.routers.cards import resolve_window

NOW = datetime(2026, 12, 9, 10, 36, tzinfo=UTC)  # Wed 12:36 Cairo


def test_today_compares_same_weekday_same_hour() -> None:
    since, until, prev_since, prev_until, code = resolve_window(
        "today", 30, "Africa/Cairo", now=NOW
    )
    assert code == "same_weekday"
    assert until == NOW
    assert prev_until == NOW - timedelta(days=7)
    assert prev_since == since - timedelta(days=7)
    # Merchant-local midnight, not UTC midnight (Cairo is UTC+2 in Dec).
    assert since.hour == 22 and since.day == 8


def test_month_compares_previous_month_same_elapsed() -> None:
    since, until, prev_since, prev_until, code = resolve_window(
        "month", 30, "Africa/Cairo", now=NOW
    )
    assert code == "previous_period"
    assert prev_until - prev_since == until - since
    assert prev_since < since


def test_custom_window_is_merchant_days_inclusive() -> None:
    since, until, prev_since, prev_until, _ = resolve_window(
        "custom",
        30,
        "Africa/Cairo",
        custom_since=date(2026, 12, 1),
        custom_until=date(2026, 12, 7),
        now=NOW,
    )
    assert (until - since).days == 7
    assert prev_until == since and (since - prev_since).days == 7
    with pytest.raises(HTTPException):
        resolve_window(
            "custom",
            30,
            "Africa/Cairo",
            custom_since=date(2026, 12, 7),
            custom_until=date(2026, 12, 1),
            now=NOW,
        )
    with pytest.raises(HTTPException):
        resolve_window("bogus", 30, "Africa/Cairo", now=NOW)


def test_islamic_annotations_land_in_window() -> None:
    out = metric_service.islamic_annotations(
        datetime(2026, 2, 1, tzinfo=UTC), datetime(2026, 4, 1, tzinfo=UTC)
    )
    codes = [a["code"] for a in out]
    assert "ramadan_start" in codes and "eid_fitr" in codes
    assert all(a["approximate"] for a in out)
    assert (
        metric_service.islamic_annotations(
            datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC)
        )
        == []
    )


def _cards(**over):
    base = {
        "orders_count": {"value": 2},
        "net_sales": {"value": "450.00"},
        "period_over_period": {"value": None, "delta": "450.00"},
        "return_rate": {"value": "19.6", "n": 3, "returned_units": 2, "refunded": "110.00"},
        "dead_stock": {"value": "34140.00", "n": 120},
        "gross_margin": {"coverage": "100.0", "n": 3},
        "channel_sales": {"rows": [{"channel": "pos", "share_pct": "100.0"}]},
        "size_curve": {"by_size": [{"label": "M", "units_sold": 2, "on_hand": 0}]},
        "busy_hours": {"n": 2, "rows": [{"weekday": 3, "hour": 20, "receipts": 2}]},
    }
    base.update(over)
    return base


def test_sparse_insights_suppress_percentages_and_rankings() -> None:
    out = metric_service.rank_insights(_cards(), {"orders_count": {"value": 0}})
    codes = [c["code"] for c in out]
    # 2 orders: no net-change %, no returns-rate claim, no channel ranking,
    # no busy-hour claim — dead-stock money (inventory fact) may speak.
    assert codes == ["dead_stock_locked"]


def test_rich_insights_ranked_deterministically_max_three() -> None:
    cards = _cards(
        orders_count={"value": 712},
        net_sales={"value": "184250.00"},
        period_over_period={"value": "18.0", "delta": "28100.00"},
        return_rate={"value": "12.5", "n": 900, "returned_units": 90, "refunded": "9000.00"},
        gross_margin={"coverage": "55.0", "n": 900},
        channel_sales={"rows": [{"channel": "whatsapp", "share_pct": "64.0"}]},
        size_curve={"by_size": [{"label": "L", "units_sold": 40, "on_hand": 0}]},
        busy_hours={"n": 400, "rows": [{"weekday": 4, "hour": 20, "receipts": 60}]},
    )
    out = metric_service.rank_insights(cards, {"orders_count": {"value": 600}})
    assert len(out) == 3
    assert out == metric_service.rank_insights(cards, {"orders_count": {"value": 600}})
    assert out[0]["score"] >= out[1]["score"] >= out[2]["score"]
    assert all(c["n"] >= 10 for c in out)


def test_7d_is_seven_merchant_calendar_days_not_eight_dates() -> None:
    # Live finding 2026-12-09: a rolling now-7d window charted 8 dates.
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Africa/Cairo")
    for period, span in (("7d", 7), ("30d", 30), ("90d", 90)):
        since, until, prev_since, prev_until, code = resolve_window(
            period, 30, "Africa/Cairo", now=NOW
        )
        assert code == "previous_period"
        assert until == NOW
        # Since is merchant-local midnight span-1 days before today, so the
        # daily series buckets into exactly `span` dates incl. partial today.
        assert since.astimezone(zone).hour == 0
        assert (NOW.astimezone(zone).date() - since.astimezone(zone).date()).days == span - 1
        # Comparison: same elapsed slice, one block earlier (also span dates).
        assert prev_until == NOW - timedelta(days=span)
        assert prev_since == since - timedelta(days=span)
