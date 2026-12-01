"""The ledger answers to the product that earns the money.

``finance:read`` decides who inside a workspace may see the books. It says nothing about
whether the workspace bought the product the books belong to, so an unentitled workspace
could read the chart of accounts and the trial balance straight from the API while the
screens that show them stayed closed.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.financial import router as financial_router


def _gate():
    for dependency in financial_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_ledger_gate":
            return dependency.dependency
    raise AssertionError("the financial router is mounted without an application gate")


def test_the_financial_router_declares_its_gate() -> None:
    assert _gate() is financial_router._ledger_gate


async def test_a_workspace_without_retail_core_cannot_read_the_books(monkeypatch) -> None:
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


async def test_a_workspace_with_retail_core_still_reads_its_ledger(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
