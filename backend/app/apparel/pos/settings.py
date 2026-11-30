"""Apparel POS Settings Service & Handler."""

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.apparel.pos.schemas import ApparelPosSettings

POS_SETTINGS_KEY = "apparel:pos:settings"


async def get_pos_settings(session: AsyncSession, tenant_id: str) -> ApparelPosSettings:
    """Retrieve POS settings for the current apparel store or return defaults."""
    query = text("""
        SELECT value FROM tenant_settings
        WHERE tenant_id = :tenant_id AND key = :key AND scope = 'tenant' AND scope_id IS NULL
        LIMIT 1;
    """)
    res = await session.execute(query, {"tenant_id": tenant_id, "key": POS_SETTINGS_KEY})
    row = res.fetchone()
    if row and row[0]:
        try:
            raw_val = row[0]
            if isinstance(raw_val, dict):
                val = raw_val.get("v", raw_val)
            else:
                val = json.loads(raw_val).get("v")
            if isinstance(val, dict):
                return ApparelPosSettings(**val)
        except Exception:
            pass
    return ApparelPosSettings()


async def save_pos_settings(
    session: AsyncSession,
    tenant_id: str,
    settings: ApparelPosSettings,
) -> ApparelPosSettings:
    """Save or update POS settings in tenant_settings."""
    val_payload = json.dumps({"v": settings.model_dump()})

    check_query = text("""
        SELECT id FROM tenant_settings
        WHERE tenant_id = :tenant_id AND key = :key AND scope = 'tenant' AND scope_id IS NULL
        LIMIT 1;
    """)
    res = await session.execute(check_query, {"tenant_id": tenant_id, "key": POS_SETTINGS_KEY})
    existing = res.fetchone()

    if existing:
        update_query = text("""
            UPDATE tenant_settings
            SET value = :val::jsonb, updated_at = now()
            WHERE id = :id;
        """)
        await session.execute(update_query, {"id": existing[0], "val": val_payload})
    else:
        insert_query = text("""
            INSERT INTO tenant_settings (
                id, tenant_id, key, scope, scope_id, value, created_at, updated_at
            )
            VALUES (gen_random_uuid(), :tenant_id, :key, 'tenant', NULL, :val::jsonb, now(), now());
        """)
        await session.execute(
            insert_query,
            {"tenant_id": tenant_id, "key": POS_SETTINGS_KEY, "val": val_payload},
        )

    await session.flush()
    return settings
