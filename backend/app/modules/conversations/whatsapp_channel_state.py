"""Per-tenant WhatsApp commerce/Flows state, stored on the channel's Integration row.

No new table: the facts belong to the connected number, exactly like `waba_id` and the
registration PIN already do. Plain facts (catalog id, last sync, recorded Flow screens, the
public key) live in `config.whatsapp_commerce` / `config.whatsapp_flows`; the one secret — the
Flows RSA private key — lives in the envelope-encrypted credentials dict beside the access
token, so it inherits the same at-rest protection and audit path.

Reads/writes are raw SQL against `integrations` (the ProductCardService pattern): this module
must not grow a conversations -> platform import edge for one row.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.secrets import decrypt_credentials_dict, encrypt_credentials_dict

FLOW_PRIVATE_KEY = "flow_private_key_pem"


async def _row(session: AsyncSession, tenant_id: uuid.UUID) -> tuple[dict, dict] | None:
    row = (
        await session.execute(
            text(
                "SELECT config, credentials FROM integrations "
                "WHERE tenant_id = :t AND provider = 'whatsapp' AND kind = 'channel'"
            ),
            {"t": tenant_id},
        )
    ).first()
    if row is None:
        return None
    config = row[0] if isinstance(row[0], dict) else {}
    credentials = row[1] if isinstance(row[1], dict) else {}
    return dict(config), dict(credentials)


async def channel_state(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """Everything the Flows/catalog screens need to tell the truth about readiness."""
    found = await _row(session, tenant_id)
    config = found[0] if found else {}
    commerce = config.get("whatsapp_commerce") or {}
    flows = config.get("whatsapp_flows") or {}
    connection = config.get("_connection") or {}
    granted = connection.get("granted_scopes")
    return {
        "connected": found is not None,
        "catalog_id": commerce.get("catalog_id") or None,
        "shop_url": commerce.get("shop_url") or None,
        "last_sync": commerce.get("last_sync"),
        "granted_scopes": granted if isinstance(granted, list) else None,
        "flow_key_uploaded_at": flows.get("key_uploaded_at"),
        "flow_public_key": flows.get("public_key_pem"),
        "recorded_flows": flows.get("recorded") or {},
        "endpoint_uri": endpoint_uri(tenant_id),
        "payments_enabled": bool((config.get("whatsapp_payments") or {}).get("enabled")),
    }


def endpoint_uri(tenant_id: uuid.UUID) -> str | None:
    """This tenant's data-exchange URL, or None when the public base is not configured."""
    base = (get_settings().api_public_base_url or "").strip().rstrip("/")
    if not base:
        return None
    return f"{base}/api/v1/whatsapp/flows/endpoint/{tenant_id}"


async def _save(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    config: dict | None = None,
    credentials: dict | None = None,
) -> None:
    await session.execute(
        text(
            "UPDATE integrations SET "
            "config = COALESCE(CAST(:config AS jsonb), config), "
            "credentials = COALESCE(CAST(:credentials AS jsonb), credentials), "
            "updated_at = now() "
            "WHERE tenant_id = :t AND provider = 'whatsapp' AND kind = 'channel'"
        ),
        {
            "t": tenant_id,
            "config": json.dumps(config) if config is not None else None,
            "credentials": json.dumps(credentials) if credentials is not None else None,
        },
    )


async def save_commerce(session: AsyncSession, tenant_id: uuid.UUID, **fields) -> dict:
    found = await _row(session, tenant_id)
    if found is None:
        return {}
    config, _ = found
    commerce = dict(config.get("whatsapp_commerce") or {})
    commerce.update(fields)  # explicit None clears a field (catalog id, shop url)
    config["whatsapp_commerce"] = commerce
    await _save(session, tenant_id, config=config)
    return commerce


async def record_flow(
    session: AsyncSession, tenant_id: uuid.UUID, flow_id: str, record: dict
) -> None:
    """Remember a Flow's screens/endpoint-ness: the endpoint routes by this record."""
    found = await _row(session, tenant_id)
    if found is None:
        return
    config, _ = found
    flows = dict(config.get("whatsapp_flows") or {})
    recorded = dict(flows.get("recorded") or {})
    recorded[str(flow_id)] = {**(recorded.get(str(flow_id)) or {}), **record}
    flows["recorded"] = recorded
    config["whatsapp_flows"] = flows
    await _save(session, tenant_id, config=config)


async def store_flow_keypair(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    private_pem: str,
    public_pem: str,
    uploaded_at: str,
) -> None:
    """Private key into encrypted credentials FIRST, public facts into config.

    Order matters if the process dies between the two writes: a stored private key whose
    public half Meta never got is recoverable (re-upload); the reverse would leave Meta
    encrypting to a key nobody can decrypt with.
    """
    found = await _row(session, tenant_id)
    if found is None:
        return
    config, credentials = found
    credentials[FLOW_PRIVATE_KEY] = encrypt_credentials_dict({FLOW_PRIVATE_KEY: private_pem})[
        FLOW_PRIVATE_KEY
    ]
    await _save(session, tenant_id, credentials=credentials)
    flows = dict(config.get("whatsapp_flows") or {})
    flows["public_key_pem"] = public_pem
    flows["key_uploaded_at"] = uploaded_at
    config["whatsapp_flows"] = flows
    await _save(session, tenant_id, config=config)


async def flow_private_key(session: AsyncSession, tenant_id: uuid.UUID) -> str | None:
    found = await _row(session, tenant_id)
    if found is None:
        return None
    _, credentials = found
    if FLOW_PRIVATE_KEY not in credentials:
        return None
    decrypted = decrypt_credentials_dict({FLOW_PRIVATE_KEY: credentials[FLOW_PRIVATE_KEY]})
    value = decrypted.get(FLOW_PRIVATE_KEY)
    return value if isinstance(value, str) and value else None


async def recorded_screens(session: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """Screens of the tenant's endpoint Flows. One endpoint serves the number, so when
    several endpoint Flows exist their screens merge in recorded order (ids are unique per
    Flow JSON in practice; a collision routes to the first record)."""
    state = await channel_state(session, tenant_id)
    screens: list[str] = []
    for record in (state["recorded_flows"] or {}).values():
        if not isinstance(record, dict) or not record.get("endpoint"):
            continue
        for screen in record.get("screens") or []:
            if isinstance(screen, str) and screen not in screens:
                screens.append(screen)
    return screens
