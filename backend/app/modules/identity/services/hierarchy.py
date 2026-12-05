"""HierarchyService — §151 workspaces, locations, and location access grants.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.identity.models import (
    Location,
    TenantUser,
    UserLocationAccess,
    Workspace,
)

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _normalise_hours(hours: dict) -> dict | None:
    """A branch week, or None for "follows the store".

    Accepts the pydantic model dump or a plain mapping, keeps only the seven
    known days in week order, and refuses a day that closes before it opens.
    """
    if not hours:
        return None
    unknown = [d for d in hours if d not in DAY_KEYS]
    if unknown:
        raise ValidationError(f"unknown day(s): {', '.join(sorted(unknown))}")
    out: dict[str, dict] = {}
    for day in DAY_KEYS:
        spec = hours.get(day)
        if spec is None:
            continue
        if hasattr(spec, "model_dump"):
            spec = spec.model_dump()
        closed = bool(spec.get("closed"))
        if closed:
            out[day] = {"closed": True}
            continue
        open_at, close_at = spec.get("open"), spec.get("close")
        if not open_at or not close_at:
            raise ValidationError(f"{day}: a trading day needs both open and close")
        if close_at <= open_at:
            raise ValidationError(f"{day}: closing time must be after opening time")
        out[day] = {"open": open_at, "close": close_at}
    return out or None


class HierarchyService:
    """§151 — workspaces, locations, and location access grants.

    Tenancy is passed in by the caller (the router takes it from the request
    context) and folded into EVERY query's WHERE clause — the second,
    application-layer half of isolation.
    """

    # --- Workspaces ---

    @staticmethod
    async def list_workspaces(session, tenant_id: uuid.UUID) -> list[Workspace]:
        rows = (
            await session.execute(
                sa.select(Workspace)
                .where(Workspace.tenant_id == tenant_id)
                .order_by(Workspace.created_at)
            )
        ).scalars()
        return list(rows)

    @staticmethod
    async def _get_workspace(session, tenant_id: uuid.UUID, workspace_id: uuid.UUID) -> Workspace:
        ws = (
            await session.execute(
                sa.select(Workspace).where(
                    Workspace.id == workspace_id, Workspace.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if ws is None:
            raise NotFoundError("workspace not found")
        return ws

    @staticmethod
    async def create_workspace(session, tenant_id: uuid.UUID, *, name: str, slug: str) -> Workspace:
        dup = (
            await session.execute(
                sa.select(Workspace.id).where(
                    Workspace.tenant_id == tenant_id, Workspace.slug == slug
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("a workspace with this slug already exists")

        # Gate branch creation on the organization settings (Phase 4).
        # Read settings via raw SQL to avoid an identity → settings import cycle
        # (settings/router.py already imports identity.deps). Defaults mirror the
        # registry: multi_branch=False, max_branches=0 (unlimited).
        from app.core.settings_read import resolve_settings

        _resolved = await resolve_settings(
            session,
            tenant_id,
            ["organization.multi_branch", "organization.max_branches"],
        )

        async def _setting_value(key: str, default):
            return _resolved.get(key, default)

        multi_branch = await _setting_value("organization.multi_branch", False)
        existing_count = (
            await session.execute(
                sa.select(sa.func.count())
                .select_from(Workspace)
                .where(Workspace.tenant_id == tenant_id)
            )
        ).scalar_one()
        if not multi_branch and existing_count >= 1:
            raise ValidationError(
                "multi-branch is not enabled for this tenant; "
                "enable it in settings before adding more workspaces"
            )
        max_branches = await _setting_value("organization.max_branches", 0)
        if max_branches and max_branches > 0 and existing_count >= max_branches:
            raise ValidationError(
                f"this tenant already has the maximum of {max_branches} workspaces"
            )

        ws = Workspace(tenant_id=tenant_id, name=name, slug=slug)
        session.add(ws)
        await session.flush()
        # A business created after the account subscribed has to arrive with the
        # products it already paid for, not as a shell the installation gates
        # cannot speak for. Imported inside the call so identity's module graph
        # stays free of the commercial layer.
        from app.modules.applications.install import install_entitled

        await install_entitled(session, tenant_id=tenant_id, workspace_id=ws.id)
        return ws

    @staticmethod
    async def create_standalone_workspace(
        session, *, name: str, slug: str, owner_user_id: uuid.UUID
    ) -> Workspace:
        """Create a workspace that belongs to NO tenant yet (fe2026120313).

        The workspace-model inversion's creation path: the workspace is the
        top-level org, and stores attach to it later (``tenants.workspace_id``).
        The owner gets the grant row in the same flush, so the workspace is
        never ownerless.

        No HTTP route calls this yet — a standalone workspace has no tenant
        context, so no tenant-bound route can authorise it, and adding a route
        needs the OpenAPI lock regenerated with Python 3.13 (not available in
        this pass). Callers are the provisioning/admin paths, which run with
        no tenant GUC bound: under a tenant-bound session the ``workspaces``
        RLS WITH CHECK refuses a NULL tenant_id, by design.

        The slug must be unique among standalone workspaces: the
        ``uq_workspaces_tenant_slug`` constraint treats NULL tenant ids as
        distinct, so the check below is what actually enforces it.
        """
        from app.modules.identity.models import Role, WorkspaceMembership

        dup = (
            await session.execute(
                sa.select(Workspace.id).where(
                    Workspace.tenant_id.is_(None), Workspace.slug == slug
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("a standalone workspace with this slug already exists")
        owner_role_id = (
            await session.execute(sa.select(Role.id).where(Role.code == "owner"))
        ).scalar_one_or_none()
        ws = Workspace(tenant_id=None, owner_user_id=owner_user_id, name=name, slug=slug)
        session.add(ws)
        await session.flush()
        session.add(
            WorkspaceMembership(
                workspace_id=ws.id,
                user_id=owner_user_id,
                tenant_id=None,
                role_id=owner_role_id,
                is_default=True,
            )
        )
        await session.flush()
        return ws

    @staticmethod
    async def get_workspace(session, tenant_id: uuid.UUID, workspace_id: uuid.UUID) -> Workspace:
        return await HierarchyService._get_workspace(session, tenant_id, workspace_id)

    @staticmethod
    async def update_workspace(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        *,
        name: str | None = None,
        is_active: bool | None = None,
    ) -> Workspace:
        ws = await HierarchyService._get_workspace(session, tenant_id, workspace_id)
        if name is not None:
            ws.name = name
        if is_active is not None:
            ws.is_active = is_active
        await session.flush()
        return ws

    # --- Locations ---

    @staticmethod
    async def _get_location(session, tenant_id: uuid.UUID, location_id: uuid.UUID) -> Location:
        loc = (
            await session.execute(
                sa.select(Location).where(
                    Location.id == location_id, Location.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if loc is None:
            raise NotFoundError("location not found")
        return loc

    @staticmethod
    async def list_locations(
        session, tenant_id: uuid.UUID, workspace_id: uuid.UUID
    ) -> list[Location]:
        await HierarchyService._get_workspace(session, tenant_id, workspace_id)
        rows = (
            await session.execute(
                sa.select(Location)
                .where(Location.tenant_id == tenant_id, Location.workspace_id == workspace_id)
                .order_by(Location.created_at)
            )
        ).scalars()
        return list(rows)

    @staticmethod
    async def create_location(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        *,
        name: str,
        code: str | None,
    ) -> Location:
        await HierarchyService._get_workspace(session, tenant_id, workspace_id)
        if code is not None:
            dup = (
                await session.execute(
                    sa.select(Location.id).where(
                        Location.tenant_id == tenant_id,
                        Location.workspace_id == workspace_id,
                        Location.code == code,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError("a location with this code already exists in the workspace")
        loc = Location(tenant_id=tenant_id, workspace_id=workspace_id, name=name, code=code)
        session.add(loc)
        await session.flush()
        return loc

    @staticmethod
    async def update_location(
        session,
        tenant_id: uuid.UUID,
        location_id: uuid.UUID,
        *,
        name: str | None = None,
        code: str | None = None,
        is_active: bool | None = None,
        hours: dict | None = None,
    ) -> Location:
        loc = await HierarchyService._get_location(session, tenant_id, location_id)
        if name is not None:
            loc.name = name
        if code is not None:
            dup = (
                await session.execute(
                    sa.select(Location.id).where(
                        Location.tenant_id == tenant_id,
                        Location.workspace_id == loc.workspace_id,
                        Location.code == code,
                        Location.id != loc.id,
                    )
                )
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError("a location with this code already exists in the workspace")
            loc.code = code
        if is_active is not None:
            loc.is_active = is_active
        if hours is not None:
            loc.hours = _normalise_hours(hours)
        await session.flush()
        return loc

    # --- Location access ---

    @staticmethod
    async def list_access(
        session, tenant_id: uuid.UUID, location_id: uuid.UUID
    ) -> list[UserLocationAccess]:
        await HierarchyService._get_location(session, tenant_id, location_id)
        rows = (
            await session.execute(
                sa.select(UserLocationAccess)
                .where(UserLocationAccess.location_id == location_id)
                .order_by(UserLocationAccess.created_at)
            )
        ).scalars()
        return list(rows)

    @staticmethod
    async def grant_access(
        session,
        tenant_id: uuid.UUID,
        location_id: uuid.UUID,
        *,
        user_id: uuid.UUID,
        role_override: str | None,
        granted_by: uuid.UUID | None = None,
    ) -> UserLocationAccess:
        await HierarchyService._get_location(session, tenant_id, location_id)
        is_member = (
            await session.execute(
                sa.select(TenantUser.user_id).where(
                    TenantUser.user_id == user_id, TenantUser.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if is_member is None:
            raise ValidationError("user is not a member of this tenant")
        existing = (
            await session.execute(
                sa.select(UserLocationAccess).where(
                    UserLocationAccess.user_id == user_id,
                    UserLocationAccess.location_id == location_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.role_override = role_override
            existing.granted_by = granted_by
            await session.flush()
            return existing
        grant = UserLocationAccess(
            user_id=user_id,
            location_id=location_id,
            role_override=role_override,
            granted_by=granted_by,
        )
        session.add(grant)
        await session.flush()
        return grant

    @staticmethod
    async def revoke_access(
        session,
        tenant_id: uuid.UUID,
        location_id: uuid.UUID,
        *,
        user_id: uuid.UUID,
    ) -> None:
        await HierarchyService._get_location(session, tenant_id, location_id)
        existing = (
            await session.execute(
                sa.select(UserLocationAccess).where(
                    UserLocationAccess.user_id == user_id,
                    UserLocationAccess.location_id == location_id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            raise NotFoundError("no such access grant")
        await session.delete(existing)
        await session.flush()
