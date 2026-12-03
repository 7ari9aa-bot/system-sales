"""The sales records answer to the product that sells them.

Orders, payments, deposits and shipments are what ``retail.core`` is bought for: they are
the record of a shop selling. The group answered without asking, so a workspace whose
subscription does not include the core product could read and write its sales through the
API while the sidebar hid the screens.

The gate is declared where the shared orders router is created, because every orders
sub-router decorates that same object. The public storefront router is a different object
on purpose: a shopper has no workspace context.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.orders.routers import _deps as orders_deps


def _gate():
    for dependency in orders_deps.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_sales_gate":
            return dependency.dependency
    raise AssertionError("the orders router is mounted without an application gate")


def test_the_orders_router_declares_its_gate() -> None:
    assert _gate() is orders_deps._sales_gate


def test_the_storefront_router_is_not_on_the_gated_object() -> None:
    # A shopper placing an order has no workspace to check; if the public router ever
    # became the workspace-gated one, checkout would start answering 403 to customers.
    # It carries its own gate instead (8df9067): the storefront key names an ACCOUNT,
    # so entitlement is judged for the account and no workspace is ever asked for.
    from app.modules.orders import website_orders

    assert website_orders.router is not orders_deps.router
    gates = [d.dependency for d in website_orders.router.dependencies]
    assert gates == [website_orders._storefront_gate], (
        "the storefront router must answer to the account-level gate and nothing else"
    )
    assert orders_deps._sales_gate not in gates


async def test_a_workspace_without_retail_core_cannot_read_its_sales(monkeypatch) -> None:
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


async def test_a_workspace_with_retail_core_keeps_selling(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)
