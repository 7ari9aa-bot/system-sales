"""Issue #142 — the analysis routes enforce ``analytics:read``, not just the plan.

The bug: ``AnalyticsAICtx`` stacked two ``Depends`` in one ``Annotated`` and
FastAPI kept only the last, so the permission gate vanished from the
dependency tree — a signed-in user of a shop with the AI plan could post to
the sales chat, spend model budget and read the answers without ever holding
``analytics:read``. The fix composes both gates into one callable
(``_analytics_and_ai`` in ``app/modules/ai/routers/_deps.py``). These tests
pin the composition so the regression cannot come back silently:

* DB-free: walk each affected route's dependency tree and assert BOTH
  ``analytics:read`` and ``CanUseAI`` are present, and that the alias
  carries exactly one dependency (the composed callable).
* HTTP: an entitled member without the permission is refused (403); a member
  with both passes the gates (the handler then 404s — no SI agent is seeded
  — which is the point: the gates let it through); a plan without AI is
  refused after the permission passes.
"""

from __future__ import annotations

import uuid
from typing import get_args

import pytest
from fastapi.params import Depends as DependsMarker
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.ai.routers._deps import AnalyticsAICtx, _analytics_and_ai
from app.modules.ai.routers.sales import router as sales_router
from app.modules.ai.routers.sales import sales_intelligence_gate
from app.modules.identity.deps import AuthedUser, TenantContext, get_tenant_ctx

# The app mounts the AI router under /api/v1 — the bare /ai/... path is a
# routing 404, not the handler, and would make every gate test meaningless.
# The tree walk reads routes off the router itself, so it uses the
# router-local path; the HTTP cases use the mounted path.
ANALYSES = "/ai/sales/analyses"
DEEP_ANALYSES = "/ai/sales/deep-analyses"
SEND = "/ai/sales-chat/threads/{thread_id}/messages"
RETRY = "/ai/sales-chat/threads/{thread_id}/messages/{message_id}/retry"
ANALYSES_URL = "/api/v1" + ANALYSES


def _permission_codes(path: str, method: str) -> set[str]:
    """RBAC codes a route declares, found by walking its dependency tree."""
    for route in sales_router.routes:
        if route.path == path and method in route.methods:
            codes: set[str] = set()
            stack = list(route.dependant.dependencies)
            while stack:
                dependant = stack.pop()
                code = getattr(dependant.call, "code", None)
                if code:
                    codes.add(code)
                stack.extend(dependant.dependencies)
            return codes
    raise AssertionError(f"{method} {path} is not routed")


# ---------------------------------------------------------------------------
# 1. DB-free: both gates are in the tree, on every affected route.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [ANALYSES, DEEP_ANALYSES, SEND, RETRY],
)
def test_analysis_routes_enforce_analytics_read_and_ai_entitlement(path: str) -> None:
    assert _permission_codes(path, "POST") == {"analytics:read", "CanUseAI"}, (
        "the route must carry BOTH gates — stacking two Depends in one "
        "Annotated silently dropped the permission gate once before (#142)"
    )


def test_analytics_ai_alias_carries_exactly_one_dependency() -> None:
    """The alias is one composed callable, not two stacked Depends."""
    # ``fastapi.Depends`` is a factory function, not the class — the marker
    # stored in the Annotated metadata is ``fastapi.params.Depends``.
    depends = [m for m in get_args(AnalyticsAICtx)[1:] if isinstance(m, DependsMarker)]
    assert len(depends) == 1
    assert depends[0].dependency is _analytics_and_ai


# ---------------------------------------------------------------------------
# 2. HTTP: the gates refuse in the right order.
# ---------------------------------------------------------------------------


def _app(db: AsyncSession, *, permission_codes: set[str], entitled: bool, monkeypatch):
    tenant_id = uuid.uuid4()
    ctx = TenantContext(
        session=db,
        user=AuthedUser(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            role_code="member",
            is_platform_admin=False,
        ),
        tenant_id=tenant_id,
        role_code="member",
        permission_codes=set(permission_codes),
    )
    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    app.dependency_overrides[get_tenant_ctx] = _ctx
    # The product gate (ai.business_intelligence) is a separate concern with
    # its own tests; it would mask the permission/entitlement order here.
    app.dependency_overrides[sales_intelligence_gate] = lambda: None

    async def _can(session, tenant_id_, capability):
        return entitled

    monkeypatch.setattr(
        "app.modules.billing.services.entitlements.EntitlementService.can",
        _can,
    )
    return app


async def _post(app, path: str):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(path, json={"question": "What sold best last week?"})


async def test_entitled_member_without_permission_is_refused(
    db: AsyncSession, app_sessions_on_test_connection, monkeypatch
):
    app = _app(db, permission_codes=set(), entitled=True, monkeypatch=monkeypatch)
    response = await _post(app, ANALYSES_URL)
    assert response.status_code == 403, response.text


async def test_member_with_permission_and_entitlement_passes_the_gates(
    db: AsyncSession, app_sessions_on_test_connection, monkeypatch
):
    app = _app(db, permission_codes={"analytics:read"}, entitled=True, monkeypatch=monkeypatch)
    response = await _post(app, ANALYSES_URL)
    # Both gates pass, so the request reaches the handler — which 404s because
    # no sales-intelligence agent is seeded in this database. A 403 here would
    # mean a gate still stands in the way.
    assert response.status_code == 404, response.text


async def test_plan_without_ai_is_refused_after_permission_passes(
    db: AsyncSession, app_sessions_on_test_connection, monkeypatch
):
    app = _app(db, permission_codes={"analytics:read"}, entitled=False, monkeypatch=monkeypatch)
    response = await _post(app, ANALYSES_URL)
    assert response.status_code == 403, response.text
