"""Per-user channel access and the single server-side channel-status predicate.

Connection is tenant-wide; access is per user. A missing grant means the
tenant default (enabled), so shipping this table does not lock anyone out.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.meta_tokens import parse_token_expiry, token_state
from app.modules.platform.channel_specs.registry import list_connection_specs
from app.modules.platform.models import ChannelUserAccess, Integration
from app.modules.platform.services.audit import AuditService

_ALL_ACCESS_ROLES = frozenset({"owner", "manager"})
_SIGNED_WEBHOOK_PROVIDERS = frozenset(
    {"whatsapp", "facebook", "messenger", "instagram", "telegram"}
)


def _verified_at(integration: Integration) -> str | None:
    connection = (integration.config or {}).get("_connection") or {}
    value = connection.get("verified_at")
    return str(value) if value else None


def _display_name(integration: Integration | None) -> str | None:
    if integration is None:
        return None
    connection = (integration.config or {}).get("_connection") or {}
    value = connection.get("display_name")
    return str(value) if value else None


def _webhook_status(integration: Integration) -> str:
    provider = integration.provider
    if provider == "webchat":
        if integration.status not in ("active", "connected"):
            return "not_connected"
        health = integration.webhook_health or {}
        return "receiving" if health.get("last_webhook_at") else "awaiting_first_event"
    if provider == "telegram":
        connection = (integration.config or {}).get("_connection") or {}
        if integration.status not in ("active", "connected"):
            return "not_connected"
        return "ready" if connection.get("webhook_configured_at") else "server_setup_required"
    if provider in _SIGNED_WEBHOOK_PROVIDERS:
        health = integration.webhook_health or {}
        if health.get("last_webhook_at"):
            return "receiving"
        if integration.status in ("active", "connected"):
            return "awaiting_first_event"
    return "not_connected"


def _token_expiry(integration: Integration | None) -> tuple[str | None, str]:
    """(token_expires_at, token_state) for one channel row.

    Read from the plaintext mirror in ``config._connection`` (see
    ``app.core.meta_tokens.mirror_token_expiry``), never by decrypting the
    credentials on a status read. No mirror — or a mirror that is not an ISO
    timestamp — is ``(None, "unknown")``.
    """
    if integration is None:
        return None, "unknown"
    connection = (integration.config or {}).get("_connection") or {}
    raw = connection.get("token_expires_at")
    expiry = parse_token_expiry(raw)
    return (expiry.isoformat() if expiry is not None else None, token_state(raw))


def _connected(integration: Integration | None) -> bool:
    """Whether the channel is connected — with a warning, not a lockout, for
    legacy rows.

    DECISION (channels fix, 2026-12-05): an ``active``/``connected`` row
    WITHOUT ``verified_at`` reads as connected. Every connect flow stamps
    ``verified_at`` at connect time, so a missing stamp on a live row can
    only mean the row predates the field — not that verification never
    happened. Locking those channels out of the inbox (the old behaviour)
    hid working channels; the warning lives in ``credentials_verified``
    (false), which the settings screen already renders as "Verification
    required". Backfilling a verification timestamp that was never recorded
    would be the dishonest alternative. The send path still enforces live
    credentials at send time: a dead token fails the send with a reason and
    flips the channel to ``reauth_required``.
    """
    if integration is None:
        return False
    return integration.status in ("active", "connected")


async def access_rows(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, ChannelUserAccess]:
    rows = (
        await session.execute(
            select(ChannelUserAccess).where(
                ChannelUserAccess.tenant_id == tenant_id,
                ChannelUserAccess.user_id == user_id,
            )
        )
    ).scalars()
    return {row.provider: row for row in rows}


def known_providers() -> set[str]:
    """The closed set of channel names a caller may name.

    Anything outside it is not a channel: a roster narrowed by an invented
    name would answer with exactly the all-access members (owner/manager),
    because ``allowed_providers`` returns None for them and a made-up
    provider is in nobody else's allowlist — a role oracle by query string.
    Callers that accept a channel from the wire check membership here first.
    """
    return {spec.name for spec in list_connection_specs()}


async def allowed_providers(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_code: str | None,
) -> set[str] | None:
    """Providers this user may SEE. None means every provider (owner/manager)."""
    if (role_code or "").lower() in _ALL_ACCESS_ROLES:
        return None
    rows = await access_rows(session, tenant_id, user_id)
    return {provider for provider, row in rows.items() if row.is_enabled} | {
        spec.name for spec in list_connection_specs() if spec.name not in rows
    }


async def allowed_providers_bulk(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    members: list[tuple[uuid.UUID, str | None]],
) -> dict[uuid.UUID, set[str] | None]:
    """``allowed_providers`` for a whole roster in ONE query.

    The assignment sweep resolves eligibility per conversation; asking
    member-by-member made that an N+1 inside the sweep's advisory lock,
    so every other assignment attempt waited behind roster-sized query
    fan-out. Same semantics, one read of the grant table.
    """
    result: dict[uuid.UUID, set[str] | None] = {}
    plain: list[uuid.UUID] = []
    for user_id, role_code in members:
        if (role_code or "").lower() in _ALL_ACCESS_ROLES:
            result[user_id] = None
        else:
            plain.append(user_id)
    if plain:
        rows = (
            await session.execute(
                select(ChannelUserAccess).where(
                    ChannelUserAccess.tenant_id == tenant_id,
                    ChannelUserAccess.user_id.in_(plain),
                )
            )
        ).scalars()
        by_user: dict[uuid.UUID, dict[str, ChannelUserAccess]] = {u: {} for u in plain}
        for row in rows:
            by_user[row.user_id][row.provider] = row
        known = {spec.name for spec in list_connection_specs()}
        for user_id in plain:
            grants = by_user[user_id]
            result[user_id] = {p for p, row in grants.items() if row.is_enabled} | (
                known - set(grants)
            )
    return result


async def sendable_providers(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_code: str | None,
) -> set[str] | None:
    """Providers this user may SEND on: enabled AND can_send.

    Seeing a conversation and replying on it are different grants — the
    owner console sets can_send=False for view-only members, and the send
    route is the enforcement point. The view check (allowed_providers)
    deliberately ignores can_send.
    """
    if (role_code or "").lower() in _ALL_ACCESS_ROLES:
        return None
    rows = await access_rows(session, tenant_id, user_id)
    known = {spec.name for spec in list_connection_specs()}
    sendable = {provider for provider, row in rows.items() if row.is_enabled and row.can_send} | (
        known - set(rows)
    )
    return sendable


async def channel_credentials_config(
    session: AsyncSession, tenant_id: uuid.UUID, provider: str
) -> dict | None:
    """A connected channel's settings with its credentials decrypted, or None when not connected.

    The one place another module asks "give me what I need to call this channel's provider", so
    that module imports neither the Integration table nor the credentials service. Decryption is
    audited exactly as everywhere else (IntegrationCredentialsService writes the row).
    """
    from app.modules.platform.services.secrets import IntegrationCredentialsService

    integration = (
        await session.execute(
            select(Integration).where(
                Integration.tenant_id == tenant_id,
                Integration.provider == provider,
                Integration.kind == "channel",
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        return None
    # A dead channel's retained token is not a licence to keep acting as the
    # business. This returned decrypted credentials for a row in ANY status,
    # so after an owner disconnected a channel the read-signal, profile and
    # template paths kept calling Meta with it. ``restricted`` stays usable
    # (Meta limited the account; the credential is still the store's and
    # template/profile reads are how it recovers) — the send worker applies
    # its own stricter active/connected gate before anything is sent.
    if integration.status not in ("active", "connected", "restricted"):
        return None
    config = dict(integration.config or {})
    config.update(await IntegrationCredentialsService.decrypt(session, integration))
    return config


async def channel_status(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_code: str | None,
) -> list[dict]:
    """One row per known channel: connection truth + this user's access."""
    integrations = (
        (
            await session.execute(
                select(Integration).where(
                    Integration.tenant_id == tenant_id,
                    Integration.kind == "channel",
                )
            )
        )
        .scalars()
        .all()
    )
    by_provider = {row.provider: row for row in integrations}
    rows = await access_rows(session, tenant_id, user_id)
    all_allowed = (role_code or "").lower() in _ALL_ACCESS_ROLES

    result: list[dict] = []
    for spec in list_connection_specs():
        integration = by_provider.get(spec.name)
        access = rows.get(spec.name)
        enabled_for_me = (
            True if all_allowed else (access.is_enabled if access is not None else True)
        )
        connected = _connected(integration)
        token_expires_at, token_expiry_state = _token_expiry(integration)
        result.append(
            {
                "provider": spec.name,
                "display_name": spec.display_name,
                "connected": connected,
                "enabled_for_me": enabled_for_me,
                "can_send": True
                if all_allowed
                else (access.can_send if access is not None else True),
                "locked": not connected or not enabled_for_me,
                "lifecycle": integration.status if integration else "not_connected",
                "credentials_verified": (
                    _verified_at(integration) is not None if integration else False
                ),
                # Proactive token state: an owner must see "needs reconnect"
                # BEFORE the first failed send, not after it.
                "token_expires_at": token_expires_at,
                "token_state": token_expiry_state,
                "webhook_status": _webhook_status(integration) if integration else "not_connected",
                "account_name": _display_name(integration),
                "last_webhook_at": (
                    (integration.webhook_health or {}).get("last_webhook_at")
                    if integration
                    else None
                ),
            }
        )
    return result


async def set_access(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    provider: str,
    *,
    enabled: bool,
    can_send: bool = True,
    actor_user_id: uuid.UUID | None = None,
) -> ChannelUserAccess:
    provider = provider.strip().lower()
    known = {spec.name for spec in list_connection_specs()}
    if provider not in known:
        raise ValueError(f"unknown channel provider: {provider}")

    row = (
        await session.execute(
            select(ChannelUserAccess).where(
                ChannelUserAccess.tenant_id == tenant_id,
                ChannelUserAccess.user_id == user_id,
                ChannelUserAccess.provider == provider,
            )
        )
    ).scalar_one_or_none()
    before = None if row is None else {"is_enabled": row.is_enabled, "can_send": row.can_send}
    if row is None:
        row = ChannelUserAccess(
            tenant_id=tenant_id,
            user_id=user_id,
            provider=provider,
            is_enabled=enabled,
            can_send=can_send,
            granted_by=actor_user_id,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            row = (
                await session.execute(
                    select(ChannelUserAccess).where(
                        ChannelUserAccess.tenant_id == tenant_id,
                        ChannelUserAccess.user_id == user_id,
                        ChannelUserAccess.provider == provider,
                    )
                )
            ).scalar_one()
            row.is_enabled = enabled
            row.can_send = can_send
            row.granted_by = actor_user_id
    else:
        row.is_enabled = enabled
        row.can_send = can_send
        row.granted_by = actor_user_id
    await session.flush()

    await AuditService.write(
        session,
        tenant_id,
        actor_user_id,
        "channel.access.updated",
        "channel_user_access",
        str(row.id),
        before=before,
        after={"is_enabled": enabled, "can_send": can_send, "provider": provider},
    )
    return row
