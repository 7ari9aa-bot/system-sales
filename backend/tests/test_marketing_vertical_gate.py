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
    async def fake_resolve(session, tenant_id, key):
        assert key == "business.vertical"
        return vertical

    monkeypatch.setattr(vertical_gate, "resolve_setting", fake_resolve)
    assert await vertical_gate.is_brand_marketing_tenant(object(), uuid.uuid4()) is allowed


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["shadow", "on"])
async def test_workspace_surface_404_for_non_apparel(monkeypatch, mode):
    from app.modules.marketing.routers import workspace as ws

    async def not_apparel(session, tenant_id):
        return False

    monkeypatch.setattr(ws, "workspace_mode", lambda: mode)
    monkeypatch.setattr(ws, "is_brand_marketing_tenant", not_apparel)
    with pytest.raises(HTTPException) as caught:
        await ws._require_surface(_ctx())
    assert caught.value.status_code == 404


@pytest.mark.asyncio
async def test_workspace_surface_open_for_apparel_shadow(monkeypatch):
    from app.modules.marketing.routers import workspace as ws

    async def apparel(session, tenant_id):
        return True

    monkeypatch.setattr(ws, "workspace_mode", lambda: "shadow")
    monkeypatch.setattr(ws, "is_brand_marketing_tenant", apparel)
    assert await ws._require_surface(_ctx()) == "shadow"


@pytest.mark.asyncio
async def test_assistant_tool_refuses_non_apparel(monkeypatch):
    from app.core import settings_read
    from app.modules.ai.agents.sales_intelligence import marketing_tools as tool

    async def fake_resolve(session, tenant_id, key):
        assert key == "business.vertical"
        return "pharmacy"

    monkeypatch.setattr(settings_read, "resolve_setting", fake_resolve)
    monkeypatch.setattr(tool, "_EXECUTOR", object())
    result = await tool._call_control(
        object(), uuid.uuid4(), action="view_status", target_ref=None, detail={}
    )
    assert result["executed"] is False
    assert result["status"] == "unavailable"
