"""The gate a route actually calls, judged without a database.

`workspace_gate` is the function seven routers depend on, so the enforcement is
pinned here with a stub context: the facts are handed in, and what matters is
whether a request is let through, refused, and for which reason.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace

import pytest

from app.core.errors import PermissionDeniedError
from app.platform.applications import dependencies
from app.platform.applications.access import AccessFacts

KEY = "apparel.purchasing"


class _Ctx:
    def __init__(self, states: dict[str, str], entitled: set[str] | None = None) -> None:
        self.session = object()
        self.tenant_id = uuid.uuid4()
        self.workspace_id = uuid.uuid4()
        self._facts = AccessFacts(
            application_key=KEY,
            entitled_applications=frozenset(entitled or set()),
            installation_states=states,
        )


@pytest.fixture()
def facts_from_ctx(monkeypatch):
    """Answer `gather_facts` from the stub context instead of the database."""

    def _install(ctx: _Ctx) -> None:
        async def _fake(session, *, tenant_id, workspace_id, application_key):  # noqa: ANN001
            return ctx._facts

        monkeypatch.setattr(dependencies, "gather_facts", _fake)

    return _install


def _gate(ctx: _Ctx):
    return asyncio.run(dependencies.workspace_gate(KEY, ctx))


def test_an_unpaid_workspace_is_refused_with_403(facts_from_ctx) -> None:
    """The whole point: a workspace with installations but no entitlement is denied."""
    ctx = _Ctx(states={"apparel": "active"}, entitled=set())
    facts_from_ctx(ctx)
    with pytest.raises(PermissionDeniedError):
        _gate(ctx)


def test_a_dependency_that_is_not_installed_refuses_the_application(facts_from_ctx) -> None:
    """A paid product whose base is missing is still refused, and says which base."""
    ctx = _Ctx(states={KEY: "active"}, entitled={KEY, "apparel"})
    facts_from_ctx(ctx)
    with pytest.raises(PermissionDeniedError, match="dependency_inactive"):
        _gate(ctx)


def test_a_paid_but_uninstalled_workspace_is_refused(facts_from_ctx) -> None:
    ctx = _Ctx(states={"apparel": "active"}, entitled={KEY})
    facts_from_ctx(ctx)
    with pytest.raises(PermissionDeniedError):
        _gate(ctx)


def test_an_installed_but_unfinished_setup_is_refused(facts_from_ctx) -> None:
    ctx = _Ctx(states={KEY: "setup_required"}, entitled={KEY})
    facts_from_ctx(ctx)
    with pytest.raises(PermissionDeniedError):
        _gate(ctx)


def test_an_entitled_and_active_application_passes(facts_from_ctx) -> None:
    # retail.purchasing sits on top of retail.core, so both have to be on.
    ctx = _Ctx(states={KEY: "active", "apparel": "active"}, entitled={KEY, "apparel"})
    facts_from_ctx(ctx)
    result = _gate(ctx)
    assert result.allowed is True
    assert result.reason == "allowed"


def test_a_workspace_with_no_installations_at_all_is_refused(facts_from_ctx, monkeypatch) -> None:
    """No installation row means no licence.

    This used to pass as "the gate cannot speak for it", which is how a
    workspace could run an application it never installed. It refuses now, and
    the refusal is a 403 before any handler runs.
    """
    ctx = _Ctx(states={}, entitled=set())
    facts_from_ctx(ctx)
    # The suite turns the staged-rollout hatch on for its fixture workspaces
    # (tests/conftest.py); this test is about the production default, so it
    # pins the hatch shut.
    monkeypatch.setattr(dependencies.get_settings(), "application_gate_allow_unconfigured", False)
    with pytest.raises(PermissionDeniedError, match="workspace_not_configured"):
        _gate(ctx)


def test_a_route_without_a_facts_provider_refuses_to_run() -> None:
    dependency = dependencies.require_application(KEY)
    with pytest.raises(RuntimeError, match="no facts provider"):
        dependency()


def test_the_refusal_is_logged_with_the_reason(facts_from_ctx, caplog, monkeypatch) -> None:
    """A workspace refused for having no installation must leave a trace."""
    ctx = _Ctx(states={}, entitled=set())
    facts_from_ctx(ctx)
    monkeypatch.setattr(dependencies.get_settings(), "application_gate_allow_unconfigured", False)
    with caplog.at_level("WARNING", logger="app.platform.applications.dependencies"):
        with pytest.raises(PermissionDeniedError):
            _gate(ctx)
    assert any("no installations (refused)" in r.getMessage() for r in caplog.records), (
        "the refusal went unlogged"
    )


def test_a_real_decision_is_not_logged_as_a_bypass(facts_from_ctx, caplog) -> None:
    ctx = _Ctx(states={KEY: "active", "apparel": "active"}, entitled={KEY, "apparel"})
    facts_from_ctx(ctx)
    with caplog.at_level("WARNING", logger="app.platform.applications.dependencies"):
        _gate(ctx)
    assert not any("no installations" in record.message for record in caplog.records)


async def test_install_route_only_touches_the_workspace_in_the_context(monkeypatch) -> None:
    """The workspace id must come from the resolved context, never the request."""
    from app.platform.applications import router as router_module

    seen: dict[str, object] = {}

    async def fake_install(session, *, tenant_id, workspace_id):  # noqa: ANN001
        seen["workspace_id"] = workspace_id
        seen["tenant_id"] = tenant_id
        return ["apparel"]

    monkeypatch.setattr(router_module, "install_entitled", fake_install)
    ctx = _Ctx(states={}, entitled=set())
    result = await router_module.install_applications(ctx)
    assert seen["workspace_id"] == ctx.workspace_id
    assert seen["tenant_id"] == ctx.tenant_id
    assert result["installed"] == ["apparel"]


async def test_install_route_refuses_a_context_without_a_workspace(monkeypatch) -> None:
    from fastapi import HTTPException

    from app.platform.applications import router as router_module

    ctx = _Ctx(states={}, entitled=set())
    ctx.workspace_id = None

    async def no_default(session, *, tenant_id):
        return None

    # The route falls back to the account's default branch, because a single-branch shop never
    # sends an X-Workspace-Id. This account has no branch at all, so the fallback finds nothing
    # and the route must still refuse with 409 instead of installing into the void.
    monkeypatch.setattr(router_module, "default_workspace", no_default)
    with pytest.raises(HTTPException) as raised:
        await router_module.install_applications(ctx)
    assert raised.value.status_code == 409


def test_a_signup_that_was_never_sold_anything_is_let_through(facts_from_ctx) -> None:
    """A workspace with no installations and no subscription is a new shop.

    Refusing it deadlocked every signup: the setup screens that would install the
    application are gated too, so the shop could never reach the screen that fixes
    it. "Never sold anything" and "sold something else" are different facts, and
    only the second one is a licence problem.
    """
    ctx = _Ctx(states={}, entitled=set())
    ctx._facts = replace(ctx._facts, has_live_subscription=False)
    facts_from_ctx(ctx)
    result = _gate(ctx)
    assert result.allowed is True
    assert result.reason == "workspace_not_licensed_yet"


def test_a_subscribed_workspace_with_no_installation_is_still_refused(
    facts_from_ctx, monkeypatch
) -> None:
    """The same empty workspace, but something WAS sold: that is the licence refusal."""
    ctx = _Ctx(states={}, entitled=set())
    ctx._facts = replace(ctx._facts, has_live_subscription=True)
    facts_from_ctx(ctx)
    monkeypatch.setattr(dependencies.get_settings(), "application_gate_allow_unconfigured", False)
    with pytest.raises(PermissionDeniedError, match="workspace_not_configured"):
        _gate(ctx)
