"""Read the organization-level settings that the UI and reports need.

These three keys (default_language, brand_color, fiscal_year_start_month) are
set in the settings registry but read here — outside the settings module — so
they count as enforced (``ENFORCED_KEYS``) and a change to the key actually
reaches the system, not just a row in the database.

* ``default_language`` drives the UI language the frontend opens in and the
  locale marketing copy is drafted in (``marketing_locale``).
* ``brand_color`` is the hex the frontend uses as its CSS accent.
* ``fiscal_year_start_month`` is the month (1-12) reports treat as the start
  of the financial year.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

_ORG_KEYS = (
    "organization.default_language",
    "organization.brand_color",
    "organization.fiscal_year_start_month",
)


async def organization_config(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    """The tenant's organization settings, resolved via direct SQL.

    Direct SQL avoids a cyclic import (core → settings → ... → core).
    Returns final values with sensible defaults.

    Inheritance is workspace -> store (settings-system Phase 2, G1): a
    value set on the tenant's workspace (``workspace_settings``) wins over
    the tenant's own row, which wins over the default. A workspace that
    set nothing leaves the tenant's answer untouched.
    """
    # IN with an expanding bind, not ANY(:keys): the marketing chat's unit
    # fixtures run this read on sqlite, where ANY does not exist and a UUID
    # bind is unsupported, so the id compares as text there.
    dialect = session.bind.dialect.name if session.bind is not None else ""
    id_expr = ":t" if dialect == "sqlite" else "CAST(:t AS uuid)"
    try:
        # Savepoint: a failed read must not roll back work the caller
        # already flushed in this transaction (the merchant's message).
        async with session.begin_nested():
            return await _organization_config(session, tenant_id, id_expr)
    except Exception:
        if dialect != "sqlite":
            raise
        # Marketing unit fixtures run on sqlite without the settings tables;
        # the defaults are the honest answer there. On Postgres a missing
        # table is a real failure and propagates above.
        return {
            "default_language": "ar",
            "brand_color": "#4F46E5",
            "fiscal_year_start_month": 1,
        }


async def _organization_config(
    session: AsyncSession, tenant_id: uuid.UUID, id_expr: str
) -> dict[str, Any]:
    ws_rows = (
        await session.execute(
            text(
                "SELECT ws.key, ws.value->'v' FROM workspace_settings ws "
                "JOIN tenants t ON t.workspace_id = ws.workspace_id "
                f"WHERE t.id = {id_expr} AND ws.key IN :keys"
            ).bindparams(bindparam("keys", expanding=True)),
            {"t": str(tenant_id), "keys": list(_ORG_KEYS)},
        )
    ).all()
    rows = (
        await session.execute(
            text(
                "SELECT key, value->'v' FROM tenant_settings "
                f"WHERE tenant_id = {id_expr} AND key IN :keys AND scope = 'tenant'"
            ).bindparams(bindparam("keys", expanding=True)),
            {"t": str(tenant_id), "keys": list(_ORG_KEYS)},
        )
    ).all()
    # Workspace first: a workspace row replaces the tenant row for that key.
    merged: dict[str, Any] = {key: value for key, value in rows}
    for key, value in ws_rows:
        merged[key] = value
    values: dict[str, Any] = {
        "default_language": "ar",
        "brand_color": "#4F46E5",
        "fiscal_year_start_month": 1,
    }
    for key, value in merged.items():
        # sqlite's -> returns JSON text ('"en"'); Postgres jsonb returns the
        # decoded value. Normalise so both read the same.
        if isinstance(value, str) and value[:1] in ('"', "[", "{"):
            try:
                value = json.loads(value)
            except ValueError:
                pass
        if key == "organization.default_language" and isinstance(value, str):
            values["default_language"] = value
        elif key == "organization.brand_color" and isinstance(value, str):
            values["brand_color"] = value
        elif (
            key == "organization.fiscal_year_start_month"
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        ):
            values["fiscal_year_start_month"] = max(1, min(12, int(value)))
    return values


# The registry only allows ar/en. Arabic keeps the Egyptian locale marketing
# has always drafted in; English carries no invented region. Anything else
# stored (legacy rows predate the enum) falls back to the Arabic default
# rather than drafting in a locale nobody chose.
_MARKETING_LOCALES = {"ar": "ar-EG", "en": "en"}


async def marketing_locale(session: AsyncSession, tenant_id: uuid.UUID) -> str:
    """The locale marketing copy is drafted in: the org's default language."""
    config = await organization_config(session, tenant_id)
    return _MARKETING_LOCALES.get(str(config.get("default_language") or ""), "ar-EG")
