"""Token-expiry state in channel_status + the verified_at decision (fixes #3/#4).

Fix #3: a row whose mirrored expiry is near or past shows token_state
expiring_soon/expired, so an owner sees "needs reconnect" before the first
failed send. Fix #4: a legacy active row with no verified_at is
connected-with-warning (connected=True, credentials_verified=False) — every
connect flow stamps verified_at at connect time, so a missing stamp on a live
row can only mean the row predates the field, not that verification never
happened.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.core.secrets import encrypt_credentials_dict
from app.modules.platform.models import Integration
from app.modules.platform.services.channel_access import channel_status


def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def _integration(db, tenant_id, *, verified_at=None, token_expires_at=None):
    connection = {}
    if verified_at is not None:
        connection["verified_at"] = verified_at
    if token_expires_at is not None:
        connection["token_expires_at"] = token_expires_at
    row = Integration(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        provider="whatsapp",
        kind="channel",
        status="active",
        config={"phone_number_id": "123", "_connection": connection},
        credentials=encrypt_credentials_dict({"access_token": "t"}),
    )
    db.add(row)
    await db.flush()
    return row


async def _whatsapp(db, tenant_ctx):
    status = await channel_status(db, tenant_ctx.tenant_id, tenant_ctx.user.id, "owner")
    return next(row for row in status if row["provider"] == "whatsapp")


async def test_verified_row_with_a_far_expiry_is_ok(db, tenant_ctx):
    now = datetime.now(UTC)
    await _integration(
        db,
        tenant_ctx.tenant_id,
        verified_at=_iso(now),
        token_expires_at=_iso(now + timedelta(days=30)),
    )
    row = await _whatsapp(db, tenant_ctx)
    assert row["connected"] is True
    assert row["credentials_verified"] is True
    assert row["token_state"] == "ok"
    assert row["token_expires_at"] is not None


async def test_verified_row_inside_the_refresh_window_is_expiring_soon(db, tenant_ctx):
    now = datetime.now(UTC)
    await _integration(
        db,
        tenant_ctx.tenant_id,
        verified_at=_iso(now),
        token_expires_at=_iso(now + timedelta(days=3)),
    )
    row = await _whatsapp(db, tenant_ctx)
    assert row["token_state"] == "expiring_soon"


async def test_verified_row_with_a_past_expiry_is_expired(db, tenant_ctx):
    now = datetime.now(UTC)
    await _integration(
        db,
        tenant_ctx.tenant_id,
        verified_at=_iso(now - timedelta(days=90)),
        token_expires_at=_iso(now - timedelta(hours=1)),
    )
    row = await _whatsapp(db, tenant_ctx)
    assert row["token_state"] == "expired"


async def test_legacy_row_without_verified_at_is_connected_with_a_warning(db, tenant_ctx):
    now = datetime.now(UTC)
    await _integration(
        db,
        tenant_ctx.tenant_id,
        token_expires_at=_iso(now + timedelta(days=30)),
    )
    row = await _whatsapp(db, tenant_ctx)
    assert row["connected"] is True
    assert row["credentials_verified"] is False
    assert row["token_state"] == "ok"


async def test_row_without_any_expiry_is_unknown(db, tenant_ctx):
    await _integration(
        db,
        tenant_ctx.tenant_id,
        verified_at=_iso(datetime.now(UTC)),
    )
    row = await _whatsapp(db, tenant_ctx)
    assert row["token_state"] == "unknown"
    assert row["token_expires_at"] is None


async def test_no_integration_is_disconnected_and_unknown(db, tenant_ctx):
    row = await _whatsapp(db, tenant_ctx)
    assert row["connected"] is False
    assert row["token_state"] == "unknown"
