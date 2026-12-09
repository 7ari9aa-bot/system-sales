"""A calendar month can be measured: the owner's dates, not a trailing day count (C-01).

Every analytics tool took `days` only — a count of days ending NOW. «الشهر اللي فات» therefore
could not be measured at all, and the daily date block handed the model a rolling 31-day figure
under the words «الشهر اللي فات». In the live session that produced the answer «أنا بقارن آخر 30
يوم مع الـ30 يوم اللي قبلهم» to a question about November against October, in 38.7 s.

Now the tool takes start_date and end_date (both inclusive, in the shop's timezone) and the date
block tells the model those exact dates for last month. These tests pin both halves: the schema
accepts and validates the range, and the guidance that reaches the model names the dates instead
of a rolling count.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.core.errors import ValidationError
from app.modules.ai.agents.sales_intelligence.today import today_context
from app.modules.ai.agents.sales_intelligence.tools import (
    MAX_WINDOW_DAYS,
    SalesMetricsArgs,
    _resolve_explicit_window,
)


def test_the_metric_tool_accepts_an_explicit_calendar_range():
    args = SalesMetricsArgs(
        mode="value",
        metric_name="delivered_revenue",
        start_date="2026-11-01",
        end_date="2026-11-30",
    )
    assert args.start_date == date(2026, 11, 1)
    assert args.end_date == date(2026, 11, 30)
    # and the trailing count is still there for «آخر 30 يوم»
    assert SalesMetricsArgs(mode="value", metric_name="orders_placed", days=7).days == 7


def test_the_model_is_told_about_the_dates_so_it_can_use_them():
    from app.modules.ai.agents.sales_intelligence.tools import register_si_tools
    from app.modules.ai.tools import get_tool

    register_si_tools()
    spec = get_tool("si_sales_metrics")
    assert "start_date" in spec.description and "end_date" in spec.description
    assert "days" in spec.description  # the old path is still explained, not silently gone


def test_the_daily_block_names_last_months_dates_and_says_not_to_use_a_rolling_count():
    text = today_context(datetime(2026, 11, 15, tzinfo=ZoneInfo("Africa/Cairo")))
    line = next(row for row in text.split("\n") if "الشهر اللي فات" in row)
    assert "start_date=2026-10-01" in line and "end_date=2026-10-31" in line
    assert "مش شهر تقويمي" in line


def test_a_reversed_range_is_refused_without_touching_the_database():
    with pytest.raises(ValidationError) as caught:
        asyncio.run(
            _resolve_explicit_window(
                None,
                None,
                date(2026, 11, 30),
                date(2026, 11, 1),  # type: ignore[arg-type]
            )
        )
    assert "before start_date" in str(caught.value)


def test_an_unbounded_range_is_refused_rather_than_scanning_the_ledger():
    with pytest.raises(ValidationError) as caught:
        asyncio.run(
            _resolve_explicit_window(
                None,
                None,
                date(2024, 1, 1),
                date(2026, 11, 1),  # type: ignore[arg-type]
            )
        )
    assert str(MAX_WINDOW_DAYS) in str(caught.value)
