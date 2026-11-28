"""The analytics surface is an addon, and no route on it is exempt.

Every analytics sub-module (overview, metrics, retention) hangs its routes on one
router declared in ``routers/_deps.py``. Gating that router covers all of them,
including routes added later; this case walks the mounted routes so a new
sub-module cannot slip in ungated.
"""

from __future__ import annotations

from fastapi.routing import APIRoute

from app.applications.apparel.modules.analytics.routers import router as analytics_router
from app.applications.apparel.modules.inventory.router import router as inventory_router
from app.applications.apparel.permissions import PERMISSIONS

AI_INTELLIGENCE = "apparel.ai_intelligence.view"


def _codes(route: APIRoute) -> set[str]:
    codes: set[str] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dependant = stack.pop()
        code = getattr(dependant.call, "code", None)
        if code:
            codes.add(code)
        stack.extend(dependant.dependencies)
    return codes


def test_every_analytics_route_requires_the_intelligence_addon() -> None:
    routes = [r for r in analytics_router.routes if isinstance(r, APIRoute)]
    assert routes, "the analytics router mounted no routes"
    ungated = sorted(
        f"{sorted(r.methods)} {r.path}" for r in routes if AI_INTELLIGENCE not in _codes(r)
    )
    assert ungated == [], f"analytics routes reachable without the addon: {ungated}"


def test_the_shop_itself_does_not_need_the_intelligence_addon() -> None:
    core = [r for r in inventory_router.routes if isinstance(r, APIRoute)]
    assert all(AI_INTELLIGENCE not in _codes(r) for r in core)


def test_the_intelligence_addon_code_is_declared() -> None:
    assert AI_INTELLIGENCE in {permission.code for permission in PERMISSIONS}
