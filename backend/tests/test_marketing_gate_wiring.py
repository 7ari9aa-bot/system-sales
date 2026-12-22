"""Marketing answers to the product that sells it.

Campaigns, touchpoints, leads, conversions and channel attribution were served to every
workspace: a shop that never bought ``growth.marketing`` could start campaigns and read the
revenue attributed to each channel straight through the API. The group was also missing from
the route map, so no test could have noticed.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.marketing.routers import _deps as marketing_deps


def _gate():
    for dependency in marketing_deps.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_marketing_gate":
            return dependency.dependency
    raise AssertionError("the marketing router is mounted without an application gate")


def test_the_marketing_router_declares_its_gate() -> None:
    assert _gate() is marketing_deps._marketing_gate


def test_marketing_is_sold_as_its_own_application() -> None:
    from app.modules.applications.manifests import REGISTRY, get_manifest

    manifest = get_manifest("growth.marketing")
    assert "retail.core" in manifest.dependencies, "marketing cannot stand without the shop"
    assert set(manifest.api_groups) == {"marketing", "campaigns", "journeys", "segments"}
    for group in manifest.api_groups:
        sellers = [key for key, m in REGISTRY.items() if group in m.api_groups]
        assert sellers == ["growth.marketing"], group


async def test_a_workspace_without_marketing_cannot_start_a_campaign(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="growth.marketing",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_workspace_that_bought_marketing_keeps_it(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="growth.marketing",
            entitled_applications=frozenset({"retail.core", "growth.marketing"}),
            installation_states={"retail.core": "active", "growth.marketing": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
