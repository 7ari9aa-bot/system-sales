"""Every period report must read its end date the same way, and a new one cannot drift.

The shop asked for 1 December to 3 December and expects the 3rd inside the answer. Three
routes got that wrong once (a bare ``end`` was read as midnight of that day, so the 3rd was
empty), and the fix only holds if the next report route cannot quietly re-implement its own
midnight. This guard walks the report routers, finds every route that takes an end date, and
requires each one to declare — and to still contain — the basis it resolves the end with.
"""

from __future__ import annotations

import inspect

import pytest

from app.core import profit_report
from app.modules.analytics.routers import metrics, overview, retention
from app.modules.expenses import router as expenses_router
from app.modules.inventory import router as inventory_router
from app.modules.pos import router as pos_router

DATE_PARAMS = {"start", "end", "since", "until", "business_date", "date_from", "date_to"}

ROUTERS = [
    pos_router.router,
    inventory_router.router,
    expenses_router.router,
    profit_report.router,
    overview.router,
    metrics.router,
    retention.router,
]

# route path -> the basis that makes its end date inclusive, and a marker that must stay in
# the endpoint's module. "inclusive-date" parses a date and the service adds the day itself;
# "next-midnight" turns a bare date into the next midnight; "shared-window" uses the common
# analytics binder; "single-day" answers for one named day, so there is no end to resolve.
BASIS = {
    "/pos/reports/sales": ("inclusive-date", "date.fromisoformat(until)"),
    "/pos/reports/daily": ("single-day", "date.fromisoformat(business_date)"),
    "/pos/reports/top-products": ("inclusive-date", "date.fromisoformat(until)"),
    "/pos/reports/cashier-custody": ("inclusive-date", "date.fromisoformat(until)"),
    "/reports/profit": ("next-midnight", "_parse_end"),
    "/reports/profit/by-variant": ("next-midnight", "_parse_end"),
    "/reports/profit/rollups": ("next-midnight", "_parse_end"),
    "/expenses": ("inclusive-date", "date_to: date | None"),
    "/expenses/totals": ("inclusive-date", "date_to: date | None"),
    "/analytics/overview": ("shared-window", "bind_window"),
    "/analytics/daily-series": ("shared-window", "bind_window"),
    "/analytics/revenue/summary": ("shared-window", "bind_window"),
    "/analytics/metrics/{metric_name}": ("shared-window", "bind_window"),
}


def _report_routes():
    found = {}
    for router in ROUTERS:
        for route in getattr(router, "routes", []):
            path = getattr(route, "path", "")
            params = {
                p.name for p in getattr(getattr(route, "dependant", None), "query_params", [])
            }
            if params & DATE_PARAMS:
                found[path] = route
    return found


def test_every_period_report_declares_how_it_reads_its_end_date():
    found = _report_routes()
    undeclared = sorted(set(found) - set(BASIS))
    assert undeclared == [], (
        "a period report takes a date but does not say how it makes the end inclusive: "
        f"{undeclared}"
    )


@pytest.mark.parametrize("path", sorted(BASIS))
def test_the_declared_basis_is_still_in_the_route(path: str):
    found = _report_routes()
    if path not in found:
        pytest.skip(f"{path} is not mounted in this build")
    basis, marker = BASIS[path]
    endpoint = found[path].endpoint
    module = inspect.getmodule(endpoint)
    source = inspect.getsource(module)
    assert marker in source, (
        f"{path} declares the {basis} basis but {marker!r} is gone from "
        f"{getattr(module, '__name__', module)}"
    )


def test_a_picked_end_day_is_inside_the_profit_report():
    """The behaviour the marker cannot see: 3 December must reach 4 December midnight."""
    from datetime import UTC, datetime

    assert profit_report._parse_end("2026-12-03") == datetime(2026, 12, 4, tzinfo=UTC)
    # An explicit instant is still an exclusive bound, unchanged.
    exact = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
    assert profit_report._parse_end(exact.isoformat()) == exact
