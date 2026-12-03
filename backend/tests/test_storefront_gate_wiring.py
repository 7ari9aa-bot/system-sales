"""The storefront bridges answer to the product they belong to.

Both bridges authenticate with a per-account key (``X-WP-Key``) and nothing else: no
user, no workspace. They served whichever account the key named, so an account that
never bought the core product could read a catalogue and place real orders, reserve
stock and fire outbox events straight through the API.

The account is what the key identifies, so the gate asks entitlement at account level.
Installations are not read: a key names no workspace to read them from.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.applications.dependencies import tenant_gate
from app.modules.applications.routing import application_for_group
from app.modules.catalog import website_platform as catalog_bridge
from app.modules.orders import website_orders as orders_bridge


def _gate(router):
    for dependency in router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_storefront_gate":
            return dependency.dependency
    raise AssertionError("a storefront bridge is mounted without an application gate")


def test_both_bridges_declare_their_gate() -> None:
    assert _gate(catalog_bridge.router) is catalog_bridge._storefront_gate
    assert _gate(orders_bridge.router) is orders_bridge._storefront_gate


def test_the_storefront_is_sold_as_part_of_the_core_product() -> None:
    assert application_for_group("website-platform") == "retail.core"


async def test_an_account_that_bought_nothing_is_refused(monkeypatch) -> None:
    seen: dict[str, object] = {}

    async def _gather(_session, **kwargs):
        seen.update(kwargs)
        return AccessFacts(application_key="retail.core", entitled_applications=frozenset())

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    with pytest.raises(PermissionDeniedError):
        await tenant_gate(object(), tenant_id=uuid.uuid4(), application_key="retail.core")
    assert seen["workspace_id"] is None, "the account key must not be read as a workspace"


async def test_an_account_that_bought_the_core_product_keeps_its_storefront(monkeypatch) -> None:
    async def _gather(_session, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    result = await tenant_gate(object(), tenant_id=uuid.uuid4(), application_key="retail.core")
    assert result.allowed
