"""A picked end date means the whole day, not its midnight.

The owner who asks for 1 December to 3 December means the 3rd too. Every merchant report reads
it that way (Shopify: a selected range is inclusive of the current period), and the profit and
sell-through screens send bare dates, so reading the end as midnight emptied a range that ended
on a day the till had been selling all day.
"""

from datetime import UTC, datetime

from app.core.profit_report import _bounds, _parse_end


def test_a_bare_end_date_ends_at_the_next_midnight() -> None:
    assert _parse_end("2026-12-03") == datetime(2026, 12, 4, tzinfo=UTC)


def test_an_explicit_end_instant_is_kept_exact() -> None:
    assert _parse_end("2026-12-03T00:00:00") == datetime(2026, 12, 3, tzinfo=UTC)
    assert _parse_end("2026-12-03T09:30:00+02:00") == datetime(2026, 12, 3, 7, 30, tzinfo=UTC)


def test_a_sale_on_the_end_date_is_inside_the_window() -> None:
    lo, hi = _bounds(datetime(2026, 12, 1, tzinfo=UTC), _parse_end("2026-12-03"))
    assert lo <= datetime(2026, 12, 3, 12, 0, tzinfo=UTC) < hi


def test_the_profit_and_sell_through_routes_read_the_end_the_same_way() -> None:
    """The routes, not just the helper: a screen sending dates must get its last day."""
    import inspect

    from app.core import sell_through_report
    from app.core.profit_report import profit_by_variant, profit_summary

    for route in (profit_summary, profit_by_variant, sell_through_report.sell_through):
        source = inspect.getsource(route)
        assert "end=_parse_end(end)" in source, route.__name__
