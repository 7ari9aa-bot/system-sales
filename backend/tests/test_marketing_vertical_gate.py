"""Brand Marketing apparel-only gate (HAMED rollout boundary).

Shadow/on is deployment-wide; the tenant vertical is the allowlist.
Non-apparel and missing verticals fail closed with the same 404 as
flag-off, in the workspace/screens/media routers and in the main
assistant's marketing tool handler.
"""

from __future__ import annotations

import types
import uuid

import pytest
from fastapi import HTTPException

from app.modules.marketing import vertical_gate


def _ctx():
    return types.SimpleNamespace(session=object(), tenant_id=uuid.uuid4())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vertical", "allowed"),
    [
        ("apparel", True),
        (" Apparel ", True),
        ("pharmacy", False),
        ("restaurant", False),
        ("general", False),
        (None, False),
        ("", False),
    ],
)
async def test_vertical_gate_fails_closed(monkeypatch, vertical, allowed):
    async def fake_resolve(session, tenant_id, workspace_id=None):
        return vertical.strip().lower() if isinstance(vertical, str) and vertical.strip() else None

    monkeypatch.setattr(vertical_gate, "resolve_tenant_vertical", fake_resolve)
    assert await vertical_gate.is_brand_marketing_tenant(object(), uuid.uuid4()) is allowed


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["shadow", "on"])
async def test_workspace_surface_404_for_non_apparel(monkeypatch, mode):
    from app.modules.marketing.routers import workspace as ws

    async def not_apparel(session, tenant_id, workspace_id=None):
        return False

    monkeypatch.setattr(ws, "workspace_mode", lambda: mode)
    monkeypatch.setattr(ws, "is_brand_marketing_tenant", not_apparel)
    with pytest.raises(HTTPException) as caught:
        await ws._require_surface(_ctx())
    assert caught.value.status_code == 404


@pytest.mark.asyncio
async def test_workspace_surface_open_for_apparel_shadow(monkeypatch):
    from app.modules.marketing.routers import workspace as ws

    async def apparel(session, tenant_id, workspace_id=None):
        return True

    monkeypatch.setattr(ws, "workspace_mode", lambda: "shadow")
    monkeypatch.setattr(ws, "is_brand_marketing_tenant", apparel)
    assert await ws._require_surface(_ctx()) == "shadow"


@pytest.mark.asyncio
async def test_assistant_tool_refuses_non_apparel(monkeypatch):
    from app.core import verticals
    from app.modules.ai.agents.sales_intelligence import marketing_tools as tool

    async def fake_resolve(session, tenant_id, workspace_id=None):
        return "pharmacy"

    monkeypatch.setattr(verticals, "resolve_tenant_vertical", fake_resolve)
    monkeypatch.setattr(tool, "_EXECUTOR", object())
    result = await tool._call_control(
        object(), uuid.uuid4(), action="view_status", target_ref=None, detail={}
    )
    assert result["executed"] is False
    assert result["status"] == "unavailable"


def test_vertical_from_sources_legacy_application_key():
    """No setting, no sector: the tenant row's application_key answers."""
    from app.core.verticals import vertical_from_sources

    assert vertical_from_sources(application_key="apparel") == "apparel"
    assert vertical_from_sources(application_key="general") == "general"
    assert vertical_from_sources(application_key="pharmacy") == "pharmacy"
    # An explicit setting always wins over the legacy column, so a shop
    # that changed trade is never pulled back to apparel.
    assert vertical_from_sources(setting="pharmacy", application_key="apparel") == "pharmacy"
    assert vertical_from_sources(setting="general", application_key="apparel") == "general"
    # Sector outranks the column; unknown words fail closed.
    assert vertical_from_sources(sector="retail", application_key="apparel") == "general"
    assert vertical_from_sources(sector="apparel") == "apparel"
    assert vertical_from_sources(application_key="nope") is None
    assert vertical_from_sources() is None


def test_enterprise_plan_inclusion_needs_installation():
    """Plan inclusion alone does not open growth.marketing.

    A workspace with any installation row is provisioned, and the gate
    refuses an entitled-but-not-installed application; with the
    installation (and its retail.core dependency) active, the same
    enterprise entitlement opens. This is why fe2026121401 installs
    what the plan already includes for apparel tenants.
    """
    from app.modules.applications.access import AccessFacts, decide_access

    entitled = frozenset({"retail.core", "growth.marketing"})
    missing = decide_access(
        AccessFacts(
            application_key="growth.marketing",
            entitled_applications=entitled,
            installation_states={"ai.business_intelligence": "active"},
        )
    )
    assert not missing.allowed and missing.reason == "not_installed"
    installed = decide_access(
        AccessFacts(
            application_key="growth.marketing",
            entitled_applications=entitled,
            installation_states={"retail.core": "active", "growth.marketing": "active"},
        )
    )
    assert installed.allowed


async def test_legacy_apparel_tenant_without_setting_opens(db, tenant_ctx):
    """The live Ybsbys43 shape: application_key='apparel', no setting row.

    tenant_ctx's tenant is born with the column default and no
    business.vertical/sector rows — exactly the legacy tenant that
    resolved to general and lost Brand Marketing.
    """
    from app.core.verticals import resolve_tenant_vertical
    from app.modules.identity.service import AuthService

    assert await resolve_tenant_vertical(db, tenant_ctx.tenant_id) == "apparel"
    assert await vertical_gate.is_brand_marketing_tenant(db, tenant_ctx.tenant_id)
    apps = await AuthService.apps_for_user(db, user_id=tenant_ctx.user.id)
    assert [a["vertical"] for a in apps] == ["apparel"]


async def test_non_apparel_legacy_tenant_stays_hidden(db, tenant_ctx):
    import sqlalchemy as sa

    from app.core.db import bind_tenant

    await bind_tenant(db, tenant_ctx.tenant_id)
    await db.execute(
        sa.text("UPDATE tenants SET application_key = 'general' WHERE id = :tid"),
        {"tid": tenant_ctx.tenant_id},
    )
    await db.flush()
    assert not await vertical_gate.is_brand_marketing_tenant(db, tenant_ctx.tenant_id)
    # An explicit non-apparel setting outranks even an apparel column.
    await db.execute(
        sa.text("UPDATE tenants SET application_key = 'apparel' WHERE id = :tid"),
        {"tid": tenant_ctx.tenant_id},
    )
    await db.execute(
        sa.text(
            "INSERT INTO tenant_settings (id, tenant_id, key, scope, scope_id, value) "
            "VALUES (:id, :tid, 'business.vertical', 'tenant', NULL, "
            "CAST(:v AS jsonb))"
        ),
        {"id": uuid.uuid4(), "tid": tenant_ctx.tenant_id, "v": '{"v": "pharmacy"}'},
    )
    await db.flush()
    assert not await vertical_gate.is_brand_marketing_tenant(db, tenant_ctx.tenant_id)
