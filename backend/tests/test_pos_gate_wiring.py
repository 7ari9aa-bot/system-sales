"""The cashier router answers to the product that sells it.

Inventory and purchasing were gated first because they move stock and spend
money. The POS group is next in the map, and it is the one that takes payment:
an unentitled workspace must be refused by the API itself, not by a hidden
sidebar entry.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.pos import router as pos_routes


def _gate():
    for dependency in pos_routes.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_pos_gate":
            return dependency.dependency
    raise AssertionError("the pos router is mounted without an application gate")


async def test_the_pos_router_declares_its_gate() -> None:
    assert _gate() is pos_routes._pos_gate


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
