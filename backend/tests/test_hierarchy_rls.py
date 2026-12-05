"""§151 Q1 — the hierarchy tables must obey RLS like everything else.

``workspaces`` and ``locations`` were created (migration 48528b41d6db) AFTER
the b2c3d4e5f6a7 hardening sweep — and unlike tenant_restore_jobs (§164 M7,
fixed by c166dd166dd1), they received NO policy at all: cross-tenant reads
were guarded only by an app-side filter. §151 makes the hierarchy load-bearing
(API + scope GUCs land in Q2/Q3), so the golden rule applies: RLS must reflect
the ownership hierarchy, not the caller's memory of it.

user_location_access already got a user-keyed policy in the sweep; Q3 widened
it to self-OR-tenant-owner (migration f151ee151ee1) so the admin who issues
grants can see and manage them — asserted at the bottom of this file.

DB-backed (CI-only): these tests prove the DATABASE refuses, not the ORM.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import Location, UserLocationAccess, Workspace


async def _rebind(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    await session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
    )


async def test_hierarchy_tables_have_enable_and_force_rls(db: AsyncSession) -> None:
    rows = (
        await db.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname IN ('workspaces', 'locations', 'user_location_access') "
                "AND relkind = 'r'"
            )
        )
    ).all()
    assert {r[0] for r in rows} == {"workspaces", "locations", "user_location_access"}
    for name, enabled, forced in rows:
        assert enabled and forced, f"{name} must be ENABLE + FORCE ROW LEVEL SECURITY"


async def test_workspace_rows_are_invisible_to_other_tenants(db: AsyncSession, tenant_ctx) -> None:
    ws = Workspace(tenant_id=tenant_ctx.tenant_id, name="North", slug="north")
    db.add(ws)
    await db.flush()

    await _rebind(db, uuid.uuid4())  # a stranger tenant
    rows = (await db.execute(select(Workspace).where(Workspace.id == ws.id))).scalars().all()
    assert rows == [], "RLS — not the app filter — must hide the row"

    await _rebind(db, tenant_ctx.tenant_id)
    mine = (await db.execute(select(Workspace).where(Workspace.id == ws.id))).scalars().all()
    assert [w.id for w in mine] == [ws.id]


async def test_workspace_insert_for_a_foreign_tenant_is_refused(
    db: AsyncSession, tenant_ctx
) -> None:
    """WITH CHECK: the GUC-bound writer cannot mint rows owned by someone else."""
    stranger = uuid.uuid4()
    db.add(Workspace(tenant_id=stranger, name="stolen", slug="stolen"))
    with pytest.raises(Exception) as excinfo:  # RLS violation → ProgrammedError
        await db.flush()
    assert "row-level security" in str(excinfo.value).lower()
    await db.rollback()
    await _rebind(db, tenant_ctx.tenant_id)


async def test_standalone_workspace_visible_only_to_its_members(
    db: AsyncSession, tenant_ctx
) -> None:
    """fe2026120313: a workspace with no tenant is visible to a member (via
    the membership row) and invisible to a stranger tenant — the RLS policy
    no longer makes a tenant-less row visible to nobody or to everybody."""
    from app.modules.identity.services.hierarchy import HierarchyService

    ws = await HierarchyService.create_standalone_workspace(
        db,
        name="Standalone",
        slug=f"standalone-{uuid.uuid4().hex[:8]}",
        owner_user_id=tenant_ctx.user.id,
    )
    mine = (await db.execute(select(Workspace).where(Workspace.id == ws.id))).scalars().all()
    assert [w.id for w in mine] == [ws.id]

    # A stranger: a different tenant AND a different person (the membership
    # is user-keyed, so rebinding the tenant alone would still show it to
    # its owner — which is the correct behaviour for a member).
    await _rebind(db, uuid.uuid4())
    await db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uuid.uuid4())})
    rows = (await db.execute(select(Workspace).where(Workspace.id == ws.id))).scalars().all()
    assert rows == [], "a stranger must not see a standalone workspace they hold no grant for"


async def test_location_rows_are_isolated_two_levels_deep(db: AsyncSession, tenant_ctx) -> None:
    """locations carry tenant_id directly — the same guard must hold there too."""
    ws = Workspace(tenant_id=tenant_ctx.tenant_id, name="Ops", slug=f"ops-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    await db.flush()
    loc = Location(tenant_id=tenant_ctx.tenant_id, workspace_id=ws.id, name="Cairo-1", code="CAI1")
    db.add(loc)
    await db.flush()

    await _rebind(db, uuid.uuid4())
    rows = (await db.execute(select(Location).where(Location.id == loc.id))).scalars().all()
    assert rows == []

    await _rebind(db, tenant_ctx.tenant_id)
    mine = (await db.execute(select(Location).where(Location.id == loc.id))).scalars().all()
    assert [row.id for row in mine] == [loc.id]


async def test_location_access_is_self_or_tenant_owner(db: AsyncSession, tenant_ctx) -> None:
    """§151 Q3 policy: a grant row is visible to the member it names AND to
    the tenant's owner (the admin who issues grants) — and to nobody else.
    The owner clause mirrors who holds ``settings:write`` in ROLE_MATRIX."""
    from app.core.security import hash_password
    from app.modules.identity.models import User

    ws = Workspace(
        tenant_id=tenant_ctx.tenant_id,
        name="Ops2",
        slug=f"ops2-{uuid.uuid4().hex[:6]}",
    )
    db.add(ws)
    await db.flush()
    loc = Location(tenant_id=tenant_ctx.tenant_id, workspace_id=ws.id, name="Giza")
    db.add(loc)
    await db.flush()

    member = User(
        email=f"member-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Granted Member",
    )
    db.add(member)
    await db.flush()
    db.add(UserLocationAccess(user_id=member.id, location_id=loc.id, granted_by=tenant_ctx.user.id))
    await db.flush()

    # The issuing owner sees it (Q3 admin OR-clause, migration f151ee151ee1).
    rows = (
        (
            await db.execute(
                select(UserLocationAccess).where(UserLocationAccess.user_id == member.id)
            )
        )
        .scalars()
        .all()
    )
    assert [g.location_id for g in rows] == [loc.id], "owner sees grants it manages"

    # The named member sees their own row.
    await db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(member.id)})
    mine = (
        (
            await db.execute(
                select(UserLocationAccess).where(UserLocationAccess.user_id == member.id)
            )
        )
        .scalars()
        .all()
    )
    assert [g.location_id for g in mine] == [loc.id]

    # An unrelated user sees nothing — even with this tenant bound.
    await db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(uuid.uuid4())})
    stranger = (
        (
            await db.execute(
                select(UserLocationAccess).where(UserLocationAccess.user_id == member.id)
            )
        )
        .scalars()
        .all()
    )
    assert stranger == [], "RLS — not the app filter — must hide the grant"


async def test_non_owner_member_cannot_mint_a_workspace_grant(
    db: AsyncSession, tenant_ctx, make_tenant
) -> None:
    """H5: the tenant-bound WITH CHECK is owner-only (or a self-grant with a
    non-owner role) — a staff member cannot mint a grant for another user,
    and the owner cannot mint one for a workspace outside the tenant."""
    from app.core.security import hash_password
    from app.modules.identity.models import Role, TenantUser, User, WorkspaceMembership

    ws = Workspace(tenant_id=tenant_ctx.tenant_id, name="HQ", slug=f"hq-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    await db.flush()

    staff = User(
        email=f"staff-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Staff Member",
    )
    db.add(staff)
    await db.flush()
    staff_role = (await db.execute(select(Role).where(Role.code == "staff"))).scalar_one()
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=staff.id, role_id=staff_role.id))
    await db.flush()
    target = User(
        email=f"target-{uuid.uuid4().hex[:10]}@test.local",
        password_hash=hash_password("secret-password"),
        full_name="Grant Target",
    )
    db.add(target)
    await db.flush()

    # The staff member, writing as themself, cannot grant someone else.
    await db.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(staff.id)})
    with pytest.raises(Exception) as excinfo:
        async with db.begin_nested():
            db.add(
                WorkspaceMembership(
                    workspace_id=ws.id,
                    user_id=target.id,
                    tenant_id=tenant_ctx.tenant_id,
                    role_id=staff_role.id,
                )
            )
            await db.flush()
    assert "row-level security" in str(excinfo.value).lower()

    # ... but the owner can grant that same person.
    await db.execute(
        text("SELECT set_config('app.user_id', :u, true)"), {"u": str(tenant_ctx.user.id)}
    )
    db.add(
        WorkspaceMembership(
            workspace_id=ws.id,
            user_id=target.id,
            tenant_id=tenant_ctx.tenant_id,
            role_id=staff_role.id,
        )
    )
    await db.flush()

    # ... and the owner cannot mint a grant for a workspace of another
    # tenant that this tenant never adopted.
    other = await make_tenant(slug=f"other-{uuid.uuid4().hex[:8]}", name="Other")
    await _rebind(db, other.id)
    foreign_ws = Workspace(
        tenant_id=other.id, name="Foreign", slug=f"foreign-{uuid.uuid4().hex[:6]}"
    )
    db.add(foreign_ws)
    await db.flush()
    await _rebind(db, tenant_ctx.tenant_id)
    with pytest.raises(Exception) as excinfo:
        async with db.begin_nested():
            db.add(
                WorkspaceMembership(
                    workspace_id=foreign_ws.id,
                    user_id=target.id,
                    tenant_id=tenant_ctx.tenant_id,
                    role_id=staff_role.id,
                )
            )
            await db.flush()
    assert "row-level security" in str(excinfo.value).lower()


async def test_create_workspace_grants_its_creator(db: AsyncSession, tenant_ctx) -> None:
    """M1: a workspace created by the tenant owner names them owner and
    carries their grant — otherwise the creator 403s on their own
    workspace (resolve_scope reads the grant, not the tenant row)."""
    from app.modules.identity.models import WorkspaceMembership
    from app.modules.identity.services.hierarchy import HierarchyService
    from app.modules.settings.service import SettingsService

    # fe2026120315: the tenant is born with its Main workspace, so creating
    # a second one needs multi_branch on.
    await SettingsService(db, tenant_ctx.tenant_id).set(
        "organization.multi_branch", True, permissions=None
    )
    ws = await HierarchyService.create_workspace(
        db,
        tenant_ctx.tenant_id,
        name="Second",
        slug=f"second-{uuid.uuid4().hex[:6]}",
        owner_user_id=tenant_ctx.user.id,
    )
    assert ws.owner_user_id == tenant_ctx.user.id
    grant = (
        await db.execute(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ws.id,
                WorkspaceMembership.user_id == tenant_ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    assert grant is not None, "the creator holds no grant on the workspace they made"
    assert grant.tenant_id == tenant_ctx.tenant_id
