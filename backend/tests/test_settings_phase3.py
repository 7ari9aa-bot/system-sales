"""Settings-system Phase 3 (scopes & roles): the pins for the new model.

Each test here is a behaviour the map asked for, with the branch it proves:

- D25: an invite without an explicit role assigns ``cashier`` — on main the
  seed has no such role, so the same call raised
  ``ValidationError("unknown role: cashier")``. The failing-first proof is the
  same assertion run against the base clone (see the report).
- Cashier: the till role can sell (orders:read/write) and cannot do
  owner-only work (settings writes, billing writes, the roles matrix).
- G4: ``billing_manager`` can write billing and nothing else — no settings
  writes, no orders.
- G1: the workspace settings object — PUT/GET round-trip, workspace beats
  the store's own row in ``organization_config``, reset reverts, a key
  outside the workspace set is a 400.
- D20: a member who holds only a workspace grant (no legacy ``tenant_users``
  mirror row) can still write their own user-scoped preference.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.errors import PermissionDeniedError
from app.core.organization_settings import organization_config
from app.main import create_app
from app.modules.identity.deps import (
    AuthedUser,
    TenantContext,
    get_db,
    get_tenant_ctx,
    require_permission,
)
from app.modules.identity.models import (
    Permission,
    Role,
    User,
    WorkspaceMembership,
    role_permissions,
)
from app.modules.identity.service import TenantService
from app.modules.settings.models import WorkspaceSetting
from app.modules.settings.registry import Scope
from app.modules.settings.service import SettingsService
from tests.security.test_role_authz_matrix import _ctx_for, _status_for

CASHIER_EMAIL_DOMAIN = "matrix-test.com"


def _order_body() -> dict:
    """A minimal valid order body: the gate, not the handler, is under test."""
    return {
        "customer_id": str(uuid.uuid4()),
        "items": [{"variant_id": str(uuid.uuid4()), "quantity": 1}],
    }


async def _db_permission_codes(db, role_code: str) -> set[str]:
    role = (await db.execute(select(Role).where(Role.code == role_code))).scalar_one()
    rows = (
        await db.execute(
            select(Permission.code)
            .join(role_permissions, role_permissions.c.permission_id == Permission.id)
            .where(role_permissions.c.role_id == role.id)
        )
    ).all()
    return {code for (code,) in rows}


async def _matrix_ctx(db, tenant_ctx, role_code: str) -> TenantContext:
    perms = await _db_permission_codes(db, role_code)
    return TenantContext(
        session=db,
        user=AuthedUser(
            id=tenant_ctx.user.id,
            tenant_id=tenant_ctx.tenant_id,
            role_code=role_code,
            is_platform_admin=False,
            is_active=True,
        ),
        tenant_id=tenant_ctx.tenant_id,
        role_code=role_code,
        permission_codes=perms,
    )


def _app(db, ctx: TenantContext | None):
    app = create_app()

    async def _session():
        yield db

    app.dependency_overrides[get_db] = _session
    if ctx is not None:
        app.dependency_overrides[get_tenant_ctx] = lambda: ctx
    return app


async def _client(db, tenant_ctx, role_code: str):
    ctx = await _matrix_ctx(db, tenant_ctx, role_code)
    app = _app(db, ctx)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


# --- D25: the cashier role ---------------------------------------------------


async def test_invite_without_a_role_assigns_cashier(db, tenant_ctx) -> None:
    """The default new-member role is cashier, and it now exists to be assigned.

    On main this raised ``ValidationError("unknown role: cashier")`` — the
    seed had no cashier role while ``team.default_role`` defaulted to it.
    """
    invitation = await TenantService.invite(
        db,
        tenant_id=tenant_ctx.tenant_id,
        email=f"new-{uuid.uuid4().hex[:10]}@{CASHIER_EMAIL_DOMAIN}",
        role_code=None,
        invited_by=tenant_ctx.user.id,
        inviter_role_code="owner",
    )
    assert invitation.status == "pending"
    cashier = (await db.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    assert invitation.role_id == cashier.id


async def test_invite_with_an_explicit_cashier_role_assigns_cashier(db, tenant_ctx) -> None:
    invitation = await TenantService.invite(
        db,
        tenant_id=tenant_ctx.tenant_id,
        email=f"cash-{uuid.uuid4().hex[:10]}@{CASHIER_EMAIL_DOMAIN}",
        role_code="cashier",
        invited_by=tenant_ctx.user.id,
        inviter_role_code="owner",
    )
    assert invitation.status == "pending"
    cashier = (await db.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    assert invitation.role_id == cashier.id


# --- cashier / billing_manager gates (stub session: 500 = the gate let them in) ---


async def test_cashier_can_use_pos_paths_but_not_owner_actions(db, tenant_ctx) -> None:
    """Sell: yes. Settings, billing and the roles matrix: no.

    The orders routes carry a router-level sales gate (``workspace_gate``
    on ``retail.core``) that refuses EVERY caller under the stub session the
    matrix harness uses — so the POS half is proven at the permission gate
    itself (``require_permission`` against the cashier's real DB grant),
    and the owner-only half through the stub harness, where 403 is the
    gate refusing.
    """
    cashier_ctx = await _matrix_ctx(db, tenant_ctx, "cashier")
    # The till grants: orders:read + orders:write are in the cashier set.
    await require_permission("orders:read")(cashier_ctx)
    await require_permission("orders:write")(cashier_ctx)
    # And no till override: pos:override is deliberately NOT in the cashier grant.
    for code in ("settings:write", "billing:write", "pos:override"):
        with pytest.raises(PermissionDeniedError):
            await require_permission(code)(cashier_ctx)
    assert "pos:override" not in cashier_ctx.permission_codes

    # Owner-only work, through the stub harness: the roles matrix, a settings
    # write, a billing write.
    app = create_app()
    cashier = _ctx_for("cashier")
    assert await _status_for(app, cashier, "GET", "/api/v1/roles/matrix") == 403
    assert (
        await _status_for(
            app, cashier, "PUT", "/api/v1/settings/organization.brand_color", {"value": "#2563EB"}
        )
        == 403
    )
    assert await _status_for(app, cashier, "POST", "/api/v1/billing/start-trial", {}) == 403


async def test_billing_manager_writes_billing_and_nothing_else(db, tenant_ctx) -> None:
    """Billing read + write, and the gate stops there: no settings, no orders."""
    app = create_app()
    manager = _ctx_for("billing_manager")
    usage_status = await _status_for(
        app, manager, "POST", "/api/v1/billing/usage", {"feature": "ai_calls", "quantity": "1"}
    )
    assert usage_status != 403, ("billing_manager must write billing", usage_status)
    trial_status = await _status_for(app, manager, "POST", "/api/v1/billing/start-trial", {})
    assert trial_status != 403, ("billing_manager must start a trial", trial_status)
    assert (
        await _status_for(
            app, manager, "PUT", "/api/v1/settings/organization.brand_color", {"value": "#2563EB"}
        )
        == 403
    )
    # The orders POST is also a 403 under the stub, but for the wrong reason
    # (the router-level sales gate refuses every stub caller); pin the real
    # reason at the permission gate instead: no orders:write in the grant.
    assert await _status_for(app, manager, "POST", "/api/v1/orders", _order_body()) == 403
    billing_ctx = await _matrix_ctx(db, tenant_ctx, "billing_manager")
    with pytest.raises(PermissionDeniedError):
        await require_permission("orders:write")(billing_ctx)
    with pytest.raises(PermissionDeniedError):
        await require_permission("settings:write")(billing_ctx)


# --- G1: the workspace settings object ---------------------------------------


async def test_workspace_settings_round_trip(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    """PUT a workspace key, GET it back, resolve it through the engine."""
    async with await _client(db, tenant_ctx, "owner") as client:
        got = await client.get("/api/v1/settings/workspace")
        assert got.status_code == 200, got.text
        body = got.json()
        assert set(body) == {
            "organization.default_language",
            "organization.brand_color",
            "organization.fiscal_year_start_month",
            "business.vertical",
        }
        # Labels ride with the definitions — the page needs no i18n keys.
        assert body["organization.brand_color"]["definition"]["label_en"] == "Brand Color"

        put = await client.put(
            "/api/v1/settings/workspace/organization.brand_color",
            json={"value": "#2563EB"},
        )
        assert put.status_code == 200, put.text
        assert put.json()["value"] == "#2563EB"
        assert put.json()["scope"] == "workspace"

        again = await client.get("/api/v1/settings/workspace")
        assert again.json()["organization.brand_color"]["value"] == "#2563EB"

        # A key outside the workspace set is a 400, not a silent tenant write.
        refused = await client.put(
            "/api/v1/settings/workspace/team.default_role", json={"value": "manager"}
        )
        assert refused.status_code == 400, refused.text

        # An invalid value is refused by the registry validation.
        bad = await client.put(
            "/api/v1/settings/workspace/organization.default_language", json={"value": "xx"}
        )
        assert bad.status_code == 400, bad.text

        # Reset reverts to the inherited value.
        reset = await client.delete("/api/v1/settings/workspace/organization.brand_color")
        assert reset.status_code == 200, reset.text
        assert reset.json()["deleted"] is True
        reverted = await client.get("/api/v1/settings/workspace")
        brand = reverted.json()["organization.brand_color"]
        assert brand["is_default"] is True
        assert brand["value"] == ""


async def test_workspace_value_beats_the_store_row_in_organization_config(db, tenant_ctx) -> None:
    """Inheritance is workspace -> store: a workspace colour wins over the
    store's own row, and a store with no workspace row keeps its own."""
    svc = SettingsService(db, tenant_ctx.tenant_id)
    await svc.set(
        "organization.brand_color",
        "#111111",
        scope=Scope.TENANT,
        user_id=tenant_ctx.user.id,
        permissions={"settings:write"},
    )
    # The workspace row, written straight to the new store.
    db.add(
        WorkspaceSetting(
            workspace_id=tenant_ctx.tenant.workspace_id,
            key="organization.brand_color",
            value={"v": "#2563EB"},
            updated_by=tenant_ctx.user.id,
        )
    )
    await db.flush()

    config = await organization_config(db, tenant_ctx.tenant_id)
    assert config["brand_color"] == "#2563EB"

    # The engine agrees: resolving at workspace scope finds the workspace row.
    # The scope_id is the workspace itself — resolve() raises UnknownScopeError
    # without it, because a workspace resolve is meaningless unscoped.
    resolved = await svc.resolve(
        "organization.brand_color",
        scope=Scope.WORKSPACE,
        scope_id=tenant_ctx.tenant.workspace_id,
    )
    assert resolved.value == "#2563EB"
    assert resolved.scope == Scope.WORKSPACE.value


async def test_workspace_history_is_recorded(
    db, tenant_ctx, app_sessions_on_test_connection
) -> None:
    async with await _client(db, tenant_ctx, "owner") as client:
        put = await client.put(
            "/api/v1/settings/workspace/business.vertical",
            json={"value": "apparel", "reason": "phase 3 check"},
        )
        assert put.status_code == 200, put.text
        history = await client.get(
            "/api/v1/settings/workspace/history", params={"key": "business.vertical"}
        )
        assert history.status_code == 200, history.text
        rows = history.json()
        assert len(rows) == 1
        assert rows[0]["key"] == "business.vertical"
        assert rows[0]["new_value"] == "apparel"
        assert rows[0]["action"] == "set"
        assert rows[0]["scope"] == "workspace"


# --- D20: a workspace-only member's own preference ---------------------------


async def test_workspace_only_member_can_write_their_own_preference(db, tenant_ctx) -> None:
    """A member who holds only a workspace grant — no legacy ``tenant_users``
    mirror row — can still write their own user-scoped preference.

    Before the scope-graph fix this 404'd: ``_exists`` only looked at the
    mirror table, so a workspace-only member was not a scope entity at all.
    """
    cashier = (await db.execute(select(Role).where(Role.code == "cashier"))).scalar_one()
    member = User(
        email=f"ws-only-{uuid.uuid4().hex[:10]}@{CASHIER_EMAIL_DOMAIN}",
        password_hash="not-a-real-hash",
        full_name="Workspace Only",
    )
    db.add(member)
    await db.flush()
    db.add(
        WorkspaceMembership(
            workspace_id=tenant_ctx.tenant.workspace_id,
            user_id=member.id,
            tenant_id=tenant_ctx.tenant_id,
            role_id=cashier.id,
        )
    )
    await db.flush()

    svc = SettingsService(db, tenant_ctx.tenant_id)
    row = await svc.set(
        "notifications.order_received",
        True,
        scope=Scope.USER,
        scope_id=member.id,
        user_id=member.id,
        permissions=set(),
    )
    assert row.key == "notifications.order_received"
    resolved = await svc.resolve(
        "notifications.order_received", scope=Scope.USER, scope_id=member.id
    )
    assert resolved.value is True
