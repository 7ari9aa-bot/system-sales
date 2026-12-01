"""The analytics group answers to the product that sells it.

Every figure in this group is derived from the shop's own sales, so it exists because
``retail.core`` was bought. The group answered without asking: a workspace whose
subscription excludes the core product could read its revenue and stock health through
the API while the sidebar simply hid the screen.

It is deliberately ``retail.core`` and not ``ai.business_intelligence``: the dashboard
home and the sidebar badges read ``/analytics/overview``, so a workspace that bought the
till but not the intelligence add-on must still get its own numbers.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.analytics.routers import _deps as analytics_deps
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts


def _gate():
    for dependency in analytics_deps.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_analytics_gate":
            return dependency.dependency
    raise AssertionError("the analytics router is mounted without an application gate")


async def test_the_analytics_router_declares_its_gate() -> None:
    assert _gate() is analytics_deps._analytics_gate


async def test_every_analytics_route_is_mounted_behind_the_aggregate_gate() -> None:
    # The sub-modules decorate the shared router object instead of mounting their own,
    # which is what makes the gate unavoidable. This holds that shape: a sub-router that
    # started declaring its own dependencies would escape it silently.
    assert analytics_deps.router.routes, "the analytics aggregate has no routes"
    for route in analytics_deps.router.routes:
        path = getattr(route, "path", None)
        if path is None:
            continue
        assert path.startswith("/analytics"), path


async def test_a_workspace_without_retail_core_is_refused(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset(),
            installation_states={"retail.core": "installed"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_workspace_with_retail_core_gets_through(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
