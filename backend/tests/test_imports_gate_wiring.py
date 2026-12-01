"""Imports answer to the product that receives the goods.

An import creates products and opening stock: it is how a shop's catalogue gets filled.
It was served to every workspace, so a subscription without ``retail.core`` could still
write the catalogue and the ledger through the API while the screens stayed hidden.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.imports import router as imports_router


def _gate():
    for dependency in imports_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_imports_gate":
            return dependency.dependency
    raise AssertionError("the imports router is mounted without an application gate")


def test_the_imports_router_declares_its_gate() -> None:
    assert _gate() is imports_router._imports_gate


async def test_a_workspace_without_retail_core_cannot_import(monkeypatch) -> None:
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


async def test_a_workspace_with_retail_core_keeps_importing(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
