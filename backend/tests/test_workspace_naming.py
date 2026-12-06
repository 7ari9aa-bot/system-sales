"""Workspace naming — the workspace shows its owner and its roles.

A workspace named after the owner's email was the bug; the fix names the
tenant and workspace after the store. These tests pin the other half of
HAMED's rule: the workspace must SHOW who owns it and who works in it with
which role, on the detail read, the switcher list and the hierarchy read —
not just a member count.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.modules.identity.models import Workspace
from app.modules.identity.service import AuthService, TenantService
from app.modules.identity.services.hierarchy import HierarchyService
from app.modules.identity.services.settings import TenantSettingsService
from app.modules.identity.services.workspace import WorkspaceService


async def _store_with_staff(db):
    """A store with an owner and one invited staff member."""
    owner, tenant = await AuthService.register(
        db,
        tenant_name="متجر النور",
        tenant_slug=f"nour-{uuid.uuid4().hex[:8]}",
        email=f"owner-{uuid.uuid4().hex[:8]}@test.local",
        password="Naming-Test-99",
        full_name="Nour Owner",
    )
    invitation = await TenantService.invite(
        db,
        tenant_id=tenant.id,
        email=f"staff-{uuid.uuid4().hex[:8]}@test.local",
        role_code="staff",
        invited_by=owner.id,
        inviter_role_code="owner",
    )
    staff, _invitation = await TenantService.accept_invitation(
        db, token=invitation._raw_token, password="Accept-Test-99", full_name="New Staff"
    )
    return owner, staff, tenant


async def test_workspace_overview_shows_the_owner_and_the_member_roles(db):
    owner, staff, tenant = await _store_with_staff(db)
    data = await WorkspaceService.overview(db, tenant.id, owner.id)

    assert data["owner_user_id"] == owner.id
    assert data["owner_display_name"] == "Nour Owner"
    by_id = {m["user_id"]: m for m in data["members"]}
    assert by_id[owner.id]["role_code"] == "owner"
    assert by_id[owner.id]["display_name"] == "Nour Owner"
    assert by_id[staff.id]["role_code"] == "staff"
    assert by_id[staff.id]["display_name"] == "New Staff"
    assert data["member_count"] == 2
    # The overview answers the same question for a staff member too: the
    # owner is the owner whoever is asking.
    staff_view = await WorkspaceService.overview(db, tenant.id, staff.id)
    assert staff_view["owner_user_id"] == owner.id
    assert staff_view["owner_display_name"] == "Nour Owner"


async def test_workspace_list_shows_the_owner_and_the_member_roles(db):
    owner, staff, tenant = await _store_with_staff(db)
    rows = await WorkspaceService.memberships(db, staff.id)

    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == tenant.id
    assert row["name"] == "متجر النور"
    assert row["owner_user_id"] == owner.id
    assert row["owner_display_name"] == "Nour Owner"
    by_id = {m["user_id"]: m for m in row["members"]}
    assert by_id[owner.id]["role_code"] == "owner"
    assert by_id[staff.id]["role_code"] == "staff"


async def test_hierarchy_workspace_detail_shows_the_owner_and_the_member_roles(db):
    owner, staff, tenant = await _store_with_staff(db)
    detail = await HierarchyService.get_workspace_detail(
        db, tenant.id, tenant.workspace_id, user_id=owner.id
    )

    assert detail["name"] == "متجر النور Main Workspace"
    assert detail["owner_user_id"] == owner.id
    assert detail["owner_display_name"] == "Nour Owner"
    by_id = {m["user_id"]: m for m in detail["members"]}
    assert by_id[owner.id]["role_code"] == "owner"
    assert by_id[staff.id]["role_code"] == "staff"
    listed = await HierarchyService.list_workspace_details(db, tenant.id, user_id=owner.id)
    assert len(listed) == 1
    assert listed[0]["owner_user_id"] == owner.id
    assert listed[0]["owner_display_name"] == "Nour Owner"


async def test_renaming_the_store_renames_the_born_in_workspace(db):
    owner, tenant = await AuthService.register(
        db,
        tenant_name="Old Name",
        tenant_slug=f"old-{uuid.uuid4().hex[:8]}",
        email=f"owner-{uuid.uuid4().hex[:8]}@test.local",
        password="Naming-Test-99",
        full_name="Rename Owner",
    )
    renamed = await TenantSettingsService.set_name(
        db, tenant.id, "New Name", actor_user_id=owner.id
    )
    assert renamed.name == "New Name"
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == tenant.workspace_id))
    ).scalar_one()
    assert ws.name == "New Name Main Workspace"


async def test_renaming_the_store_leaves_a_custom_named_workspace_alone(db):
    """Only the DERIVED workspace name follows a store rename: a workspace
    the owner renamed themselves keeps its own name."""
    owner, tenant = await AuthService.register(
        db,
        tenant_name="Old Name",
        tenant_slug=f"old-{uuid.uuid4().hex[:8]}",
        email=f"owner-{uuid.uuid4().hex[:8]}@test.local",
        password="Naming-Test-99",
        full_name="Rename Owner",
    )
    await HierarchyService.update_workspace(
        db, tenant.id, tenant.workspace_id, name="My Custom Workspace", user_id=owner.id
    )
    await TenantSettingsService.set_name(db, tenant.id, "New Name", actor_user_id=owner.id)
    ws = (
        await db.execute(select(Workspace).where(Workspace.id == tenant.workspace_id))
    ).scalar_one()
    assert ws.name == "My Custom Workspace"
