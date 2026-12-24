"""The operations timeline answers to the product that produces it.

``/activity`` is the read-only record of what happened in the shop: sales, shifts, stock moves.
It was served without asking, so a workspace whose subscription does not include
``retail.core`` could read the whole operational history through the API while the screen
stayed hidden. The bar is the audit permission the screen uses (``activity:read``, owner/admin) plus the product.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.activity import router as activity_router
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts


def _gate():
    for dependency in activity_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_activity_gate":
            return dependency.dependency
    raise AssertionError("the activity router is mounted without an application gate")


def test_the_activity_router_declares_its_gate() -> None:
    assert _gate() is activity_router._activity_gate


async def test_a_workspace_without_retail_core_cannot_read_the_timeline(monkeypatch) -> None:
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


async def test_a_workspace_with_retail_core_keeps_its_timeline(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
