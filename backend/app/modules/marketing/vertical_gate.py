"""Brand Marketing vertical gate.

HAMED's rollout boundary: Brand Marketing is apparel-only for now.
The environment flag may be ``shadow`` for the whole deployment, but a
non-apparel tenant must not see the sidebar entry (frontend) or reach
the API / assistant surface (here). The vertical comes from the one
resolver (``app.core.verticals.resolve_tenant_vertical``) — the same
answer ``apps_for_user`` returns to the frontend as
``activeApp.vertical``: workspace/tenant ``business.vertical`` first,
then ``business.sector``, then the legacy tenant row's
``application_key``. A legacy apparel tenant with no setting row is
apparel; unknown/missing verticals fail closed.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.verticals import resolve_tenant_vertical

APPAREL_VERTICAL = "apparel"
VERTICAL_SETTING_KEY = "business.vertical"


async def tenant_vertical(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
) -> str:
    return await resolve_tenant_vertical(session, tenant_id, workspace_id) or ""


async def is_brand_marketing_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
) -> bool:
    return await tenant_vertical(session, tenant_id, workspace_id) == APPAREL_VERTICAL
