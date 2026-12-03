"""A-01 — the day the shop is trading in is inside the window, and a till sale is revenue.

Measured live on fihrist.world: the owner asked «إجمالي مبيعات آخر 3 أيام» and the assistant
answered «مفيش مبيعات ولا أوردرات، الفلوس المتحصّلة صفر» while the till had 72 receipts worth
18,360.85 that same day. Two independent causes, both fixed here:

1. ``_period_window`` ended at midnight of today, so every window stopped before the day began.
   A window is now ``days`` shop days ending at the question's own moment, today included — the
   reading Shopify and Square use for a report that covers the day in progress.
2. ``delivered_revenue`` was read off ``shipments`` only. A counter sale is handed to the customer
   at the till, so its receipt is its delivery; the metric now counts the sale receipts too, and
   never counts a voided sale (its receipt is kept for the audit trail, the sale never happened).

Both assertions are pure reads of the resolved window and the compiled SQL, so they run without a
database and fail on the exact line that used to be wrong.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.modules.analytics.capabilities import _period_window
from app.modules.analytics.compiler import compile_metric

CAIRO = ZoneInfo("Africa/Cairo")


def test_the_window_includes_the_day_in_progress():
    """«آخر 3 أيام» on 3 December at 10:32 is 1 December 00:00 → now, so today counts."""
    reference = datetime(2026, 12, 3, 10, 32, tzinfo=CAIRO)
    period = _period_window(reference, days=3)
    assert period.start == datetime(2026, 12, 1, 0, 0, tzinfo=CAIRO)
    assert period.end == reference
    # The old reading: end = 3 December 00:00, which drops every sale of the 3rd.
    assert period.end > datetime(2026, 12, 3, 0, 0, tzinfo=CAIRO)


def test_one_day_is_today_from_the_shops_midnight():
    reference = datetime(2026, 12, 3, 23, 59, tzinfo=CAIRO)
    period = _period_window(reference, days=1)
    assert period.start == datetime(2026, 12, 3, 0, 0, tzinfo=CAIRO)
    assert period.end == reference


def test_the_window_keeps_the_shops_own_timezone():
    """The midnight is the shop's midnight, not UTC's: 22:00–24:00 in Cairo is one calendar day."""
    period = _period_window(datetime(2026, 12, 3, 23, 0, tzinfo=CAIRO), days=1)
    assert period.timezone == "Africa/Cairo"
    assert period.start.astimezone(UTC) == datetime(2026, 12, 2, 22, 0, tzinfo=UTC)


def test_a_window_of_no_days_is_refused_not_silently_treated_as_one():
    try:
        _period_window(datetime(2026, 12, 3, 10, 0, tzinfo=CAIRO), days=0)
    except ValueError:
        return
    raise AssertionError("a zero-day window must be refused")


def test_a_till_sale_is_delivered_and_a_void_is_not():
    """The revenue statement reads the sale receipts and excludes the voided ones."""
    period = _period_window(datetime(2026, 12, 3, 10, 0, tzinfo=CAIRO), days=3)
    sql, _params = compile_metric("delivered_revenue", uuid.uuid4(), period)
    assert "pos_receipts" in sql
    assert "pr.kind = 'sale'" in sql
    assert "pv.kind = 'void'" in sql
    # The courier arm is still there: a delivered shipment is revenue too, and the two arms are an
    # OR over the same orders, so an order that is both is counted once.
    assert "shipments" in sql
    assert "COUNT(DISTINCT o.id)" in sql
