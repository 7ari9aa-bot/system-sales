"""Workflows answer to the product that sells them: the base shop.

A workflow acts on the tenant's own data by itself once it is active: it fires on business
events and runs the definition every execution pinned. Every route here was served to every
workspace, so one outside the base product could schedule that work through the API while its
screens were closed. Its writes already demanded ``settings:write``, so the product was never
in doubt.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.automation import router as automation_router


def _gate():
    for dependency in automation_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_workflows_gate":
            return dependency.dependency
    raise AssertionError("the workflows router is mounted without an application gate")


def test_the_workflows_router_declares_its_gate() -> None:
    assert _gate() is automation_router._workflows_gate


async def test_a_workspace_outside_the_base_product_cannot_schedule_workflows(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"growth.marketing"}),
            installation_states={"retail.core": "installed"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_shop_with_the_base_product_keeps_its_workflows(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)


def test_the_workflows_group_is_sold_by_the_base_shop() -> None:
    from app.core.route_map.registry import GROUPS
    from app.modules.applications.manifests import REGISTRY

    assert GROUPS["workflows"].owns("automation")
    sellers = [key for key, m in REGISTRY.items() if "workflows" in m.api_groups]
    assert sellers == ["retail.core"]
