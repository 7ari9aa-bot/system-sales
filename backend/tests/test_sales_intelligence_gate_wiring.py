"""Sales intelligence answers to the product that sells it.

``/ai/sales/analyses`` and the merchant sales chat were served to any signed-in
workspace: a shop that never bought ``ai.business_intelligence`` could ask for a
full sales investigation, read the findings, and chat with the agent. The gate is
attached per route because the AI aggregator flattens sub-routers with
``routes.extend``, which drops router-level dependencies - so a gate declared on the
sub-router would have looked enforced and done nothing.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from app.core.errors import PermissionDeniedError
from app.modules.ai.routers import sales as sales_routes
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts


def _gated_routes() -> list[APIRoute]:
    return [r for r in sales_routes.router.routes if isinstance(r, APIRoute)]


def _carries_gate(route: APIRoute) -> bool:
    return any(
        getattr(dep.call, "__name__", "") == "sales_intelligence_gate"
        for dep in route.dependant.dependencies
    )


def test_every_sales_intelligence_route_carries_the_gate() -> None:
    routes = _gated_routes()
    assert routes, "the sales router exposes no routes"
    ungated = sorted(r.path for r in routes if not _carries_gate(r))
    assert not ungated, f"sales-intelligence routes served without their product: {ungated}"


def test_sales_intelligence_is_sold_as_its_own_application() -> None:
    from app.modules.applications.manifests import get_manifest

    manifest = get_manifest("ai.business_intelligence")
    assert "retail.core" in manifest.dependencies, "intelligence cannot stand without the shop"
    assert "sales-intelligence" in manifest.api_groups


async def test_a_workspace_without_intelligence_cannot_read_an_analysis(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="ai.business_intelligence",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await sales_routes.sales_intelligence_gate(ctx)


async def test_a_workspace_that_bought_intelligence_keeps_it(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="ai.business_intelligence",
            entitled_applications=frozenset({"retail.core", "ai.business_intelligence"}),
            installation_states={"retail.core": "active", "ai.business_intelligence": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await sales_routes.sales_intelligence_gate(ctx)
