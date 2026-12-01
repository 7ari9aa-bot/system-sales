"""The customers router answers to the product that sells it.

Purchasing and inventory were gated first because they create stock and spend
money. Customers is the next group in the map, and an unentitled workspace must
be refused by the API itself, not by a hidden sidebar entry.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.customers.routers import customers as customers_routes


def _gate():
    for dependency in customers_routes.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_customers_gate":
            return dependency.dependency
    raise AssertionError("the customers router is mounted without an application gate")


async def test_the_customers_router_declares_its_gate() -> None:
    assert _gate() is customers_routes._customers_gate


async def test_a_workspace_without_the_product_is_refused(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="customer.engagement",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active", "customer.engagement": "installed"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_workspace_with_the_product_gets_through(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="customer.engagement",
            entitled_applications=frozenset({"retail.core", "customer.engagement"}),
            installation_states={"retail.core": "active", "customer.engagement": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
