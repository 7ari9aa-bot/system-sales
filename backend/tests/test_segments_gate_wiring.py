"""Segments answer to the product that sells them: marketing.

A segment is the targeting half of a campaign. Every route was served to every workspace, so a
shop that does not buy marketing could define segments, count them against its own customer base
and archive them through the API while the marketing screens stayed hidden.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.segments import router as segments_router


def _gate():
    for dependency in segments_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_segments_gate":
            return dependency.dependency
    raise AssertionError("the segments router is mounted without an application gate")


def test_the_segments_router_declares_its_gate() -> None:
    assert _gate() is segments_router._segments_gate


async def test_a_workspace_without_marketing_cannot_build_segments(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="growth.marketing",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"growth.marketing": "installed"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_workspace_with_marketing_keeps_its_segments(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="growth.marketing",
            entitled_applications=frozenset({"retail.core", "growth.marketing"}),
            installation_states={"retail.core": "active", "growth.marketing": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)


def test_the_segments_group_is_sold_by_marketing() -> None:
    from app.core.route_map.registry import GROUPS
    from app.modules.applications.manifests import REGISTRY

    assert GROUPS["segments"].owns("segments")
    sellers = [key for key, m in REGISTRY.items() if "segments" in m.api_groups]
    assert sellers == ["growth.marketing"]
