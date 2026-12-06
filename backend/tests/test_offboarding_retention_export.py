"""Offboarding retention window + pre-delete export (platform-validation §5).

The deletion policy the platforms all share: a tenant that asks to leave
sits in `offboarding` for a defined retention window (30 days, the Notion
minimum — GitHub/Shopify use 90), exportable and restorable, and only then
may a platform admin move it to `deleted`. The state machine used to let
any state go straight to `deleted` the moment the admin asked, and the
`deleted` transition never checked the window or the export at all.

DB-backed: they skip silently without DATABASE_URL_APP_ADMIN.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import bind_tenant
from app.core.errors import ConflictError, ValidationError
from app.modules.identity.models import Tenant
from app.modules.identity.service import AuthService, TenantLifecycleService
from app.modules.identity.services.offboarding import record_data_export


async def _register(db: AsyncSession, slug_prefix: str = "retain"):
    email = f"{slug_prefix}-{uuid.uuid4().hex[:8]}@test.local"
    user, tenant = await AuthService.register(
        db,
        tenant_name=f"{slug_prefix} Tenant",
        tenant_slug=f"{slug_prefix}-{uuid.uuid4().hex[:8]}",
        email=email,
        password="Retain-Test-99",
        full_name="Retain Owner",
    )
    return user, tenant


async def _enter_offboarding(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    return await TenantLifecycleService.transition(
        db, tenant_id, "offboarding", reason="closing shop"
    )


async def _set_deletion_scheduled_at(
    db: AsyncSession, tenant_id: uuid.UUID, *, when: datetime | None
) -> None:
    """Move the retention clock by hand: the tests cannot wait 30 days.

    Bound to the tenant first (the tenants UPDATE policy only lets a bound
    tenant mutate itself), and set through the ORM instance — a raw SQL
    UPDATE would leave the session's identity-mapped tenant stale, and
    transition() reads the gate off that instance.
    """
    await bind_tenant(db, tenant_id)
    tenant = await TenantLifecycleService.get(db, tenant_id)
    tenant.deletion_scheduled_at = when
    await db.flush()


async def _seed_one_order(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """One customer, one product, one order — the three tables §5 names."""
    tag = uuid.uuid4().hex[:8]
    customer_id = uuid.uuid4()
    product_id = uuid.uuid4()
    await db.execute(
        text("INSERT INTO customers (id, tenant_id, name) VALUES (:id, :tid, 'Export Customer')"),
        {"id": customer_id, "tid": tenant_id},
    )
    await db.execute(
        text(
            "INSERT INTO products (id, tenant_id, slug, title)"
            " VALUES (:id, :tid, :slug, 'Export Shirt')"
        ),
        {"id": product_id, "tid": tenant_id, "slug": f"export-{tag}"},
    )
    await db.execute(
        text(
            "INSERT INTO orders (id, tenant_id, customer_id, number) VALUES (:id, :tid, :cid, :num)"
        ),
        {"id": uuid.uuid4(), "tid": tenant_id, "cid": customer_id, "num": f"EXP-{tag}"},
    )
    await db.flush()


async def test_active_tenant_cannot_skip_straight_to_deleted(db: AsyncSession) -> None:
    """`deleted` is reachable only from `offboarding`: an active tenant that
    goes straight to `deleted` bypasses the retention window entirely, so
    the move is refused and the message says to offboard first."""
    _user, tenant = await _register(db)
    with pytest.raises(ConflictError, match="offboarding"):
        await TenantLifecycleService.transition(
            db, tenant.id, "deleted", reason="purge now", actor_is_platform_admin=True
        )


async def test_deleted_before_the_retention_window_elapses_is_refused(
    db: AsyncSession,
) -> None:
    """Entering offboarding starts a 30-day clock; the platform admin cannot
    delete the tenant while the clock is still running."""
    _user, tenant = await _register(db)
    await _enter_offboarding(db, tenant.id)
    with pytest.raises(ConflictError, match="retention"):
        await TenantLifecycleService.transition(
            db, tenant.id, "deleted", reason="retention window over", actor_is_platform_admin=True
        )


async def test_offboarding_without_a_scheduled_deletion_is_refused(db: AsyncSession) -> None:
    """A tenant in `offboarding` with no deletion date (a row that predates
    the window, or one whose clock was never set) has no window to elapse:
    refused, with a message telling the caller to offboard first."""
    _user, tenant = await _register(db)
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=None)
    with pytest.raises(ConflictError, match="offboard"):
        await TenantLifecycleService.transition(
            db, tenant.id, "deleted", reason="retention window over", actor_is_platform_admin=True
        )


async def test_deleted_after_the_window_without_an_export_is_refused(
    db: AsyncSession, tmp_path
) -> None:
    """Even with the window elapsed, deletion is refused until the tenant's
    data has been exported (or the export explicitly waived): no platform
    deletes a shop's orders, customers and products without a copy out."""
    _user, tenant = await _register(db)
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=datetime.now(UTC) - timedelta(days=1))
    with pytest.raises(ConflictError, match="export"):
        await TenantLifecycleService.transition(
            db, tenant.id, "deleted", reason="retention window over", actor_is_platform_admin=True
        )


async def test_deleted_after_the_window_with_a_recorded_export_succeeds(
    db: AsyncSession, tmp_path
) -> None:
    """Window elapsed + a recorded export: the delete goes through, and the
    export file on disk really holds the tenant's orders, customers and
    products."""
    _user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    await _seed_one_order(db, tenant.id)
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=datetime.now(UTC) - timedelta(days=1))
    path = await record_data_export(db, tenant.id, storage_dir=tmp_path)
    assert path.endswith(".json")
    with open(path, encoding="utf-8") as handle:
        export = json.load(handle)
    assert export["tenant_id"] == str(tenant.id)
    assert len(export["data"]["orders"]) == 1
    assert len(export["data"]["customers"]) == 1
    assert len(export["data"]["products"]) == 1

    deleted = await TenantLifecycleService.transition(
        db, tenant.id, "deleted", reason="retention window over", actor_is_platform_admin=True
    )
    assert deleted.lifecycle_state == "deleted"
    assert (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id))
    ).scalar_one_or_none() is None


async def test_deleted_after_the_window_with_an_explicit_waive_succeeds_and_is_audited(
    db: AsyncSession,
) -> None:
    """The escape hatch is an explicit, audited waive — not a silent skip:
    the delete goes through, and the anonymised audit row that survives the
    purge records that the export was waived."""
    _user, tenant = await _register(db)
    tenant_id = tenant.id
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=datetime.now(UTC) - timedelta(days=1))
    deleted = await TenantLifecycleService.transition(
        db,
        tenant.id,
        "deleted",
        reason="retention window over",
        waive_export=True,
        actor_is_platform_admin=True,
    )
    assert deleted.lifecycle_state == "deleted"

    # The audit row survives anonymised (tenant_id NULL); read it back as a
    # platform admin, the way the offboarding tests already do.
    await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', true)"))
    after = (
        await db.execute(
            text(
                "SELECT after FROM audit_logs WHERE resource_id = :rid"
                " AND action = 'tenant.lifecycle_changed'"
                " AND after->>'lifecycle_state' = 'deleted'"
            ),
            {"rid": str(tenant_id)},
        )
    ).scalar_one()
    assert after["export_waived"] is True


async def test_waive_export_must_be_a_real_bool(db: AsyncSession) -> None:
    """A truthy string is not a waive: the flag fails closed, like the
    reason next to it."""
    _user, tenant = await _register(db)
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=datetime.now(UTC) - timedelta(days=1))
    with pytest.raises(ValidationError, match="waive_export"):
        await TenantLifecycleService.transition(
            db,
            tenant.id,
            "deleted",
            reason="retention window over",
            waive_export="yes",  # type: ignore[arg-type]
            actor_is_platform_admin=True,
        )


async def test_recorded_export_is_visible_on_the_tenant_row(db: AsyncSession, tmp_path) -> None:
    """Recording the export writes its location + time onto the tenant row —
    the thing the `deleted` gate reads, and the operator's proof the copy
    exists before the purge."""
    _user, tenant = await _register(db)
    await bind_tenant(db, tenant.id)
    path = await record_data_export(db, tenant.id, storage_dir=tmp_path)
    row = (await db.execute(select(Tenant).where(Tenant.id == tenant.id))).scalar_one()
    assert row.data_export_path == path
    assert row.data_exported_at is not None
    assert row.data_export_waived is False


# --- the route plumbing: waive_export reaches the service --------------------
#
# The tenant route (settings:write + platform flag) and the break-glass admin
# route both funnel through transition(); the request model must carry the
# waive flag, or the platform admin has no way to complete a deletion for a
# tenant that never exported.

from app.modules.identity.deps import AuthedUser, TenantContext  # noqa: E402
from app.modules.identity.router import (  # noqa: E402
    LifecycleTransitionRequest,
    transition_tenant_lifecycle,
)


def _platform_ctx(db, tenant_ctx) -> TenantContext:
    return TenantContext(
        session=db,
        user=AuthedUser(
            id=tenant_ctx.user.id,
            tenant_id=tenant_ctx.tenant_id,
            role_code="owner",
            is_platform_admin=True,
            is_active=True,
        ),
        tenant_id=tenant_ctx.tenant_id,
        role_code="owner",
        permission_codes={"settings:write"},
    )


async def test_lifecycle_route_carries_waive_export_to_the_service(
    db, tenant_ctx, app_sessions_on_test_connection
):
    """Platform admin via the route: window elapsed, no export, waive set —
    the transition happens; without the waive it is a 409-style refusal."""
    await TenantLifecycleService.transition(
        db, tenant_ctx.tenant_id, "offboarding", reason="closing shop"
    )
    await _set_deletion_scheduled_at(
        db, tenant_ctx.tenant_id, when=datetime.now(UTC) - timedelta(days=1)
    )
    body = LifecycleTransitionRequest(
        state="deleted", reason="retention window over", waive_export=True
    )
    assert body.waive_export is True
    out = await transition_tenant_lifecycle(
        tenant_ctx.tenant_id, body, _platform_ctx(db, tenant_ctx)
    )
    assert out.lifecycle_state == "deleted"


async def test_lifecycle_route_refuses_deleted_without_export_or_waive(
    db, tenant_ctx, app_sessions_on_test_connection
):
    """Same route, same window, no waive and no export: the service refusal
    surfaces (ConflictError → 409 at the HTTP layer)."""
    await TenantLifecycleService.transition(
        db, tenant_ctx.tenant_id, "offboarding", reason="closing shop"
    )
    await _set_deletion_scheduled_at(
        db, tenant_ctx.tenant_id, when=datetime.now(UTC) - timedelta(days=1)
    )
    with pytest.raises(ConflictError, match="export"):
        await transition_tenant_lifecycle(
            tenant_ctx.tenant_id,
            LifecycleTransitionRequest(state="deleted", reason="retention window over"),
            _platform_ctx(db, tenant_ctx),
        )


# --- Tests-M2 (round 5): the 409 over real HTTP --------------------------------
#
# The tenant lifecycle route cannot produce this 409 over HTTP: its
# dependency gates offboarding tenants off that path entirely (deliberate —
# the route is not a recovery path), and it requires membership in the
# target tenant. The only HTTP route that reaches transition() for a
# matured offboarding tenant is the platform-admin break-glass route
# PATCH /platform/admin/tenants/{id}/status, so the ASGI tests go through
# it, with a one-shot capability seeded in a fake Redis the way
# test_break_glass_redis.py seeds them. The caller's own tenant stays
# active, so the lifecycle gate never fires on the caller's context; the
# target tenant is a second, matured offboarding tenant.
from collections.abc import AsyncIterator  # noqa: E402

import pytest as _pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core import break_glass as _bg  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.identity.deps import AuthedUser as _AuthedUser  # noqa: E402
from app.modules.identity.deps import get_current_user, get_db  # noqa: E402


@_pytest.fixture
async def _fake_redis() -> AsyncIterator:
    from fakeredis.aioredis import FakeRedis

    client = FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


def _app_as_platform_admin(db, tenant_ctx) -> FastAPI:
    app = create_app()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db

    async def _user() -> _AuthedUser:
        return _AuthedUser(
            id=tenant_ctx.user.id,
            tenant_id=tenant_ctx.tenant_id,
            role_code="owner",
            is_platform_admin=True,
            is_active=True,
        )

    app.dependency_overrides[get_current_user] = _user
    return app


async def _http(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _seed_capability(fake_redis, *, tenant_id, user_id) -> str:
    """Store a one-shot capability exactly the way break_glass() does."""
    import json as _json

    token = f"cap-{uuid.uuid4().hex}"
    payload = _json.dumps(
        {
            "tenant_id": str(tenant_id),
            "user_id": str(user_id),
            "action": "tenant_status_change",
            "resource_type": "tenant",
            "resource_id": str(tenant_id),
            "reason": "Tests-M2: matured offboarding deletion over HTTP",
            "expires_at": "2099-01-01T00:00:00+00:00",
        }
    )
    await fake_redis.set(_bg._capability_key(token), payload, ex=_bg.CAPABILITY_TTL_MINUTES * 60)
    return token


async def _matured_offboarding_target(db) -> uuid.UUID:
    _user, tenant = await _register(db, slug_prefix="m2")
    await _enter_offboarding(db, tenant.id)
    await _set_deletion_scheduled_at(db, tenant.id, when=datetime.now(UTC) - timedelta(days=1))
    return tenant.id


async def _admin_status_patch(
    db, tenant_ctx, monkeypatch, fake_redis, target_id, *, waive: str | None
) -> tuple[int, dict]:
    # Production sets this GUC in get_current_user (deps.py) from the DB
    # user row; the ASGI override bypasses that, so set it the same way
    # here — without it the caller's session cannot even read the target
    # tenant's row through RLS. Session-level (not SET LOCAL): the test
    # session runs with join_transaction_mode="create_savepoint", and a
    # SET LOCAL value reverts at the first savepoint boundary — long
    # before the request's audit INSERT needs it.
    await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', false)"))
    monkeypatch.setattr("app.core.break_glass.get_redis", lambda: fake_redis)
    token = await _seed_capability(fake_redis, tenant_id=target_id, user_id=tenant_ctx.user.id)
    app = _app_as_platform_admin(db, tenant_ctx)
    params = {"status": "deleted", "reason": "retention window over"}
    if waive is not None:
        params["waive_export"] = waive
    async with await _http(app) as client:
        resp = await client.patch(
            f"/api/v1/platform/admin/tenants/{target_id}/status",
            params=params,
            headers={"x-break-glass-token": token},
        )
    return resp.status_code, resp.json()


async def test_admin_route_409_over_http_without_export_or_waive(
    db, tenant_ctx, monkeypatch, _fake_redis, app_sessions_on_test_connection
) -> None:
    """Tests-M2: window elapsed, no export, no waive → 409 over real HTTP,
    and the tenant is still there in offboarding afterwards."""
    target_id = await _matured_offboarding_target(db)
    status, body = await _admin_status_patch(
        db, tenant_ctx, monkeypatch, _fake_redis, target_id, waive=None
    )
    assert status == 409, body
    row = (await db.execute(select(Tenant).where(Tenant.id == target_id))).scalar_one()
    assert row.lifecycle_state == "offboarding"


async def test_admin_route_200_with_waive_export_true(
    db, tenant_ctx, monkeypatch, _fake_redis, app_sessions_on_test_connection
) -> None:
    """Tests-M2: the same call with ?waive_export=true succeeds — the
    tenant is deleted and the response carries the after-image."""
    target_id = await _matured_offboarding_target(db)
    status, body = await _admin_status_patch(
        db, tenant_ctx, monkeypatch, _fake_redis, target_id, waive="true"
    )
    assert status == 200, body
    assert body["lifecycle_state"] == "deleted"
    assert (
        await db.execute(select(Tenant).where(Tenant.id == target_id))
    ).scalar_one_or_none() is None


async def test_admin_route_400_on_waive_export_yes_and_token_survives(
    db, tenant_ctx, monkeypatch, _fake_redis, app_sessions_on_test_connection
) -> None:
    """Tests-M2 / Sec-L1: ?waive_export=yes is a 400, not a silent coerce —
    and the request validation runs BEFORE the capability is consumed, so
    the one-shot token is still valid afterwards."""
    target_id = await _matured_offboarding_target(db)
    await db.execute(text("SELECT set_config('app.is_platform_admin', 'true', false)"))
    monkeypatch.setattr("app.core.break_glass.get_redis", lambda: _fake_redis)
    token = await _seed_capability(_fake_redis, tenant_id=target_id, user_id=tenant_ctx.user.id)
    app = _app_as_platform_admin(db, tenant_ctx)
    async with await _http(app) as client:
        resp = await client.patch(
            f"/api/v1/platform/admin/tenants/{target_id}/status",
            params={"status": "deleted", "reason": "retention window over", "waive_export": "yes"},
            headers={"x-break-glass-token": token},
        )
    assert resp.status_code == 400, resp.text
    # This app maps ValidationError to 400 (not FastAPI's 422): the
    # handler's error envelope carries the validation_error code.
    assert await _fake_redis.exists(_bg._capability_key(token)) == 1
    row = (await db.execute(select(Tenant).where(Tenant.id == target_id))).scalar_one()
    assert row.lifecycle_state == "offboarding"
