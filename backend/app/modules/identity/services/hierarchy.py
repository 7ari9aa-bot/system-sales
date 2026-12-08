"""HierarchyService — §151 workspaces, locations, and location access grants.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.identity.models import (
    Location,
    Role,
    Tenant,
    User,
    UserLocationAccess,
    Workspace,
    WorkspaceMembership,
)

DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

_DAY_AR = {
    "sat": "السبت",
    "sun": "الأحد",
    "mon": "الاثنين",
    "tue": "الثلاثاء",
    "wed": "الأربعاء",
    "thu": "الخميس",
    "fri": "الجمعة",
}


def _normalise_hours(hours: dict) -> dict | None:
    """A branch week, or None for "follows the store".

    Accepts the pydantic model dump or a plain mapping, keeps only the seven
    known days in week order, and refuses a day that closes before it opens.
    """
    if not hours:
        return None
    unknown = [d for d in hours if d not in DAY_KEYS]
    if unknown:
        raise ValidationError("يوم غير معروف في ساعات العمل — راجع أيام الأسبوع وحاول مرة أخرى.")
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
            raise ValidationError(
                f"يوم {_DAY_AR[day]} مفتوح من غير مواعيد — "
                "اكتب وقت الفتح ووقت الإغلاق أو علّمه مغلقًا."
            )
        if close_at <= open_at:
            raise ValidationError(f"يوم {_DAY_AR[day]}: وقت الإغلاق لازم يكون بعد وقت الفتح.")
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
    def _visible_workspaces_stmt(tenant_id: uuid.UUID, user_id: uuid.UUID | None):
        """Workspaces a caller may see from this tenant.

        Born here, always. Adopted, only with a grant: the caller is a member
        of the workspace AND it is standalone or it owns this tenant — exactly
        the workspaces ``resolve_scope`` accepts from this tenant, so the list
        never offers a workspace the switcher would then 403 on, and a
        workspace born in another tenant that this tenant never adopted stays
        invisible even to its members. ``user_id=None`` (service-level
        callers with no request user) keeps the old tenant-born-only view.
        """
        born_here = Workspace.tenant_id == tenant_id
        if user_id is None:
            return born_here
        member_of = Workspace.id.in_(
            sa.select(WorkspaceMembership.workspace_id).where(
                WorkspaceMembership.user_id == user_id
            )
        )
        standalone_or_owns_this_tenant = sa.or_(
            Workspace.tenant_id.is_(None),
            Workspace.id.in_(sa.select(Tenant.workspace_id).where(Tenant.id == tenant_id)),
        )
        return sa.or_(born_here, sa.and_(member_of, standalone_or_owns_this_tenant))

    @staticmethod
    async def _workspace_details(session, workspaces: list[Workspace]) -> list[dict]:
        """Owner + member roster for each workspace, as WorkspaceOut carries it.

        Two batched queries for the whole list, not one per row: the owner is
        read from ``owner_user_id`` (falling back to the member who holds the
        owner grant — workspaces a non-owner created carry no owner id), and
        the roster is the workspace's grants with each member's role.
        """
        if not workspaces:
            return []
        ids = [ws.id for ws in workspaces]
        owner_ids = {ws.owner_user_id for ws in workspaces if ws.owner_user_id is not None}
        owner_names: dict[uuid.UUID, str] = {}
        if owner_ids:
            owner_names = {
                row.id: row.full_name
                for row in (
                    await session.execute(
                        sa.select(User.id, User.full_name).where(User.id.in_(owner_ids))
                    )
                ).all()
            }
        member_rows = (
            await session.execute(
                sa.select(
                    WorkspaceMembership.workspace_id,
                    WorkspaceMembership.user_id,
                    User.full_name,
                    Role.code,
                )
                .select_from(WorkspaceMembership)
                .join(User, User.id == WorkspaceMembership.user_id)
                .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
                .where(WorkspaceMembership.workspace_id.in_(ids))
                .order_by(User.full_name.asc())
            )
        ).all()
        by_workspace: dict[uuid.UUID, list[dict]] = {wid: [] for wid in ids}
        for row in member_rows:
            by_workspace[row.workspace_id].append(
                {
                    "user_id": row.user_id,
                    "display_name": row.full_name,
                    "role_code": row.code,
                }
            )
        details = []
        for ws in workspaces:
            members = by_workspace[ws.id]
            owner_id = ws.owner_user_id
            owner_name = owner_names.get(owner_id) if owner_id is not None else None
            if owner_id is None:
                owner_rows = [m for m in members if m["role_code"] == "owner"]
                if owner_rows:
                    owner_id = owner_rows[0]["user_id"]
                    owner_name = owner_rows[0]["display_name"]
            details.append(
                {
                    "id": ws.id,
                    "tenant_id": ws.tenant_id,
                    "name": ws.name,
                    "slug": ws.slug,
                    "is_active": ws.is_active,
                    "owner_user_id": owner_id,
                    "owner_display_name": owner_name,
                    "members": members,
                }
            )
        return details

    @staticmethod
    async def list_workspace_details(
        session, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None
    ) -> list[dict]:
        """Every visible workspace with its owner and member roster."""
        rows = await HierarchyService.list_workspaces(session, tenant_id, user_id=user_id)
        return await HierarchyService._workspace_details(session, rows)

    @staticmethod
    async def get_workspace_detail(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
    ) -> dict:
        """One workspace with its owner and member roster."""
        ws = await HierarchyService._get_workspace(session, tenant_id, workspace_id, user_id)
        return (await HierarchyService._workspace_details(session, [ws]))[0]

    @staticmethod
    async def list_workspaces(
        session, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None
    ) -> list[Workspace]:
        rows = (
            await session.execute(
                sa.select(Workspace)
                .where(HierarchyService._visible_workspaces_stmt(tenant_id, user_id))
                .order_by(Workspace.created_at)
            )
        ).scalars()
        return list(rows)

    @staticmethod
    async def _get_workspace(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
    ) -> Workspace:
        ws = (
            await session.execute(
                sa.select(Workspace).where(
                    Workspace.id == workspace_id,
                    HierarchyService._visible_workspaces_stmt(tenant_id, user_id),
                )
            )
        ).scalar_one_or_none()
        if ws is None:
            raise NotFoundError("workspace not found")
        return ws

    @staticmethod
    async def create_workspace(
        session,
        tenant_id: uuid.UUID,
        *,
        name: str,
        slug: str,
        owner_user_id: uuid.UUID | None = None,
    ) -> Workspace:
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

        # The creator owns the workspace they just made — but only when they
        # are the tenant's owner. A workspace with no owner and no grant for
        # its creator is one the creator then 403s on (resolve_scope reads
        # the grant, not the tenant row). The grant INSERT is RLS-gated to
        # the tenant owner (or a self-grant with a non-owner role), so a
        # platform admin creating a workspace for a tenant gets no grant
        # here — the tenant's owner must grant them in. Ownership is read
        # from the workspace grant (fe2026120315 — the RBAC source of truth),
        # with the legacy tenant_users row as fallback.
        from app.modules.identity.deps import resolve_effective_membership

        creator_role_id: uuid.UUID | None = None
        if owner_user_id is not None:
            creator_role_id, creator_code, _is_member = await resolve_effective_membership(
                session, user_id=owner_user_id, tenant_id=tenant_id
            )
            if creator_code != "owner":
                creator_role_id = None
        ws = Workspace(
            tenant_id=tenant_id,
            name=name,
            slug=slug,
            owner_user_id=owner_user_id if creator_role_id is not None else None,
        )
        session.add(ws)
        await session.flush()
        if creator_role_id is not None:
            session.add(
                WorkspaceMembership(
                    workspace_id=ws.id,
                    user_id=owner_user_id,
                    tenant_id=tenant_id,
                    role_id=creator_role_id,
                    is_default=False,
                )
            )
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
        never ownerless. Reachable at ``POST /hierarchy/workspaces/standalone``
        (fe2026120315): the route authenticates the caller but takes no tenant
        context, because the workspace exists before any store does — the same
        shape as Slack's "create a workspace" and Shopify's "create a store
        from inside the organization", which are org-level actions, not
        store-scoped ones.

        The slug must be unique among standalone workspaces: the
        ``uq_workspaces_tenant_slug`` constraint treats NULL tenant ids as
        distinct, so the check below is what actually enforces it.
        """
        from app.modules.identity.models import Role

        dup = (
            await session.execute(
                sa.select(Workspace.id).where(Workspace.tenant_id.is_(None), Workspace.slug == slug)
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("a standalone workspace with this slug already exists")
        owner_role_id = (
            await session.execute(sa.select(Role.id).where(Role.code == "owner"))
        ).scalar_one_or_none()
        ws = Workspace(tenant_id=None, owner_user_id=owner_user_id, name=name, slug=slug)
        session.add(ws)
        try:
            await session.flush()
        except IntegrityError:
            # The slug check above only sees workspaces RLS lets this caller
            # see; the partial unique index (fe2026120315) is the real guard
            # for a slug another user already owns. Same 409 either way.
            raise ConflictError("a standalone workspace with this slug already exists") from None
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
    async def get_workspace(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
    ) -> Workspace:
        return await HierarchyService._get_workspace(session, tenant_id, workspace_id, user_id)

    @staticmethod
    async def update_workspace(
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        *,
        name: str | None = None,
        is_active: bool | None = None,
        user_id: uuid.UUID | None = None,
    ) -> Workspace:
        ws = await HierarchyService._get_workspace(session, tenant_id, workspace_id, user_id)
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
        session,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID | None = None,
    ) -> list[Location]:
        await HierarchyService._get_workspace(session, tenant_id, workspace_id, user_id)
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
        user_id: uuid.UUID | None = None,
    ) -> Location:
        await HierarchyService._get_workspace(session, tenant_id, workspace_id, user_id)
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
        # fe2026120315 — the grantee's membership is the workspace grant on
        # the store's owning workspace (with the legacy tenant_users row as
        # fallback): a workspace-only member can be granted a branch, and a
        # member by neither table still cannot.
        from app.modules.identity.deps import resolve_effective_membership

        _, _, is_member = await resolve_effective_membership(
            session, user_id=user_id, tenant_id=tenant_id
        )
        if not is_member:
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
