"""Push device tokens — registration and lookup, up to the storage boundary.

There is no device-token table yet (gap 5), so nothing here can persist a
token. What this module DOES provide, without a migration:

* ``register_push_token`` — validates a token and attempts the store; when
  the table is absent it raises ``PushTokenStorageUnavailable`` instead of
  pretending the device was registered.
* ``resolve_push_tokens`` — the delivery worker's lookup; returns ``[]``
  when storage is absent, so the worker keeps its current skip behaviour
  (log + no send) instead of crashing.
* ``resolve_push_sound`` — the per-channel tone name (``notifications.sound.*``
  registry keys) a push event carries so the client knows which tone to play.

The migration this needs is specified below (``PUSH_TOKENS_MIGRATION_SPEC``)
and is a BLOCKER for HAMED's approval — it is deliberately NOT written as an
Alembic migration in this round.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationError

#: Exact migration spec for the device-token table (BLOCKER — needs HAMED's
#: approval before anyone writes it as an Alembic migration):
#:
#: Table ``push_device_tokens`` (tenant-scoped, FORCE ROW LEVEL SECURITY
#: like every other tenant table, with the ``tenant_isolation`` policy):
#:
#: * ``id`` UUID PK, default ``uuid7()``
#: * ``tenant_id`` UUID NOT NULL, FK ``tenants.id`` ON DELETE CASCADE
#: * ``user_id`` UUID NOT NULL, FK ``users.id`` ON DELETE CASCADE
#: * ``token`` TEXT NOT NULL — the FCM registration token (Android/iOS) or
#:   the WebPush subscription endpoint (browser). One row per token.
#: * ``platform`` VARCHAR(16) NOT NULL — ``web`` | ``android`` | ``ios``
#: * ``created_at`` TIMESTAMPTZ NOT NULL DEFAULT ``now()``
#: * ``last_seen_at`` TIMESTAMPTZ NOT NULL DEFAULT ``now()`` — refreshed on
#:   re-registration, so stale tokens can be pruned.
#:
#: Indexes:
#:
#: * ``ix_push_tokens_tenant_user`` on ``(tenant_id, user_id)`` — the
#:   delivery worker's lookup.
#: * ``uq_push_tokens_token`` UNIQUE on ``(token)`` — one token belongs to
#:   one user; re-registration by another user moves it (upsert).
#: * ``ix_push_tokens_last_seen`` on ``(last_seen_at)`` — the stale-token
#:   prune sweep.
#:
#: RLS: ``FORCE ROW LEVEL SECURITY`` + ``tenant_isolation`` policy on USING
#: and WITH CHECK (``app.tenant_id``), exactly like ``scheduled_jobs``.
#: The Alembic migration must also add the table to the offboarding
#: manifest (``delete_tenant`` coverage check) or tenant deletion will
#: refuse afterwards.
#:
#: Until that migration lands, ``register_push_token`` raises
#: ``PushTokenStorageUnavailable`` and the delivery worker skips push
#: sends (its previous behaviour), so push is *ready* but tokenless.
PUSH_TOKENS_MIGRATION_SPEC = """
CREATE TABLE push_device_tokens (
    id UUID PRIMARY KEY DEFAULT uuid7(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token TEXT NOT NULL,
    platform VARCHAR(16) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_push_tokens_tenant_user ON push_device_tokens (tenant_id, user_id);
CREATE UNIQUE INDEX uq_push_tokens_token ON push_device_tokens (token);
CREATE INDEX ix_push_tokens_last_seen ON push_device_tokens (last_seen_at);
ALTER TABLE push_device_tokens FORCE ROW LEVEL SECURITY;
-- + tenant_isolation policy on USING and WITH CHECK (app.tenant_id),
-- + offboarding-manifest entry for delete_tenant coverage.
"""

#: The registry keys the frontend worker reads for notification sounds.
#: These exact key names are the contract — do not rename them.
SOUND_KEYS: dict[str, str] = {
    "whatsapp": "notifications.sound.whatsapp",
    "messenger": "notifications.sound.messenger",
    "instagram": "notifications.sound.instagram",
}
SOUND_ENABLED_KEY = "notifications.sound.enabled"
SOUND_REPEAT_URGENT_KEY = "notifications.sound.repeat_urgent"

PLATFORMS = ("web", "android", "ios")
_MAX_TOKEN_LENGTH = 4096


class PushTokenStorageUnavailable(Exception):
    """The ``push_device_tokens`` table does not exist yet.

    Registration cannot persist and the delivery worker cannot resolve
    tokens until the migration in ``PUSH_TOKENS_MIGRATION_SPEC`` lands.
    Raised (not swallowed) on the registration path so a client never
    believes a device was registered; the delivery path treats it as
    "no tokens" instead.
    """


def _table_missing(exc: Exception) -> bool:
    """True when the error is "relation push_device_tokens does not exist"."""
    text_ = str(exc)
    return "push_device_tokens" in text_ and (
        "does not exist" in text_ or "UndefinedTable" in type(exc).__name__
    )


async def register_push_token(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    token: str,
    platform: str,
) -> dict[str, Any]:
    """Validate and store one device token.

    Upserts on ``token``: re-registering the same token refreshes
    ``last_seen_at`` and moves the token to the registering user. Raises
    ``PushTokenStorageUnavailable`` while the table does not exist, and
    ``ValidationError`` for a blank/oversized token or unknown platform.
    """
    clean = (token or "").strip()
    if not clean:
        raise ValidationError("a push token must not be blank")
    if len(clean) > _MAX_TOKEN_LENGTH:
        raise ValidationError(f"a push token must be at most {_MAX_TOKEN_LENGTH} characters")
    if platform not in PLATFORMS:
        raise ValidationError(f"unknown push platform: {platform!r} (expected one of {PLATFORMS})")
    try:
        row = (
            await session.execute(
                text(
                    "INSERT INTO push_device_tokens "
                    "(tenant_id, user_id, token, platform, last_seen_at) "
                    "VALUES (:tid, :uid, :token, :platform, now()) "
                    "ON CONFLICT (token) DO UPDATE SET "
                    "user_id = EXCLUDED.user_id, "
                    "tenant_id = EXCLUDED.tenant_id, "
                    "platform = EXCLUDED.platform, "
                    "last_seen_at = now() "
                    "RETURNING id"
                ),
                {
                    "tid": str(tenant_id),
                    "uid": str(user_id),
                    "token": clean,
                    "platform": platform,
                },
            )
        ).scalar_one()
    except Exception as exc:  # noqa: BLE001 — missing-table is the expected case
        if _table_missing(exc):
            raise PushTokenStorageUnavailable(
                "push device-token storage is not provisioned yet: "
                "the push_device_tokens table needs its migration first"
            ) from exc
        raise
    await session.flush()
    return {"id": str(row), "token": clean, "platform": platform}


async def unregister_push_token(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    token: str,
) -> int:
    """Remove one device token. Returns how many rows were removed."""
    clean = (token or "").strip()
    if not clean:
        raise ValidationError("a push token must not be blank")
    try:
        result = await session.execute(
            text(
                "DELETE FROM push_device_tokens "
                "WHERE tenant_id = :tid AND user_id = :uid AND token = :token"
            ),
            {"tid": str(tenant_id), "uid": str(user_id), "token": clean},
        )
    except Exception as exc:  # noqa: BLE001 — missing-table is the expected case
        if _table_missing(exc):
            raise PushTokenStorageUnavailable(
                "push device-token storage is not provisioned yet: "
                "the push_device_tokens table needs its migration first"
            ) from exc
        raise
    await session.flush()
    return result.rowcount or 0


async def resolve_push_tokens(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[str]:
    """Device tokens for one user, newest first — ``[]`` while storage is absent.

    The delivery worker's lookup. A missing table is NOT an error here:
    the worker logs and skips the send, exactly as it did when the token
    was hardcoded to ``None``. The existence check runs first so a missing
    table never raises inside the worker's transaction (a failed statement
    would abort it and the commit after it).
    """
    exists = (
        await session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' "
                "AND table_name = 'push_device_tokens'"
            )
        )
    ).scalar_one_or_none()
    if not exists:
        return []
    rows = (
        await session.execute(
            text(
                "SELECT token FROM push_device_tokens "
                "WHERE tenant_id = :tid AND user_id = :uid "
                "ORDER BY last_seen_at DESC"
            ),
            {"tid": str(tenant_id), "uid": str(user_id)},
        )
    ).scalars()
    return list(rows)


async def resolve_push_sound(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    channel: str,
    user_id: uuid.UUID | None = None,
) -> tuple[str | None, bool]:
    """The tone name for one channel, and whether urgent repeats are on.

    Reads the ``notifications.sound.*`` registry keys — the same keys the
    frontend worker reads. ``(None, False)`` when sounds are disabled or
    the channel has no tone: the push still sends, silently.

    With ``user_id`` the person's own pick wins (the keys are
    ``(TENANT, USER)`` scoped, so the frontend picker saves per-user);
    without it the workspace value is used. Either way the chain falls
    back to the tenant value, then the registry default.

    A channel with no tone key (telegram, webchat) returns ``(None,
    False)``: the client falls back to its shared chime, exactly as the
    frontend does when ``payload.channel`` is one it does not map — it
    must not play another channel's tone.
    """
    from app.core.settings_read import resolve_settings
    from app.modules.settings.registry import Scope

    tone_key = SOUND_KEYS.get(channel)
    if tone_key is None:
        return None, False
    keys = [
        tone_key,
        SOUND_ENABLED_KEY,
        SOUND_REPEAT_URGENT_KEY,
    ]
    if user_id is not None:
        values = await resolve_settings(
            session, tenant_id, keys, scope=Scope.USER, scope_id=user_id
        )
    else:
        values = await resolve_settings(session, tenant_id, keys)
    if not values[SOUND_ENABLED_KEY]:
        return None, False
    tone = values[keys[0]] or "whatsapp-bubble"
    return str(tone), bool(values[SOUND_REPEAT_URGENT_KEY])


async def prune_push_token(session: AsyncSession, tenant_id: uuid.UUID, token: str) -> int:
    """Delete a token FCM reported UNREGISTERED (Review-2 MED-3).

    Returns rows removed; 0 while the table does not exist yet (the same
    tolerance ``resolve_push_tokens`` has — pruning must never fail the
    delivery of the remaining tokens).
    """
    exists = (
        await session.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' "
                "AND table_name = 'push_device_tokens'"
            )
        )
    ).first()
    if exists is None:
        return 0
    result = await session.execute(
        text("DELETE FROM push_device_tokens WHERE tenant_id = :tid AND token = :token"),
        {"tid": str(tenant_id), "token": token},
    )
    await session.flush()
    return result.rowcount or 0
