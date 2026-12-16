"""fe2026120315 — finish the workspace-model inversion.

Proves, against a real Postgres with RLS enforced:
(a) a workspace member with NO tenant_users row runs with the permissions
    of their workspace role (and the workspace grant wins when the two
    disagree);
(b) standalone workspace creation via the new HTTP route;
(c) list/get visibility for adopted workspaces;
(d) the one-workspace-per-store constraint is enforced (a tenant row with
    no workspace is refused at commit).

Plus the write-path sync that keeps the two grants from diverging:
set_member_role lands on the workspace grant, remove_member drops it, and
location grants accept a workspace-only member.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.db import bind_tenant
from app.core.errors import PermissionDeniedError
from app.core.security import hash_password
from app.main import create_app
from app.modules.identity.deps import (
    AuthedUser,
    TenantContext,
    default_tenant_for_user,
    get_current_user,
    get_db,
    get_tenant_ctx,
    resolve_effective_membership,
)
from app.modules.identity.models import (
    Location,
    Role,
    TenantUser,
    User,
    Workspace,
    WorkspaceMembership,
)
from app.modules.identity.services import hierarchy as hierarchy_svc
from app.modules.identity.services.auth import AuthService
from app.modules.identity.services.tenant import TenantService
from app.modules.identity.services.workspace import WorkspaceService

ALL_PERMS = {"settings:read", "settings:write"}


def _fake_request(path: str = "/api/v1/orders") -> SimpleNamespace:
    return SimpleNamespace(url=SimpleNamespace(path=path), state=SimpleNamespace())


async def _role(db: AsyncSession, code: str) -> Role:
    return (await db.execute(sa.select(Role).where(Role.code == code))).scalar_one()


async def _member_user(
    db: AsyncSession, *, email_prefix: str, is_platform_admin: bool = False
) -> User:
    """A user with a real password hash and NO tenant_users row anywhere."""
    user = User(
        email=f"{email_prefix}-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Workspace Member",
        is_platform_admin=is_platform_admin,
    )
    db.add(user)
    await db.flush()
    return user


async def _grant(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    role_code: str,
    tenant_id: uuid.UUID,
    is_default: bool = False,
) -> WorkspaceMembership:
    """A workspace grant with no tenant_users row behind it (the (a) case)."""
    role = await _role(db, role_code)
    grant = WorkspaceMembership(
        workspace_id=workspace_id,
        user_id=user_id,
        tenant_id=tenant_id,
        role_id=role.id,
        is_default=is_default,
    )
    db.add(grant)
    await db.flush()
    return grant


async def _owning_workspace(db: AsyncSession, tenant_ctx) -> Workspace:
    ws_id = tenant_ctx.tenant.workspace_id
    assert ws_id is not None, "tenant_ctx tenant has no owning workspace"
    return (await db.execute(sa.select(Workspace).where(Workspace.id == ws_id))).scalar_one()


# ------------------------------------------------------------- (a) RBAC ----


async def test_workspace_member_without_tenant_row_has_workspace_role_permissions(
    db: AsyncSession, tenant_ctx
) -> None:
    """The inversion's core promise: no tenant_users row, still staff powers.

    Fails on the pre-0315 code with "not a member of this tenant" — the old
    build_tenant_context read the role from tenant_users only.
    """
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-staff")
    await _grant(
        db, workspace_id=ws.id, user_id=member.id, role_code="staff", tenant_id=tenant_ctx.tenant_id
    )

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)

    assert ctx.role_code == "staff"
    assert "orders:write" in ctx.permission_codes
    assert "customers:read" in ctx.permission_codes
    # Staff has no settings powers at all — the grant is the staff role, not
    # a silent widening to the tenant owner's.
    assert "settings:read" not in ctx.permission_codes
    assert "settings:write" not in ctx.permission_codes
    assert "finance:read" not in ctx.permission_codes


async def test_workspace_member_with_manager_grant_gets_manager_permissions(
    db: AsyncSession, tenant_ctx
) -> None:
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-manager")
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)

    assert ctx.role_code == "manager"
    assert "settings:read" in ctx.permission_codes
    assert "settings:write" not in ctx.permission_codes
    assert "billing:write" not in ctx.permission_codes


async def test_workspace_grant_wins_when_the_two_memberships_disagree(
    db: AsyncSession, tenant_ctx
) -> None:
    """Divergence is resolved in favour of the source of truth.

    The member is staff in the legacy tenant_users row but manager on the
    workspace grant: the request runs as manager. (The fe2026120315 backfill
    makes the two agree for existing rows; only a later manual edit can
    split them, and then the workspace grant must win.)
    """
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-diverged")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)

    assert ctx.role_code == "manager"
    assert "settings:read" in ctx.permission_codes


async def test_user_with_neither_grant_is_still_refused(db: AsyncSession, tenant_ctx) -> None:
    member = await _member_user(db, email_prefix="ws-nobody")
    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    with pytest.raises(PermissionDeniedError, match="not a member of this tenant"):
        await get_tenant_ctx(_fake_request(), db, user)


async def test_legacy_tenant_member_without_workspace_grant_keeps_access(
    db: AsyncSession, tenant_ctx
) -> None:
    """The fallback: a tenant_users row with no workspace grant still works.

    Rows the backfill could not see (written while the old code was live, or
    by a test that only wrote the legacy row) keep their old behaviour
    instead of locking the member out.
    """
    member = await _member_user(db, email_prefix="ws-legacy")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()

    role_id, role_code, is_member = await resolve_effective_membership(
        session=db, user_id=member.id, tenant_id=tenant_ctx.tenant_id
    )
    assert is_member and role_code == "staff" and role_id == staff.id

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)
    assert ctx.role_code == "staff"
    assert "orders:write" in ctx.permission_codes


# ------------------------------------------- (a2) login / list / switch ----


async def test_workspace_only_member_logs_in_to_their_workspace_store(
    db: AsyncSession, tenant_ctx
) -> None:
    """Login's default-tenant resolution reads the workspace grant too."""
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-login")
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="staff",
        tenant_id=tenant_ctx.tenant_id,
        is_default=True,
    )

    assert await default_tenant_for_user(db, user_id=member.id) == tenant_ctx.tenant_id

    pair, user, tenant_id = await AuthService.login(
        db, email=member.email, password="secret-password"
    )
    assert tenant_id == tenant_ctx.tenant_id
    assert user.id == member.id
    assert pair.access_token


async def test_list_for_user_and_switcher_include_workspace_only_stores(
    db: AsyncSession, tenant_ctx
) -> None:
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-list")
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )

    tenants = await TenantService.list_for_user(db, member.id)
    assert [(t.id, code) for t, code in tenants] == [(tenant_ctx.tenant_id, "manager")]

    listed = await WorkspaceService.memberships(db, member.id)
    assert [row["id"] for row in listed] == [tenant_ctx.tenant_id]
    assert listed[0]["role_code"] == "manager"


async def test_switch_tenant_accepts_a_workspace_only_member(db: AsyncSession, tenant_ctx) -> None:
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-switch")
    await _grant(
        db, workspace_id=ws.id, user_id=member.id, role_code="staff", tenant_id=tenant_ctx.tenant_id
    )

    pair, _user, tenant_id = await AuthService.login(
        db, email=member.email, password="secret-password"
    )
    assert tenant_id == tenant_ctx.tenant_id

    switched = await AuthService.switch_tenant(
        db, user=member, tenant_id=tenant_ctx.tenant_id, refresh_token=pair.refresh_token
    )
    assert switched.access_token
    assert switched.refresh_token != pair.refresh_token


# ------------------------------------------------ (b) standalone route ----


def _app_with_user(db: AsyncSession, user: AuthedUser | None) -> FastAPI:
    app = create_app()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    if user is not None:

        async def _user() -> AuthedUser:
            return user

        app.dependency_overrides[get_current_user] = _user
    return app


async def _http(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_standalone_workspace_created_via_http_route(db: AsyncSession, tenant_ctx) -> None:
    """POST /hierarchy/workspaces/standalone: no tenant context needed."""
    caller = AuthedUser(id=tenant_ctx.user.id, tenant_id=None, role_code=None)
    app = _app_with_user(db, caller)
    slug = f"standalone-{uuid.uuid4().hex[:8]}"
    async with await _http(app) as client:
        created = await client.post(
            "/api/v1/hierarchy/workspaces/standalone",
            json={"name": "Brand New Org", "slug": slug},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["slug"] == slug
        assert body["tenant_id"] is None
        assert body["name"] == "Brand New Org"

        # The caller owns it: the owner grant landed in the same flush.
        grant = (
            await db.execute(
                sa.select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == uuid.UUID(body["id"]),
                    WorkspaceMembership.user_id == tenant_ctx.user.id,
                )
            )
        ).scalar_one_or_none()
        assert grant is not None
        owner = await _role(db, "owner")
        assert grant.role_id == owner.id

        # A duplicate standalone slug is a 409, not a second workspace.
        again = await client.post(
            "/api/v1/hierarchy/workspaces/standalone",
            json={"name": "Brand New Org 2", "slug": slug},
        )
        assert again.status_code == 409


async def test_standalone_workspace_appears_in_the_switcher(db: AsyncSession, tenant_ctx) -> None:
    """UX-M2 (round 5): a created standalone workspace appears in
    GET /workspaces — the switcher — with its own id, so the creator can
    enter it (resolve_scope accepts standalone workspaces by that id)."""
    caller = AuthedUser(id=tenant_ctx.user.id, tenant_id=None, role_code=None)
    app = _app_with_user(db, caller)
    slug = f"switcher-{uuid.uuid4().hex[:8]}"
    async with await _http(app) as client:
        created = await client.post(
            "/api/v1/hierarchy/workspaces/standalone",
            json={"name": "Switcher Org", "slug": slug},
        )
        assert created.status_code == 201, created.text
        ws_id = created.json()["id"]

        listed = await client.get(
            "/api/v1/workspaces",
            # get_tenant_ctx needs a tenant context even though the list
            # itself is not scoped to it — the caller's own (active) tenant.
            headers={"x-tenant-id": str(tenant_ctx.tenant_id)},
        )
        assert listed.status_code == 200, listed.text
        entries = listed.json()
        match = [e for e in entries if e["id"] == ws_id]
        assert match, f"standalone workspace {ws_id} missing from switcher: {entries}"
        assert match[0]["role_code"] == "owner"


async def test_standalone_workspace_blank_name_is_rejected() -> None:
    """UX-L5 (round 5): a whitespace-only standalone workspace name is
    stripped server-side and fails validation — it never becomes a
    nameless workspace."""
    from pydantic import ValidationError as PydanticValidationError

    from app.modules.identity.schemas import WorkspaceCreate

    with pytest.raises(PydanticValidationError):
        WorkspaceCreate(name="   ", slug="blank-name")


async def test_standalone_workspace_route_requires_auth(db: AsyncSession, tenant_ctx) -> None:
    app = _app_with_user(db, None)
    async with await _http(app) as client:
        resp = await client.post(
            "/api/v1/hierarchy/workspaces/standalone",
            json={"name": "Nope", "slug": f"nope-{uuid.uuid4().hex[:8]}"},
        )
        assert resp.status_code == 401


async def test_standalone_slug_duplicate_owned_by_another_user_is_still_409(
    db: AsyncSession, tenant_ctx
) -> None:
    """The slug check only sees workspaces RLS lets the caller see, so a
    slug another user already owns would slip past it — the partial unique
    index (fe2026120315) catches it, and the service turns it into a 409
    instead of a 500."""
    slug = f"shared-{uuid.uuid4().hex[:8]}"
    stranger = await _member_user(db, email_prefix="ws-other-owner")
    # The service writes the owner grant under the caller's GUC, so bind the
    # stranger as the acting user for this direct service call (the route
    # does the same bind for its caller).
    await db.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(stranger.id)}
    )
    await hierarchy_svc.HierarchyService.create_standalone_workspace(
        db, name="Theirs", slug=slug, owner_user_id=stranger.id
    )

    caller = AuthedUser(id=tenant_ctx.user.id, tenant_id=None, role_code=None)
    app = _app_with_user(db, caller)
    async with await _http(app) as client:
        resp = await client.post(
            "/api/v1/hierarchy/workspaces/standalone",
            json={"name": "Mine", "slug": slug},
        )
        assert resp.status_code == 409, resp.text


# ------------------------------------------- (c) adopted-workspace visibility


async def test_list_and_get_show_adopted_workspaces(
    db: AsyncSession, tenant_ctx, make_tenant
) -> None:
    """A workspace born in another tenant, adopted via tenants.workspace_id,
    is listed and readable by its members — and invisible without the grant."""
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}", name="Other")
    # The foreign workspace is the other tenant's provisioned Main workspace
    # (make_tenant creates it); adopting means pointing our tenant at it.
    foreign_ws_id = other.workspace_id
    assert foreign_ws_id is not None
    # No fetch: under the caller's tenant GUC the foreign workspace row is
    # RLS-invisible until the tenant adopts it, so only its id is used.
    member = await _member_user(db, email_prefix="ws-adopted")

    # Not adopted yet: the foreign workspace is invisible to this tenant.
    listed = await hierarchy_svc.HierarchyService.list_workspaces(
        db, tenant_ctx.tenant_id, user_id=member.id
    )
    assert foreign_ws_id not in [w.id for w in listed]
    with pytest.raises(Exception, match="workspace not found"):
        await hierarchy_svc.HierarchyService.get_workspace(
            db, tenant_ctx.tenant_id, foreign_ws_id, user_id=member.id
        )

    # Adopt it: this tenant becomes one of its stores. The grant is written
    # AFTER the adoption — the membership WITH CHECK only admits a grant on a
    # workspace the bound tenant owns (born here or adopted), so a grant
    # written before the adoption would be refused by RLS.
    tenant_ctx.tenant.workspace_id = foreign_ws_id
    await db.flush()
    await _grant(
        db,
        workspace_id=foreign_ws_id,
        user_id=member.id,
        role_code="staff",
        tenant_id=tenant_ctx.tenant_id,
    )

    listed = await hierarchy_svc.HierarchyService.list_workspaces(
        db, tenant_ctx.tenant_id, user_id=member.id
    )
    assert foreign_ws_id in [w.id for w in listed]
    got = await hierarchy_svc.HierarchyService.get_workspace(
        db, tenant_ctx.tenant_id, foreign_ws_id, user_id=member.id
    )
    assert got.id == foreign_ws_id

    # A member of nothing in that workspace still cannot see it.
    stranger = await _member_user(db, email_prefix="ws-stranger")
    listed = await hierarchy_svc.HierarchyService.list_workspaces(
        db, tenant_ctx.tenant_id, user_id=stranger.id
    )
    assert foreign_ws_id not in [w.id for w in listed]
    with pytest.raises(Exception, match="workspace not found"):
        await hierarchy_svc.HierarchyService.get_workspace(
            db, tenant_ctx.tenant_id, foreign_ws_id, user_id=stranger.id
        )


async def test_adopted_workspace_visible_over_http(
    db: AsyncSession, tenant_ctx, make_tenant
) -> None:
    """The GET /hierarchy/workspaces list offers the adopted workspace, so the
    switcher never offers a workspace the next request would 403 on."""
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}", name="Other")
    foreign_ws_id = other.workspace_id
    assert foreign_ws_id is not None
    tenant_ctx.tenant.workspace_id = foreign_ws_id
    await db.flush()

    member = await _member_user(db, email_prefix="ws-adopted-http")
    await _grant(
        db,
        workspace_id=foreign_ws_id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )
    # The member also needs the tenant context to call the list: give them
    # the manager role on the store's workspace via the grant above, then
    # build the request context from it.
    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)
    assert ctx.role_code == "manager"

    app = create_app()

    async def _ctx() -> TenantContext:
        return ctx

    from app.modules.identity.deps import get_tenant_ctx as _get_tenant_ctx

    app.dependency_overrides[_get_tenant_ctx] = _ctx
    async with await _http(app) as client:
        listed = await client.get("/api/v1/hierarchy/workspaces")
        assert listed.status_code == 200, listed.text
        ids = [w["id"] for w in listed.json()["items"]]
        assert str(foreign_ws_id) in ids


# ------------------------------------------------ (d) one workspace/store ---


async def test_tenants_workspace_id_is_not_nullable_in_the_database(db_url) -> None:
    """The constraint, read off the live schema rather than the model."""
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    try:
        async with engine.connect() as conn:
            nullable = (
                await conn.execute(
                    sa.text(
                        "SELECT is_nullable FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'tenants' "
                        "AND column_name = 'workspace_id'"
                    )
                )
            ).scalar_one()
            assert nullable == "NO"
    finally:
        await engine.dispose()


async def test_tenant_without_a_workspace_is_refused_at_commit(db_url) -> None:
    """A tenant row with no workspace cannot commit — the invariant the
    whole inversion rests on. Uses its own engine and a real COMMIT (the
    per-test transaction rolls back, so it could never fire there)."""
    engine = create_async_engine(db_url, connect_args={"statement_cache_size": 0})
    try:
        # The refusal: NULL workspace_id.
        async with engine.begin() as conn:
            await conn.execute(
                sa.text(
                    "INSERT INTO tenants (id, slug, name, workspace_id) "
                    "VALUES (:id, :slug, :name, NULL)"
                ),
                {
                    "id": uuid.uuid4(),
                    "slug": f"nowhere-{uuid.uuid4().hex[:8]}",
                    "name": "Nowhere",
                },
            )
        raise AssertionError("a workspace-less tenant committed")
    except AssertionError:
        raise
    except Exception as exc:  # noqa: BLE001 — the commit itself must refuse
        # Tests-L4 (round 5): assert the exception TYPE, not the message
        # text — Postgres wording ("null value in column ...") is not a
        # contract, and the test broke on rewording. The NOT NULL violation
        # surfaces as IntegrityError through SQLAlchemy.
        assert isinstance(exc, sa.exc.IntegrityError), type(exc).__name__
    finally:
        await engine.dispose()

    # The positive control — a tenant WITH a workspace commits fine — needs
    # no separate engine: every test using tenant_ctx or make_tenant already
    # flushes such a tenant inside its (rolled-back) transaction. Doing it
    # here on a committing engine would also strand the rows: the cleanup
    # DELETEs run as sales_app with no GUCs bound, so RLS matches zero
    # rows and the "cleaned" tenant survives (found the hard way: two
    # "Somewhere" tenants left behind by an earlier version of this test,
    # plus the Main workspaces the migration backfill then provisioned
    # for them).


# -------------------------------------------- write-path sync (no drift) ---


async def test_set_member_role_syncs_the_workspace_grant(db: AsyncSession, tenant_ctx) -> None:
    """An owner changing a member's role moves the workspace grant too."""
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-rolechange")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()
    await _grant(
        db, workspace_id=ws.id, user_id=member.id, role_code="staff", tenant_id=tenant_ctx.tenant_id
    )

    await TenantService.set_member_role(
        db,
        tenant_id=tenant_ctx.tenant_id,
        user_id=member.id,
        role_code="manager",
        actor_role_code="owner",
    )

    grant = (
        await db.execute(
            sa.select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == member.id,
            )
        )
    ).scalar_one()
    manager = await _role(db, "manager")
    assert grant.role_id == manager.id

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)
    assert ctx.role_code == "manager"


async def test_platform_admin_demote_syncs_the_workspace_grant(
    db: AsyncSession, tenant_ctx
) -> None:
    """Security H2 (round 5): a NON-owner actor's role change reaches the
    workspace grant too. A platform admin demotes a manager to staff — the
    grant moves (it used to stay manager, so the demotion never took
    effect: resolve_effective_membership reads the grant first)."""
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-demoted")
    manager = await _role(db, "manager")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=manager.id))
    await db.flush()
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )
    admin = await _member_user(db, email_prefix="ws-admin", is_platform_admin=True)

    await TenantService.set_member_role(
        db,
        tenant_id=tenant_ctx.tenant_id,
        user_id=member.id,
        role_code="staff",
        actor_role_code=None,
        actor_is_platform_admin=True,
        actor_user_id=admin.id,
    )

    grant = (
        await db.execute(
            sa.select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == member.id,
            )
        )
    ).scalar_one()
    staff = await _role(db, "staff")
    assert grant.role_id == staff.id

    user = AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None)
    ctx = await get_tenant_ctx(_fake_request(), db, user)
    assert ctx.role_code == "staff"


async def test_manager_role_change_mints_the_missing_workspace_grant(
    db: AsyncSession, tenant_ctx
) -> None:
    """Security H2 (round 5): a manager's role change syncs through the
    narrow SECURITY DEFINER helper, and mints the grant when the member
    has only a legacy row. Before the fix the sync was owner-gated, so no
    grant row appeared at all."""
    ws = await _owning_workspace(db, tenant_ctx)
    manager_user = await _member_user(db, email_prefix="ws-mgr")
    manager = await _role(db, "manager")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=manager_user.id, role_id=manager.id))
    await db.flush()
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=manager_user.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )
    member = await _member_user(db, email_prefix="ws-minted")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()

    await TenantService.set_member_role(
        db,
        tenant_id=tenant_ctx.tenant_id,
        user_id=member.id,
        role_code="staff",
        actor_role_code="manager",
        actor_user_id=manager_user.id,
    )

    grant = (
        await db.execute(
            sa.select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == member.id,
            )
        )
    ).scalar_one()
    assert grant.role_id == staff.id


async def _manager_actor(db, tenant_ctx):
    """A manager member (legacy row + workspace grant) to act as the
    non-owner actor in the H2 refusal tests."""
    ws = await _owning_workspace(db, tenant_ctx)
    manager_user = await _member_user(db, email_prefix="ws-mgr2")
    manager = await _role(db, "manager")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=manager_user.id, role_id=manager.id))
    await db.flush()
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=manager_user.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )
    return ws, manager_user


async def test_manager_cannot_escalate_self(db: AsyncSession, tenant_ctx) -> None:
    """Security H2 (round 5): the sync cannot be used to escalate. The
    service refuses a manager assigning owner to themselves, and the
    helper itself refuses a self-change even at the SQL level."""
    ws, manager_user = await _manager_actor(db, tenant_ctx)
    with pytest.raises(PermissionDeniedError):
        await TenantService.set_member_role(
            db,
            tenant_id=tenant_ctx.tenant_id,
            user_id=manager_user.id,
            role_code="owner",
            actor_role_code="manager",
            actor_user_id=manager_user.id,
        )
    staff = await _role(db, "staff")
    with pytest.raises(sa.exc.DBAPIError):
        async with db.begin_nested():
            await db.execute(
                sa.text("SELECT public._workspace_set_member_role(:ws, :uid, :rid, :tid, :actor)"),
                {
                    "ws": ws.id,
                    "uid": manager_user.id,
                    "rid": staff.id,
                    "tid": tenant_ctx.tenant_id,
                    "actor": manager_user.id,
                },
            )


async def test_manager_cannot_touch_the_owners_grant(db: AsyncSession, tenant_ctx) -> None:
    """Security H2 (round 5): ownership is transferred, not reassigned —
    a manager cannot change the owner's grant, at the service or at the
    helper level."""
    ws, manager_user = await _manager_actor(db, tenant_ctx)
    with pytest.raises(PermissionDeniedError):
        await TenantService.set_member_role(
            db,
            tenant_id=tenant_ctx.tenant_id,
            user_id=tenant_ctx.user.id,
            role_code="staff",
            actor_role_code="manager",
            actor_user_id=manager_user.id,
        )
    staff = await _role(db, "staff")
    with pytest.raises(sa.exc.DBAPIError):
        async with db.begin_nested():
            await db.execute(
                sa.text("SELECT public._workspace_set_member_role(:ws, :uid, :rid, :tid, :actor)"),
                {
                    "ws": ws.id,
                    "uid": tenant_ctx.user.id,
                    "rid": staff.id,
                    "tid": tenant_ctx.tenant_id,
                    "actor": manager_user.id,
                },
            )


async def test_rank_guard_reads_the_effective_role_not_the_legacy_row(
    db: AsyncSession, tenant_ctx
) -> None:
    """Security H2 (round 5): the rank guard reads the target's EFFECTIVE
    role. The member's legacy row says staff but their workspace grant
    says manager — a manager actor may not touch them (equal rank), even
    though the legacy row alone would have let the change through."""
    ws, manager_user = await _manager_actor(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-divergent")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=member.id,
        role_code="manager",
        tenant_id=tenant_ctx.tenant_id,
    )

    with pytest.raises(PermissionDeniedError):
        await TenantService.set_member_role(
            db,
            tenant_id=tenant_ctx.tenant_id,
            user_id=member.id,
            role_code="staff",
            actor_role_code="manager",
            actor_user_id=manager_user.id,
        )


async def test_remove_member_drops_the_workspace_grant(db: AsyncSession, tenant_ctx) -> None:
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-removed")
    staff = await _role(db, "staff")
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=member.id, role_id=staff.id))
    await db.flush()
    await _grant(
        db, workspace_id=ws.id, user_id=member.id, role_code="staff", tenant_id=tenant_ctx.tenant_id
    )

    await TenantService.remove_member(
        db,
        tenant_id=tenant_ctx.tenant_id,
        user_id=member.id,
        actor_user_id=tenant_ctx.user.id,
        actor_role_code="owner",
    )

    remaining = (
        await db.execute(
            sa.select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == member.id,
            )
        )
    ).scalar_one_or_none()
    assert remaining is None
    with pytest.raises(PermissionDeniedError):
        await get_tenant_ctx(
            _fake_request(),
            db,
            AuthedUser(id=member.id, tenant_id=tenant_ctx.tenant_id, role_code=None),
        )


async def test_grant_location_access_accepts_workspace_only_member(
    db: AsyncSession, tenant_ctx
) -> None:
    """Location grants check the workspace grant, not just tenant_users."""
    ws = await _owning_workspace(db, tenant_ctx)
    member = await _member_user(db, email_prefix="ws-branch")
    await _grant(
        db, workspace_id=ws.id, user_id=member.id, role_code="staff", tenant_id=tenant_ctx.tenant_id
    )

    loc = Location(tenant_id=tenant_ctx.tenant_id, workspace_id=ws.id, name="Branch 1")
    db.add(loc)
    await db.flush()

    granted = await hierarchy_svc.HierarchyService.grant_access(
        db,
        tenant_ctx.tenant_id,
        loc.id,
        user_id=member.id,
        role_override=None,
        granted_by=tenant_ctx.user.id,
    )
    assert granted.user_id == member.id
    assert granted.location_id == loc.id


async def test_workspace_owner_can_mint_grants_without_a_tenant_row(
    db: AsyncSession, tenant_ctx
) -> None:
    """The WITH CHECK owner branch reads the workspace grant (fe2026120315):
    a workspace owner with no tenant_users row can still grant."""
    ws = await _owning_workspace(db, tenant_ctx)
    owner = await _member_user(db, email_prefix="ws-owner-nolegacy")
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=owner.id,
        role_code="owner",
        tenant_id=tenant_ctx.tenant_id,
        is_default=True,
    )

    # Act as the owner: bind their user GUC (the writer the policy checks).
    await db.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(owner.id)}
    )
    await bind_tenant(db, tenant_ctx.tenant_id)
    target = await _member_user(db, email_prefix="ws-target")
    staff = await _role(db, "staff")
    db.add(
        WorkspaceMembership(
            workspace_id=ws.id,
            user_id=target.id,
            tenant_id=tenant_ctx.tenant_id,
            role_id=staff.id,
        )
    )
    await db.flush()

    found = (
        await db.execute(
            sa.select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == target.id,
            )
        )
    ).scalar_one_or_none()
    assert found is not None


async def test_staff_member_cannot_mint_a_workspace_grant(db: AsyncSession, tenant_ctx) -> None:
    """The owner gate still holds for non-owners — the new helper branch did
    not open minting to every member."""
    ws = await _owning_workspace(db, tenant_ctx)
    staff_user = await _member_user(db, email_prefix="ws-minter")
    await _grant(
        db,
        workspace_id=ws.id,
        user_id=staff_user.id,
        role_code="staff",
        tenant_id=tenant_ctx.tenant_id,
    )

    await db.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(staff_user.id)}
    )
    await bind_tenant(db, tenant_ctx.tenant_id)
    target = await _member_user(db, email_prefix="ws-target2")
    staff = await _role(db, "staff")
    db.add(
        WorkspaceMembership(
            workspace_id=ws.id,
            user_id=target.id,
            tenant_id=tenant_ctx.tenant_id,
            role_id=staff.id,
        )
    )
    with pytest.raises(Exception, match="row-level security") as excinfo:
        await db.flush()
    # Tests-M1 (round 5): the refusal must be the RLS policy, not a
    # constraint — an IntegrityError here would mean the policy let the
    # row through and the database caught it instead.
    assert not isinstance(excinfo.value, sa.exc.IntegrityError)
