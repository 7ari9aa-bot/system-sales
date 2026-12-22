"""Customer accounts answer to the base shop: credit and deposits are counter money.

Opening a credit line, taking a deposit or reversing a ledger entry changes what the shop is
owed. Every route was served to every workspace, so a workspace outside the base product could
do it through the API while the counter screens stayed closed.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.core.errors import PermissionDeniedError
from app.modules.applications import dependencies
from app.modules.applications.access import AccessFacts
from app.modules.customer_accounts import router as accounts_router


def _gate():
    for dependency in accounts_router.router.dependencies:
        if getattr(dependency.dependency, "__name__", "") == "_accounts_gate":
            return dependency.dependency
    raise AssertionError("the customer-accounts router is mounted without an application gate")


def test_the_accounts_router_declares_its_gate() -> None:
    assert _gate() is accounts_router._accounts_gate


async def test_a_workspace_outside_the_base_shop_cannot_open_credit(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.purchasing"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    with pytest.raises(PermissionDeniedError):
        await _gate()(ctx)


async def test_a_shop_keeps_its_customer_accounts(monkeypatch) -> None:
    async def _gather(*_args, **_kwargs):
        return AccessFacts(
            application_key="retail.core",
            entitled_applications=frozenset({"retail.core"}),
            installation_states={"retail.core": "active"},
        )

    monkeypatch.setattr(dependencies, "gather_facts", _gather)
    ctx = SimpleNamespace(session=object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4())
    await _gate()(ctx)


def test_the_accounts_group_is_sold_by_the_base_shop() -> None:
    from app.modules.applications.manifests import REGISTRY

    sellers = [key for key, m in REGISTRY.items() if "customer-accounts" in m.api_groups]
    assert sellers == ["retail.core"]
