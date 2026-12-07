"""Settings Phase 5, G7 — the Publish bar needs to read what is live.

The runtime executes the PUBLISHED version, not the live row, so the page must
be able to show published-vs-draft state: which version is live, when it was
published, and what the saved row changed since. There is a publish endpoint
(POST /ai/agents/{id}/publish) but no read endpoint for the versions it
mints — the page could only remember the version number its own publish call
returned, which is lost on reload and says nothing about what changed.

Failing-first: ``list_agent_versions`` does not exist on the router yet, so
the import in the tests below fails until the route lands.
"""

from __future__ import annotations

import uuid

import pytest

from app.modules.ai.models import Agent
from app.modules.ai.versions import AIAgentVersionService

pytestmark = pytest.mark.usefixtures("db")


def _agent_row(tenant_id, **overrides):
    values = {
        "tenant_id": tenant_id,
        "kind": "sales_intelligence",
        "name": "Sales Intelligence Agent",
        "personality": {"tone_preset": "friendly", "warmth": "more"},
        "voice_id": "marin",
        "voice_settings": {"speed": "slow"},
        "autonomy": {"refund": "confirm"},
        "memory_auto_save": True,
        "handoff_rules": "",
        "channels": ["whatsapp"],
    }
    values.update(overrides)
    return Agent(**values)


def test_versions_route_is_registered():
    """The page reads GET /ai/agents/{id}/versions (settings:read)."""
    from app.modules.ai.routers.agents import router as agents_router

    paths = {
        (route.path, method)
        for route in agents_router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("/ai/agents/{agent_id}/versions", "GET") in paths


async def test_list_versions_returns_published_newest_first(db, tenant_ctx) -> None:
    """Two publishes with a change between them read back as v2 then v1."""
    from app.modules.ai.routers.agents import list_agent_versions

    agent = _agent_row(tenant_ctx.tenant_id)
    db.add(agent)
    await db.flush()

    first = await AIAgentVersionService.publish(db, tenant_ctx.tenant_id, agent.id)
    agent.voice_id = "pearl"
    await db.flush()
    second = await AIAgentVersionService.publish(db, tenant_ctx.tenant_id, agent.id)

    rows = await list_agent_versions(agent.id, tenant_ctx)
    assert [r.version for r in rows] == [second.version, first.version]
    assert rows[0].voice_id == "pearl"
    assert rows[0].status == "published"
    assert rows[0].published_at is not None
    assert rows[1].voice_id == "marin"


async def test_list_versions_empty_before_any_publish(db, tenant_ctx) -> None:
    """An agent that was never published has no versions, not an error."""
    from app.modules.ai.routers.agents import list_agent_versions

    agent = _agent_row(tenant_ctx.tenant_id)
    db.add(agent)
    await db.flush()

    assert await list_agent_versions(agent.id, tenant_ctx) == []


async def test_list_versions_unknown_agent_is_404(db, tenant_ctx) -> None:
    """A missing agent is a 404, not an empty list — the caller must know."""
    from app.core.errors import NotFoundError
    from app.modules.ai.routers.agents import list_agent_versions

    with pytest.raises(NotFoundError):
        await list_agent_versions(uuid.uuid4(), tenant_ctx)


async def test_list_versions_other_tenant_agent_is_404(db, tenant_ctx, make_tenant) -> None:
    """Tenant isolation: another tenant's agent reads as missing."""
    from app.core.db import bind_tenant
    from app.core.errors import NotFoundError
    from app.modules.ai.routers.agents import list_agent_versions

    other = await make_tenant()
    # The session is bound to tenant_ctx's tenant: rebind before writing the
    # other tenant's row, then rebind back before reading as tenant_ctx.
    await bind_tenant(db, other.id)
    agent = _agent_row(other.id)
    db.add(agent)
    await db.flush()
    await bind_tenant(db, tenant_ctx.tenant_id)

    with pytest.raises(NotFoundError):
        await list_agent_versions(agent.id, tenant_ctx)
