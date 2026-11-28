"""Expenses and pricing answer to the shop's licence, like the rest of the shop.

Both routers were reachable by any member holding the legacy read code, with no
licence or installation question asked: an application boundary that stopped at
the routers listed in ``route_gate.ROUTER_PERMISSIONS``. These cases walk the
mounted routes so the gap cannot reopen on a route added later.
"""

from __future__ import annotations

from fastapi.routing import APIRoute

from app.applications.apparel.modules.expenses.router import router as expenses_router
from app.applications.apparel.modules.pricing.router import router as pricing_router

GATE = "_apparel_gate"


def _names(route: APIRoute) -> set[str]:
    names: set[str] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dependant = stack.pop()
        names.add(getattr(dependant.call, "__name__", ""))
        stack.extend(dependant.dependencies)
    return names


def _assert_gated(router, label: str) -> None:
    routes = [r for r in router.routes if isinstance(r, APIRoute)]
    assert routes, f"{label} mounted no routes"
    ungated = sorted(f"{sorted(r.methods)} {r.path}" for r in routes if GATE not in _names(r))
    assert ungated == [], f"{label} routes without the licence gate: {ungated}"


def test_expenses_carries_the_shop_licence() -> None:
    _assert_gated(expenses_router, "expenses")


def test_pricing_carries_the_shop_licence() -> None:
    _assert_gated(pricing_router, "pricing")
