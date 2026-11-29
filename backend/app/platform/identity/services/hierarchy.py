"""HierarchyService — §151 workspaces, locations, and location access grants.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.workspace_hooks import workspace_created
from app.platform.identity.models import (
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

        # A workspace is a BUSINESS inside the account, not a branch: the plan's branch limit
        # counts Locations (the outlets inside a business), which is where it is enforced now.
        # Counting workspaces here made "3 branches" mean "3 businesses" and refused a second
        # shop on a one-branch plan, while the real outlets were unlimited.

        ws = Workspace(tenant_id=tenant_id, name=name, slug=slug)
        session.add(ws)
        await session.flush()
        # A workspace is licensed from the moment it exists: the applications
        # layer installs what the account's plan covers. Without this the shop
        # would have no installation rows until it finished the setup dialog,
        # and every gated route would answer 403 workspace_not_configured -
        # including the screens the setup needs (core/workspace_hooks.py).
        await workspace_created(session, tenant_id=tenant_id, workspace_id=ws.id)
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
    async def _branch_settings(session, tenant_id: uuid.UUID) -> tuple[bool, int]:
        """``(multi_branch, max_branches)`` as the store set them.

        Read through the settings reader rather than the settings service: identity importing
        settings' router would close a cycle, and the defaults mirror the registry
        (multi_branch=False, max_branches=0 meaning unlimited).
        """
        from app.core.settings_read import resolve_settings

        resolved = await resolve_settings(
            session, tenant_id, ["organization.multi_branch", "organization.max_branches"]
        )
        return (
            bool(resolved.get("organization.multi_branch", False)),
            int(resolved.get("organization.max_branches", 0) or 0),
        )

    @staticmethod
    async def _assert_branch_allowed(session, tenant_id: uuid.UUID) -> None:
        """The plan's branch limit, counted on LOCATIONS.

        A branch is an outlet (a Location): the shop that answered "one branch" at signup gets
        one, and a second outlet is refused until multi-branch is on and the ceiling allows it.
        Counting workspaces instead answered a different question — how many businesses the
        account runs — and left the real outlets uncapped.
        """
        multi_branch, max_branches = await HierarchyService._branch_settings(session, tenant_id)
        existing = (
            await session.execute(
                sa.select(sa.func.count())
                .select_from(Location)
                .where(Location.tenant_id == tenant_id, Location.is_active.is_(True))
            )
        ).scalar_one()
        if not multi_branch and existing >= 1:
            raise ValidationError(
                "multi-branch is not enabled for this shop; enable it in settings "
                "before adding another branch"
            )
        if max_branches > 0 and existing >= max_branches:
            raise ValidationError(
                f"this shop already has the maximum of {max_branches} branches"
            )

    @staticmethod
    async def ensure_signup_locations(session, tenant_id: uuid.UUID, count: int | None) -> int:
        """Give the shop the branches it said it runs at signup.

        The answer was collected and stored as a setting and nothing else: a merchant who said
        "3 branches" opened a shop with no branches at all, so every branch screen was empty and
        the number in settings described nothing. This writes the outlets the answer describes,
        in the account's first workspace, and is idempotent — it only tops up to the count, so a
        shop that already named its outlets keeps them.

        Returns how many were created.
        """
        wanted = max(1, min(int(count or 1), 50))
        workspace_id = (
            await session.execute(
                sa.select(Workspace.id)
                .where(Workspace.tenant_id == tenant_id)
                .order_by(Workspace.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if workspace_id is None:
            return 0
        existing = (
            await session.execute(
                sa.select(sa.func.count())
                .select_from(Location)
                .where(Location.tenant_id == tenant_id, Location.workspace_id == workspace_id)
            )
        ).scalar_one()
        created = 0
        for index in range(int(existing), wanted):
            name = "الفرع الرئيسي" if index == 0 else f"فرع {index + 1}"
            session.add(
                Location(tenant_id=tenant_id, workspace_id=workspace_id, name=name, code=None)
            )
            created += 1
        if created:
            await session.flush()
        return created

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
        await HierarchyService._assert_branch_allowed(session, tenant_id)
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
