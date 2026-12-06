"""The ACCOUNT workspace: the container a person signs in to.

Naming, because this module is where two different things could be confused:

- The **account workspace** (this module) is the tenant. It is what the settings
  map calls "مساحة العمل": the organisational container that holds the business,
  its members and their shared settings. It is NOT the store — a store has a
  currency, prices and receipts; the workspace has members and a role per member.
- The **hierarchy workspace** (``services/hierarchy.py``, §151) is an internal
  level inside a tenant: tenant → workspace → location. It is reachable at
  ``/hierarchy/workspaces`` and belongs to the Locations section of the map.

They share a word and nothing else. Everything here is tenant-scoped and answers
"which container am I in, and what can I do in it".
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import (
    Role,
    Tenant,
    TenantUser,
    User,
    Workspace,
    WorkspaceMembership,
)

#: The roles that administer a workspace on its own. "Owner" is the single account
#: holder; "admin" is a delegated administrator. Both are shown on the ownership
#: page, because handing the workspace over is a conversation between them.
ADMIN_ROLES = ("owner", "admin")


class WorkspaceService:
    @staticmethod
    async def _roster(
        session: AsyncSession, tenant_id: uuid.UUID | None, workspace_id: uuid.UUID | None
    ) -> tuple[uuid.UUID | None, str | None, list[dict]]:
        """Owner + member roster for one account workspace.

        Members are the union of the legacy tenant rows and the grants on the
        store's owning workspace (a workspace-only member counts, and a person
        in both tables counts once — the workspace role wins, exactly as in
        ``memberships``). The owner is the workspace's ``owner_user_id``,
        falling back to the member who holds the owner grant, then to the
        tenant's owner row: a workspace must always show who owns it.
        ``tenant_id`` is None for a standalone workspace (no tenant rows to
        union — the grants are the whole roster).
        """
        by_user: dict[uuid.UUID, dict] = {}
        tenant_rows = []
        if tenant_id is not None:
            tenant_rows = (
                await session.execute(
                    select(TenantUser.user_id, User.full_name, Role.code)
                    .select_from(TenantUser)
                    .join(User, User.id == TenantUser.user_id)
                    .outerjoin(Role, Role.id == TenantUser.role_id)
                    .where(TenantUser.tenant_id == tenant_id)
                    .order_by(User.full_name.asc())
                )
            ).all()
        for row in tenant_rows:
            by_user[row.user_id] = {
                "user_id": row.user_id,
                "display_name": row.full_name,
                "role_code": row.code,
            }
        owner_id: uuid.UUID | None = None
        owner_name: str | None = None
        if workspace_id is not None:
            ws = (
                await session.execute(
                    select(Workspace.owner_user_id).where(Workspace.id == workspace_id)
                )
            ).scalar_one_or_none()
            owner_id = ws
            grant_rows = (
                await session.execute(
                    select(WorkspaceMembership.user_id, User.full_name, Role.code)
                    .select_from(WorkspaceMembership)
                    .join(User, User.id == WorkspaceMembership.user_id)
                    .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
                    .where(WorkspaceMembership.workspace_id == workspace_id)
                    .order_by(User.full_name.asc())
                )
            ).all()
            for row in grant_rows:
                by_user[row.user_id] = {
                    "user_id": row.user_id,
                    "display_name": row.full_name,
                    "role_code": row.code,
                }
        members = [
            by_user[key] for key in sorted(by_user, key=lambda uid: by_user[uid]["display_name"])
        ]
        if owner_id is not None:
            owner_name = by_user.get(owner_id, {}).get("display_name")
            if owner_name is None:
                owner_name = (
                    await session.execute(select(User.full_name).where(User.id == owner_id))
                ).scalar_one_or_none()
        if owner_id is None:
            owner_rows = [m for m in members if m["role_code"] == "owner"]
            if owner_rows:
                owner_id = owner_rows[0]["user_id"]
                owner_name = owner_rows[0]["display_name"]
        return owner_id, owner_name, members

    @staticmethod
    async def memberships(session: AsyncSession, user_id: uuid.UUID) -> list[dict]:
        """Every workspace this person belongs to, with their role in each.

        One query over the memberships the person actually holds — this is what the
        switcher lists, so it must not depend on the workspace they are currently in.
        A deleted workspace is not offered: switching into it would land on a wall.

        fe2026120315 — the union of the legacy tenant rows and the stores
        owned by workspaces the person belongs to, so a workspace-only
        member sees their stores in the switcher at all. Where both exist,
        the workspace role wins (it is the source of truth now).

        Round 5, UX-M2 — standalone memberships are included too: a
        workspace with no tenant (created via the API-only standalone
        route) used to be invisible here, so its creator could never see
        or enter it. A standalone entry carries the WORKSPACE id as its
        ``id`` — the switcher sends that id as ``X-Workspace-Id``, and
        ``resolve_scope`` accepts a standalone workspace by that id — and
        ``lifecycle_state`` "active" (a standalone workspace has no tenant
        lifecycle; it is enterable while ``is_active``).
        """
        legacy_rows = (
            await session.execute(
                select(
                    Tenant.id,
                    Tenant.name,
                    Tenant.slug,
                    Tenant.lifecycle_state,
                    Tenant.is_active,
                    Tenant.workspace_id,
                    Role.code,
                )
                .select_from(TenantUser)
                .join(Tenant, Tenant.id == TenantUser.tenant_id)
                .outerjoin(Role, Role.id == TenantUser.role_id)
                .where(
                    TenantUser.user_id == user_id,
                    Tenant.lifecycle_state != "deleted",
                )
                .order_by(Tenant.name.asc())
            )
        ).all()
        derived_rows = (
            await session.execute(
                select(
                    Tenant.id,
                    Tenant.name,
                    Tenant.slug,
                    Tenant.lifecycle_state,
                    Tenant.is_active,
                    Tenant.workspace_id,
                    Role.code,
                )
                .select_from(WorkspaceMembership)
                .join(Tenant, Tenant.workspace_id == WorkspaceMembership.workspace_id)
                .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
                .where(
                    WorkspaceMembership.user_id == user_id,
                    Tenant.lifecycle_state != "deleted",
                )
                .order_by(Tenant.name.asc())
            )
        ).all()
        merged: dict[uuid.UUID, dict] = {}
        for row in legacy_rows:
            merged[row.id] = {
                "id": row.id,
                "name": row.name,
                "slug": row.slug,
                "role_code": row.code,
                "lifecycle_state": row.lifecycle_state,
                "is_active": row.is_active,
                "workspace_id": row.workspace_id,
            }
        for row in derived_rows:
            merged[row.id] = {
                "id": row.id,
                "name": row.name,
                "slug": row.slug,
                "role_code": row.code,
                "lifecycle_state": row.lifecycle_state,
                "is_active": row.is_active,
                "workspace_id": row.workspace_id,
            }
        # Standalone workspaces (round 5, UX-M2): grants on a workspace
        # with no tenant at all. Keyed by the workspace id — there is no
        # tenant id to key on, and the workspace id is what the switcher
        # needs to enter it.
        standalone_rows = (
            await session.execute(
                select(
                    Workspace.id,
                    Workspace.name,
                    Workspace.slug,
                    Workspace.is_active,
                    Role.code,
                )
                .select_from(WorkspaceMembership)
                .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
                .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
                .where(
                    WorkspaceMembership.user_id == user_id,
                    Workspace.tenant_id.is_(None),
                    # A standalone-born workspace that later gained a
                    # tenant (the register flow back-links it) is already
                    # listed as that tenant above — without this it would
                    # appear twice, once per id.
                    ~sa.select(1).where(Tenant.workspace_id == Workspace.id).exists(),
                )
                .order_by(Workspace.name.asc())
            )
        ).all()
        for row in standalone_rows:
            merged[row.id] = {
                "id": row.id,
                "name": row.name,
                "slug": row.slug,
                "role_code": row.code,
                "lifecycle_state": "active",
                "is_active": row.is_active,
                "workspace_id": row.id,
                "_standalone": True,
            }
        # The switcher shows who owns each workspace and who works in it, so
        # a row is never just a name: the owner and the roles are attached.
        for entry in merged.values():
            owner_id, owner_name, members = await WorkspaceService._roster(
                session,
                None if entry.pop("_standalone", False) else entry["id"],
                entry["workspace_id"],
            )
            entry["owner_user_id"] = owner_id
            entry["owner_display_name"] = owner_name
            entry["members"] = members
            del entry["workspace_id"]
        return [merged[key] for key in sorted(merged, key=lambda tid: merged[tid]["name"])]

    @staticmethod
    async def overview(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict:
        """The current workspace as the overview page draws it.

        ``member_count`` is the size of the team, not a permission-gated roster: the
        count is harmless, the emails are not (see ``admins``).
        """
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()

        # fe2026120315 — the member count is the people who can work in the
        # store: the union of the legacy tenant rows and the grants on the
        # store's owning workspace (a workspace-only member counts, and a
        # person in both tables counts once). The role is the effective one
        # (workspace grant first) — see resolve_effective_membership.
        from app.modules.identity.deps import resolve_effective_membership

        _, role_code, _ = await resolve_effective_membership(
            session, user_id=user_id, tenant_id=tenant_id
        )
        member_ids = set(
            (
                await session.execute(
                    select(TenantUser.user_id).where(TenantUser.tenant_id == tenant_id)
                )
            )
            .scalars()
            .all()
        )
        if tenant.workspace_id is not None:
            member_ids |= set(
                (
                    await session.execute(
                        select(WorkspaceMembership.user_id).where(
                            WorkspaceMembership.workspace_id == tenant.workspace_id
                        )
                    )
                )
                .scalars()
                .all()
            )
        member_count = len(member_ids)

        owner_id, owner_name, members = await WorkspaceService._roster(
            session, tenant_id, tenant.workspace_id
        )

        return {
            "id": tenant.id,
            "name": tenant.name,
            "slug": tenant.slug,
            "role_code": role_code,
            "lifecycle_state": tenant.lifecycle_state,
            "is_active": tenant.is_active,
            "status_reason": tenant.status_reason,
            "currency": tenant.currency,
            "timezone": tenant.timezone,
            "country_code": tenant.country_code,
            "dialect": tenant.dialect,
            "member_count": member_count,
            "created_at": tenant.created_at,
            "owner_user_id": owner_id,
            "owner_display_name": owner_name,
            "members": members,
        }

    @staticmethod
    async def admins(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
        """Who runs this workspace: the owner and the delegated admins.

        The owner is returned separately because there is exactly one and it is the
        account that cannot walk away (see ``AccountClosureService``), so the screen
        must not present it as just another row in a list.

        fe2026120315 — the admins are read from the grants on the store's
        owning workspace (the source of truth), falling back to the legacy
        tenant rows only when the workspace holds no admin grants at all.
        """
        tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one()
        rows: list = []
        if tenant.workspace_id is not None:
            rows = (
                await session.execute(
                    select(WorkspaceMembership.user_id, Role.code)
                    .select_from(WorkspaceMembership)
                    .join(Role, Role.id == WorkspaceMembership.role_id)
                    .where(
                        WorkspaceMembership.workspace_id == tenant.workspace_id,
                        Role.code.in_(ADMIN_ROLES),
                    )
                )
            ).all()
        if not rows:
            rows = (
                await session.execute(
                    select(TenantUser.user_id, Role.code)
                    .select_from(TenantUser)
                    .join(Role, Role.id == TenantUser.role_id)
                    .where(TenantUser.tenant_id == tenant_id, Role.code.in_(ADMIN_ROLES))
                )
            ).all()
        owner_ids = [row.user_id for row in rows if row.code == "owner"]
        return {
            "owner_user_id": owner_ids[0] if owner_ids else None,
            "admin_user_ids": [row.user_id for row in rows if row.code == "admin"],
        }
