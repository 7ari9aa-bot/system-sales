"""Expenses answer to the product that records them.

An expense is a cost of running the shop: it feeds the profit report and the drawer. It was
served without asking, so a workspace whose subscription does not include ``retail.core``
could post and void costs through the API while the screens stayed hidden.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.expenses import router as expenses_router


def _gate():
    for dependency in expenses_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_expenses_gate":
            return dependency.dependency
    raise AssertionError("the expenses router is mounted without an application gate")


def test_the_expenses_router_declares_its_gate() -> None:
    assert _gate() is expenses_router._expenses_gate


async def test_a_workspace_without_retail_core_cannot_post_an_expense(monkeypatch) -> None:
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


async def test_a_workspace_with_retail_core_keeps_recording_costs(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
