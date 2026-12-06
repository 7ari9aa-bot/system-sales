"""Round 2 (W1, D15): the manager PIN flow.

The ``manager_pins`` table existed since fe2026102104 with no flow at all:
an override needed the manager signed in at the till. Now a manager sets
their own PIN, the till verifies it, and a 10-minute grant token lets the
cashier act with the manager's override — without the manager signing in.

Each test fails on the base (no model, no service, no routes) and passes
with the flow. DB-backed for the hash/permission half; fakeredis for the
lockout/grant half, the way test_auth_lockout.py does it.
"""

from __future__ import annotations

import uuid

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDeniedError, RateLimitExceededError, ValidationError
from app.modules.identity.models import User
from app.modules.pos.manager_pins import GRANT_TTL_SECONDS, ManagerPinService
from app.modules.pos.override import resolve_override
from tests.test_settings_phase6 import _TestClient


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


@pytest.fixture
async def redis_client():
    client = FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


async def _set_pin(db, tenant_ctx, pin="4826"):
    return await ManagerPinService.set_pin(db, tenant_ctx.tenant_id, tenant_ctx.user.id, pin=pin)


# ------------------------------------------------------------------ setting --


@pytest.mark.asyncio
async def test_a_manager_sets_a_pin_and_only_its_hash_is_stored(
    db: AsyncSession, tenant_ctx
) -> None:
    row = await _set_pin(db, tenant_ctx)
    assert row.pin_hash != "4826"
    assert await ManagerPinService.has_pin(db, tenant_ctx.tenant_id, tenant_ctx.user.id) is True
    # A second manager in the same shop has no PIN until they set one.
    assert await ManagerPinService.has_pin(db, tenant_ctx.tenant_id, uuid.uuid4()) is False


@pytest.mark.asyncio
async def test_trivial_pins_are_refused_at_set_time(db: AsyncSession, tenant_ctx) -> None:
    for pin in ("0000", "1111", "1234", "4321", "123", "123456789", "abcd"):
        with pytest.raises(ValidationError):
            await ManagerPinService.set_pin(db, tenant_ctx.tenant_id, tenant_ctx.user.id, pin=pin)


@pytest.mark.asyncio
async def test_rotating_a_pin_needs_the_current_one(db: AsyncSession, tenant_ctx) -> None:
    await _set_pin(db, tenant_ctx, pin="4826")
    with pytest.raises(ValidationError):
        await ManagerPinService.set_pin(db, tenant_ctx.tenant_id, tenant_ctx.user.id, pin="9371")
    with pytest.raises(PermissionDeniedError):
        await ManagerPinService.set_pin(
            db, tenant_ctx.tenant_id, tenant_ctx.user.id, pin="9371", current_pin="0009"
        )
    await ManagerPinService.set_pin(
        db, tenant_ctx.tenant_id, tenant_ctx.user.id, pin="9371", current_pin="4826"
    )
    # The old PIN no longer works, the new one does.
    from sqlalchemy import select

    from app.modules.pos.models import ManagerPin

    row = (
        await db.execute(select(ManagerPin).where(ManagerPin.user_id == tenant_ctx.user.id))
    ).scalar_one()
    from app.core.security import verify_password

    assert verify_password("9371", row.pin_hash) is True
    assert verify_password("4826", row.pin_hash) is False


@pytest.mark.asyncio
async def test_deleting_a_pin_needs_the_current_one_too(db: AsyncSession, tenant_ctx) -> None:
    await _set_pin(db, tenant_ctx, pin="4826")
    with pytest.raises(PermissionDeniedError):
        await ManagerPinService.delete_pin(
            db, tenant_ctx.tenant_id, tenant_ctx.user.id, current_pin="0009"
        )
    await ManagerPinService.delete_pin(
        db, tenant_ctx.tenant_id, tenant_ctx.user.id, current_pin="4826"
    )
    assert await ManagerPinService.has_pin(db, tenant_ctx.tenant_id, tenant_ctx.user.id) is False


# ---------------------------------------------------------------- verifying --


@pytest.mark.asyncio
async def test_a_correct_pin_mints_a_grant_bound_to_this_till(
    db: AsyncSession, tenant_ctx, redis_client
) -> None:
    await _set_pin(db, tenant_ctx, pin="4826")
    token = await ManagerPinService.verify_pin(
        db,
        tenant_ctx.tenant_id,
        manager_user_id=tenant_ctx.user.id,
        cashier_user_id=uuid.uuid4(),
        pin="4826",
        redis_client=redis_client,
    )
    assert token
    # The grant reads back for the cashier it was minted for...
    cashier = uuid.uuid4()
    token2 = await ManagerPinService.verify_pin(
        db,
        tenant_ctx.tenant_id,
        manager_user_id=tenant_ctx.user.id,
        cashier_user_id=cashier,
        pin="4826",
        redis_client=redis_client,
    )
    grant = await ManagerPinService.read_grant(
        redis_client, token2, tenant_id=tenant_ctx.tenant_id, cashier_user_id=cashier
    )
    assert grant is not None
    assert grant["manager_user_id"] == str(tenant_ctx.user.id)
    # ... and for nobody else, in no other shop.
    assert (
        await ManagerPinService.read_grant(
            redis_client, token2, tenant_id=tenant_ctx.tenant_id, cashier_user_id=uuid.uuid4()
        )
        is None
    )
    assert (
        await ManagerPinService.read_grant(
            redis_client, token2, tenant_id=uuid.uuid4(), cashier_user_id=cashier
        )
        is None
    )
    # Giving the grant back early ends it.
    await ManagerPinService.revoke_grant(redis_client, token2)
    assert (
        await ManagerPinService.read_grant(
            redis_client, token2, tenant_id=tenant_ctx.tenant_id, cashier_user_id=cashier
        )
        is None
    )


@pytest.mark.asyncio
async def test_a_wrong_pin_and_a_pinless_manager_are_refused_the_same_way(
    db: AsyncSession, tenant_ctx, redis_client
) -> None:
    await _set_pin(db, tenant_ctx, pin="4826")
    cashier = uuid.uuid4()
    with pytest.raises(PermissionDeniedError):
        await ManagerPinService.verify_pin(
            db,
            tenant_ctx.tenant_id,
            manager_user_id=tenant_ctx.user.id,
            cashier_user_id=cashier,
            pin="0009",
            redis_client=redis_client,
        )
    # No PIN set at all for this manager: same refusal, no hint.
    stranger = User(
        id=uuid.uuid4(),
        email=f"mgr-{uuid.uuid4().hex[:8]}@test.local",
        password_hash="x",
        full_name="No PIN Manager",
    )
    db.add(stranger)
    await db.flush()
    with pytest.raises(PermissionDeniedError):
        await ManagerPinService.verify_pin(
            db,
            tenant_ctx.tenant_id,
            manager_user_id=stranger.id,
            cashier_user_id=cashier,
            pin="4826",
            redis_client=redis_client,
        )


@pytest.mark.asyncio
async def test_five_wrong_guesses_lock_the_pin_for_fifteen_minutes(
    db: AsyncSession, tenant_ctx, redis_client
) -> None:
    await _set_pin(db, tenant_ctx, pin="4826")
    cashier = uuid.uuid4()
    for _ in range(4):
        with pytest.raises(PermissionDeniedError):
            await ManagerPinService.verify_pin(
                db,
                tenant_ctx.tenant_id,
                manager_user_id=tenant_ctx.user.id,
                cashier_user_id=cashier,
                pin="0009",
                redis_client=redis_client,
            )
    # The fifth consecutive failure locks: 429, with a retry-after.
    with pytest.raises(RateLimitExceededError) as excinfo:
        await ManagerPinService.verify_pin(
            db,
            tenant_ctx.tenant_id,
            manager_user_id=tenant_ctx.user.id,
            cashier_user_id=cashier,
            pin="0009",
            redis_client=redis_client,
        )
    assert excinfo.value.retry_after_seconds > 0
    # Even the RIGHT PIN is refused while locked.
    with pytest.raises(RateLimitExceededError):
        await ManagerPinService.verify_pin(
            db,
            tenant_ctx.tenant_id,
            manager_user_id=tenant_ctx.user.id,
            cashier_user_id=cashier,
            pin="4826",
            redis_client=redis_client,
        )


@pytest.mark.asyncio
async def test_a_pin_grant_opens_the_override_and_nothing_else(
    db: AsyncSession, tenant_ctx, redis_client, monkeypatch
) -> None:
    """End to end through the real dependency: a cashier with no override
    permission, carrying a grant token in the header, resolves as granted —
    and the same cashier without the header does not."""
    from starlette.requests import Request

    from app.core import redis as redis_module

    await _set_pin(db, tenant_ctx, pin="4826")
    cashier_id = uuid.uuid4()
    token = await ManagerPinService.verify_pin(
        db,
        tenant_ctx.tenant_id,
        manager_user_id=tenant_ctx.user.id,
        cashier_user_id=cashier_id,
        pin="4826",
        redis_client=redis_client,
    )
    monkeypatch.setattr(redis_module, "get_redis_or_none", lambda: redis_client)
    from app.modules.identity.deps import AuthedUser, TenantContext

    ctx = TenantContext(
        session=db,
        user=AuthedUser(id=cashier_id, tenant_id=tenant_ctx.tenant_id, role_code="cashier"),
        tenant_id=tenant_ctx.tenant_id,
        role_code="cashier",
        permission_codes={"orders:write"},
    )
    assert (await resolve_override(ctx)).active is False
    req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/pos/test",
            "headers": [(b"x-manager-pin-grant", token.encode())],
        }
    )
    grant = await resolve_override(ctx, req)
    assert grant.active is True
    assert grant.via_pin is True
    assert grant.manager_user_id == tenant_ctx.user.id


# ------------------------------------------------------------- the routes ---


@pytest.mark.asyncio
async def test_the_pin_routes_set_verify_and_report(
    db: AsyncSession, tenant_ctx, monkeypatch
) -> None:
    from app.core import redis as redis_module

    client = FakeRedis(decode_responses=True)
    monkeypatch.setattr(redis_module, "get_redis_or_none", lambda: client)
    call = _TestClient(db, tenant_ctx)
    manager = {"pos:override"}
    cashier = {"orders:write"}
    url = "/api/v1/pos/manager-pins"

    me = await call("GET", f"{url}/me", perms=manager)
    assert me.status_code == 200, me.text
    assert me.json()["has_pin"] is False

    created = await call("POST", url, perms=manager, body={"pin": "4826"})
    assert created.status_code == 201, created.text
    assert (await call("GET", f"{url}/me", perms=manager)).json()["has_pin"] is True

    managers = await call("GET", f"{url}/managers", perms={"orders:read"})
    assert managers.status_code == 200, managers.text
    assert any(m["user_id"] == str(tenant_ctx.user.id) for m in managers.json())

    verified = await call(
        "POST",
        f"{url}/verify",
        perms=cashier,
        body={"manager_user_id": str(tenant_ctx.user.id), "pin": "4826"},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["expires_in_seconds"] == GRANT_TTL_SECONDS
    assert verified.json()["grant_token"]

    wrong = await call(
        "POST",
        f"{url}/verify",
        perms=cashier,
        body={"manager_user_id": str(tenant_ctx.user.id), "pin": "0009"},
    )
    assert wrong.status_code == 403, wrong.text
    await client.aclose()
