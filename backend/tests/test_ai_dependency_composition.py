"""The AI routes must enforce the permission AND the plan, not whichever Depends survived.

``AnalyticsAICtx`` was written as ``Annotated[TenantContext, Depends(require_permission(
"analytics:read")), Depends(require_ai_entitlement())]``. FastAPI keeps only the last
``Depends`` of an annotated parameter, so the permission gate was never in the route's
dependency tree: an entitled member with no ``analytics:read`` could reach the sales
analysis and the assistant chat routes that the plain ``AnalyticsCtx`` refuses.

These tests fail on that shape and pass on a composed callable.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.ai.routers import sales as sales_routes
from app.modules.ai.routers._deps import AnalyticsAICtx, require_analytics_ai

#: The routes that mint model spend behind ``AnalyticsAICtx``.
_AI_ROUTE_PATHS = (
    "/ai/sales/analyses",
    "/ai/sales/deep-analyses",
    "/ai/sales-chat/threads/{thread_id}/messages",
    "/ai/sales-chat/threads/{thread_id}/messages/{message_id}/retry",
)


class _Ctx:
    """A tenant context with the attributes both gates read."""

    def __init__(self, codes: set[str]) -> None:
        self.session = object()
        self.tenant_id = uuid.uuid4()
        self.permission_codes = codes
        self.role_code = "manager"


def _gate_names(route: Any) -> set[str]:
    """Every permission or capability code a route declares, through its dependency tree."""
    found: set[str] = set()

    def walk(dependant: Any) -> None:
        for dep in dependant.dependencies:
            for attr in ("code", "capability"):
                value = getattr(dep.call, attr, None)
                if isinstance(value, str):
                    found.add(value)
            walk(dep)

    walk(route.dependant)
    return found


def _route(path: str, method: str = "POST") -> Any:
    """The route that spends model budget: same path, the POST one.

    ``/ai/sales-chat/threads/{thread_id}/messages`` is also a GET (reading the history),
    gated by the plain permission — matching on the path alone picks the wrong door.
    """
    for route in sales_routes.router.routes:
        if getattr(route, "path", "") == path and method in getattr(route, "methods", set()):
            return route
    raise AssertionError(f"the {method} route {path!r} is gone")


@pytest.mark.parametrize("path", _AI_ROUTE_PATHS)
def test_the_ai_routes_enforce_the_permission_and_the_plan(path: str) -> None:
    gates = _gate_names(_route(path))

    assert "analytics:read" in gates, f"{path}: the analytics permission gate is not in the tree"
    assert "CanUseAI" in gates, f"{path}: the AI plan gate is not in the tree"


@pytest.mark.asyncio
async def test_an_entitled_member_without_the_permission_is_refused(monkeypatch) -> None:
    from app.modules.billing.services.entitlements import EntitlementService

    async def plan_allows_ai(_session, _tenant_id, _code) -> bool:
        return True

    monkeypatch.setattr(EntitlementService, "can", plan_allows_ai)

    with pytest.raises(PermissionDeniedError) as refused:
        await require_analytics_ai()(_Ctx(codes=set()))

    assert "analytics:read" in str(refused.value)


@pytest.mark.asyncio
async def test_a_member_with_both_gates_passes(monkeypatch) -> None:
    from app.modules.billing.services.entitlements import EntitlementService

    async def plan_allows_ai(_session, _tenant_id, _code) -> bool:
        return True

    monkeypatch.setattr(EntitlementService, "can", plan_allows_ai)
    ctx = _Ctx(codes={"analytics:read"})

    assert await require_analytics_ai()(ctx) is ctx


@pytest.mark.asyncio
async def test_a_plan_without_ai_is_refused_after_the_permission(monkeypatch) -> None:
    from app.modules.billing.services.entitlements import EntitlementService

    async def plan_refuses_ai(_session, _tenant_id, _code) -> bool:
        return False

    monkeypatch.setattr(EntitlementService, "can", plan_refuses_ai)

    with pytest.raises(PermissionDeniedError) as refused:
        await require_analytics_ai()(_Ctx(codes={"analytics:read"}))

    assert refused.value.details.get("capability") == "CanUseAI"


def test_the_alias_carries_one_dependency_not_two() -> None:
    """The alias must stay a single composed callable; two Depends is the bug itself."""
    metadata = AnalyticsAICtx.__metadata__

    assert len(metadata) == 1, f"stacked dependencies are back: {metadata}"
    assert isinstance(metadata[0].dependency, require_analytics_ai)
