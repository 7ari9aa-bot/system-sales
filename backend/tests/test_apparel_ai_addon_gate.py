"""The AI surface is an addon, and every route on it must say so.

``/ai`` is mounted by extending the parent router's route list, which copies the
routes and their dependants but not any dependency you add afterwards. The addon
therefore goes on at mount time; this case walks the mounted routes and fails if
any of them can be reached without the addon code.
"""

from __future__ import annotations

from fastapi.routing import APIRoute

from app.applications.apparel.modules.ai.router import router as ai_router
from app.applications.apparel.modules.inventory.router import router as inventory_router
from app.applications.apparel.permissions import PERMISSIONS

AI_SUPPORT = "apparel.ai_support.use"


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


def test_every_ai_route_requires_the_ai_addon() -> None:
    routes = [r for r in ai_router.routes if isinstance(r, APIRoute)]
    assert routes, "the AI router mounted no routes"
    ungated = sorted(f"{sorted(r.methods)} {r.path}" for r in routes if AI_SUPPORT not in _codes(r))
    assert ungated == [], f"AI routes reachable without the addon: {ungated}"


def test_the_shop_itself_does_not_need_the_ai_addon() -> None:
    core = [r for r in inventory_router.routes if isinstance(r, APIRoute)]
    assert all(AI_SUPPORT not in _codes(r) for r in core)


def test_the_ai_addon_code_is_declared() -> None:
    assert AI_SUPPORT in {permission.code for permission in PERMISSIONS}
