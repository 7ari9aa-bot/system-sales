"""Brand Marketing vertical gate.

HAMED's rollout boundary: Brand Marketing is apparel-only for now.
The environment flag may be ``shadow`` for the whole deployment, but a
non-apparel tenant must not see the sidebar entry (frontend) or reach
the API / assistant surface (here). The canonical app vertical is the
tenant-scoped ``business.vertical`` setting — the same value
``apps_for_user`` returns to the frontend as ``activeApp.vertical``.
Missing/unknown verticals fail closed.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings_read import resolve_setting

APPAREL_VERTICAL = "apparel"
VERTICAL_SETTING_KEY = "business.vertical"


async def tenant_vertical(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    value = await resolve_setting(session, tenant_id, VERTICAL_SETTING_KEY)
    return str(value or "").strip().lower()


async def is_brand_marketing_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
    return await tenant_vertical(session, tenant_id) == APPAREL_VERTICAL
