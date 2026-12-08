"""FastAPI dependencies: sessions, auth, tenant binding, RBAC.

Dependency order matters: get_db opens the request transaction; get_current_user
authenticates (no DB); require_tenant binds BOTH GUCs (app.tenant_id,
app.user_id) on that same transaction so every query below runs under RLS.
§151 adds a third pair (app.workspace_id, app.location_id), bound last and only
after the scope headers have been validated fail-closed against the tenant and
the user's location grants.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

import sqlalchemy as sa
from fastapi import Depends, Header, Request
from sqlalchemy import event, select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.client_ip import ip_allowed as ip_in_allowlist
from app.core.db import bind_scope, bind_tenant
from app.core.errors import (
    AccountInactiveError,
    NotFoundError,
    PermissionDeniedError,
    SessionRevokedError,
    UnauthenticatedError,
    WorkspaceUnavailableError,
)
from app.core.routing import _mark_write
from app.core.security import decode_token
from app.core.tenancy import DEFAULT_CURRENCY, set_current_scope, set_current_tenant
from app.modules.identity import cookies
from app.modules.identity.models import (
    Location,
    Permission,
    Role,
    Tenant,
    TenantUser,
    User,
    UserLocationAccess,
    Workspace,
    WorkspaceMembership,
    role_permissions,
)

# §48 — routes a NON-operational tenant (suspended / offboarding / deleted) must
# still reach. Suspension is deliberately not "disable everything": the class
# docstring on TenantCapabilityPolicy is explicit that a suspended admin keeps
# data access so they can export before offboarding deletes it. These are the
# escape hatches that make that possible, not exceptions to the rule.
_TENANT_RECOVERY_PREFIXES: tuple[str, ...] = (
    "/api/v1/auth",  # sign in, refresh, sign out, me
    "/api/v1/billing",  # pay, and get reactivated
    "/api/v1/privacy",  # data-subject export
    "/api/v1/notifications",  # see why the workspace stopped
    "/api/v1/invitations",  # accept an invite into a different tenant
    "/healthz",
)


def _tenant_recovery_path(path: str) -> bool:
    if path.startswith(_TENANT_RECOVERY_PREFIXES):
        return True
    # Workspace recovery must remain reachable after offboarding starts, but
    # do not exempt the whole tenants API from the lifecycle gate. POST
    # /tenants/{id}/lifecycle is deliberately NOT exempt (external audit
    # finding 1): with the platform-admin authority split, a suspended tenant
    # has nothing left to negotiate on this route — restoring service is the
    # platform admin's job via the §147 break-glass route, and a blocked
    # tenant must not be able to even probe the transition surface. (The
    # offboarding export/status exemptions below stay: they are read/export
    # hatches for a state the tenant itself is already in.)
    parts = path.rstrip("/").strip("/").split("/")
    if len(parts) == 6 and parts[:3] == ["api", "v1", "tenants"]:
        return parts[4] == "offboarding" and parts[5] in {"export", "status"}
    return False


def _policy_for(state: str):
    """The §48 capability policy for a lifecycle state, or None if unknown.

    Imported lazily: identity.service imports identity.models and is imported by
    the same routers that import this module, so a module-scope import risks a
    cycle. An unknown state returns None so the caller can fail CLOSED — a
    tenant whose state cannot be interpreted must not get more access than an
    active one, and `policy_for` would otherwise raise ValidationError (a 400)
    on every request.
    """
    from app.modules.identity.service import STATE_POLICIES

    return STATE_POLICIES.get(state)


def tenant_may_use_api(state: str | None) -> bool:
    """§48: may a workspace in this lifecycle state use the API surface?

    Public so callers OUTSIDE the request path — the SSE gateway, which opens
    its own short-lived session, and anything else that gates on tenancy — apply
    the SAME policy as `get_tenant_ctx` rather than re-deriving it. That matters
    because the two must not drift: the SSE stream was the one surface that
    never read the state, so a suspended workspace kept its live event firehose
    while every ordinary request was refused.

    Fails CLOSED: an unknown or missing state is not "active".
    """
    if state is None:
        return False
    policy = _policy_for(state)
    return policy is not None and policy.allows_api


async def get_db(request: Request) -> AsyncSession:
    """One session per request, one transaction: commit on success.

    The session is also published on ``request.state`` so the route handler can commit it BEFORE
    the response is sent (``app.core.routing.CommitBeforeResponseRoute``). Committing in this
    dependency's exit is too late: FastAPI runs that exit after the client already has the body,
    and a second request in that window cannot see the row it was just told exists."""
    # Lazy: app.core.db resolves SessionLocal through __getattr__ PER ACCESS,
    # so tests can bind the app's sessions to the test transaction
    # (conftest's app_sessions_on_test_connection). An import-time binding
    # would freeze the pre-patch factory and break that binding forever.
    from app.core.db import SessionLocal

    async with SessionLocal() as session:
        request.state.db_session = session
        # Tell the early-commit middleware that this session wrote, even when the write was
        # flushed inside a SAVEPOINT and left ``session.new`` empty (catalog's add_variant does
        # exactly that). Without the marker the middleware judged the request read-only, the
        # commit fell back to this dependency's exit — after the client already had its 201 —
        # and the next request 404'd on the row it had just created.
        event.listen(session.sync_session, "after_flush", _mark_write)
        async with session.begin():
            yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


@dataclass(slots=True)
class AuthedUser:
    id: uuid.UUID
    tenant_id: uuid.UUID | None
    role_code: str | None
    is_platform_admin: bool = False  # §146: break-glass claim from JWT
    auth_version: int = 0
    # DB-verified per request (the deps query reads it alongside auth_version):
    # services reached with an AuthedUser may rely on it instead of re-querying.
    is_active: bool = False


def _extract_access_token(request: Request, authorization: str | None) -> tuple[str, bool]:
    """The access token + whether it arrived by COOKIE (vs the Bearer header).

    Header wins. The cookie fallback powers the HttpOnly delivery path; the
    boolean drives the CSRF gate, which only cookie callers owe (a Bearer
    header cannot be attached by a cross-site form, so it needs no CSRF).
    """
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip(), False
    cookie_token = request.cookies.get(cookies.ACCESS_COOKIE)
    if cookie_token:
        return cookie_token, True
    raise UnauthenticatedError("missing bearer token")


async def get_current_user(
    request: Request,
    session: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthedUser:
    token, cookie_authenticated = _extract_access_token(request, authorization)
    if not cookies.csrf_satisfied(request, cookie_authenticated=cookie_authenticated):
        raise PermissionDeniedError("missing or mismatched csrf token")
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise UnauthenticatedError("wrong token type")
        user_id = uuid.UUID(str(payload["sub"]))
        # S9: an access token used to be trusted for its full 30-minute life
        # without ever consulting the database, so deactivating (or deleting) a
        # user left them fully operational until expiry. One primary-key lookup
        # per request; `users` is a global table with no RLS, so this runs
        # before any tenant GUC is bound.
        auth_state = (
            await session.execute(
                select(User.is_active, User.auth_version, User.is_platform_admin).where(
                    User.id == user_id
                )
            )
        ).one_or_none()
        if auth_state is None or not auth_state.is_active:
            raise AccountInactiveError("account is inactive")
        if int(payload.get("auth_version", 0)) != int(auth_state.auth_version or 0):
            raise SessionRevokedError("session revoked by password reset")
        # The platform-admin flag as a transaction-local GUC: RLS policies on
        # the system tables (security_events NULL-tenant rows) read it. It is
        # verified against the users row on EVERY request — a demoted admin
        # loses cross-tenant visibility immediately, never at token expiry,
        # because the JWT claim is not trusted for this gate.
        db_platform_admin = bool(auth_state.is_platform_admin)
        await session.execute(
            sa_text("SELECT set_config('app.is_platform_admin', :v, true)"),
            {"v": "true" if db_platform_admin else "false"},
        )
        # security.ip_allowlist: a tenant that configured an IP allowlist
        # rejects requests from unlisted IPs. Reads via app.core.settings_read
        # to avoid the import cycle (identity → settings). Empty / missing = allow all.
        tenant_id = uuid.UUID(payload["tenant_id"]) if payload.get("tenant_id") else None
        if tenant_id is not None:
            from app.core.client_ip import client_ip, ip_allowed
            from app.core.settings_read import resolve_setting

            allowlist = await resolve_setting(session, tenant_id, "security.ip_allowlist")
            # Proxy-aware address + CIDR entries (the settings validator
            # accepts CIDR): the socket peer is the platform proxy, and an
            # exact-string compare made every CIDR entry a lockout. The
            # EFFECTIVE tenant is re-checked in build_tenant_context —
            # X-Tenant-Id can name a different tenant than the token's.
            if allowlist and not ip_allowed(client_ip(request), allowlist):
                raise PermissionDeniedError("this IP address is not allowed for this workspace")
        return AuthedUser(
            id=user_id,
            tenant_id=tenant_id,
            role_code=payload.get("role"),
            is_platform_admin=db_platform_admin,
            auth_version=int(auth_state.auth_version or 0),
            is_active=bool(auth_state.is_active),
        )
    except PermissionDeniedError:
        raise
    except sa.exc.SQLAlchemyError:
        # A database failure is a 5xx — the request never reached the token
        # validation verdict, so answering 403 would log every user out on a
        # transient connection blip.
        raise
    except Exception as exc:  # malformed/expired tokens → 401, never a 500
        raise UnauthenticatedError("invalid token") from exc


CurrentUserDep = Annotated[AuthedUser, Depends(get_current_user)]


@dataclass(slots=True)
class TenantContext:
    session: AsyncSession
    user: AuthedUser
    tenant_id: uuid.UUID
    role_code: str | None
    permission_codes: set[str]
    # §47: the currency this tenant trades in, read with the lifecycle state on
    # the same SELECT. Every money write on this request path stamps it, so a
    # price tier or an invoice line in another currency is a refusal rather
    # than a conversion — and no caller has to guess a literal.
    currency: str = DEFAULT_CURRENCY
    # §151 — resolved hierarchy scope for this request (None = tenant-wide).
    # Validated fail-closed by resolve_scope() before they are ever populated.
    workspace_id: uuid.UUID | None = None
    location_id: uuid.UUID | None = None


async def _require_workspace_membership(
    session: AsyncSession, *, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Access to a business is a grant, never a side effect of the account.

    Belonging to the tenant used to be enough: a staff member of the Cairo shop
    could name the distribution company's id and read it. The row is the grant,
    and its absence is a 403 rather than a silent widening.
    """
    row = (
        await session.execute(
            select(WorkspaceMembership.workspace_id).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise WorkspaceUnavailableError("no access grant for this workspace")


async def resolve_scope(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """§151: validate the requested workspace/location; return (workspace, location).

    Fail-closed on every mismatch — a wrong scope is a 403, never a silent
    widening. Tenancy is checked twice on purpose: the tenant GUC is already
    bound (RLS visibility) AND tenant_id is filtered explicitly. A workspace is
    visible to any member of its tenant; a location additionally requires an
    explicit user_location_access grant. The workspace is never inferred
    upward from the location's absence — when both headers arrive they must
    agree, and when only a location arrives its workspace is derived from it.
    """
    if location_id is not None:
        loc = (
            await session.execute(
                select(Location).where(Location.id == location_id, Location.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if loc is None:
            raise WorkspaceUnavailableError("location not available for this tenant")
        if workspace_id is not None and loc.workspace_id != workspace_id:
            raise WorkspaceUnavailableError("location is not in the requested workspace")
        grant = (
            await session.execute(
                select(UserLocationAccess).where(
                    UserLocationAccess.user_id == user_id,
                    UserLocationAccess.location_id == loc.id,
                )
            )
        ).scalar_one_or_none()
        if grant is None:
            raise WorkspaceUnavailableError("no access grant for this location")
        if loc.workspace_id is not None:
            await _require_workspace_membership(
                session, workspace_id=loc.workspace_id, user_id=user_id
            )
        return loc.workspace_id, loc.id
    if workspace_id is not None:
        # Workspace-first (migration fe2026120313 — the workspace-model
        # inversion): the workspace is the org boundary, the tenant is one of
        # its stores. A workspace is usable from this tenant when ANY of
        # these holds: it was born inside this tenant (legacy link), it
        # belongs to no tenant yet (standalone), or this tenant is one of its
        # stores (tenants.workspace_id). A workspace owned by another tenant
        # is still a 403 — the membership check below is the second gate.
        ws = (
            await session.execute(select(Workspace).where(Workspace.id == workspace_id))
        ).scalar_one_or_none()
        if ws is None:
            raise WorkspaceUnavailableError("workspace not available for this tenant")
        if ws.tenant_id is not None and ws.tenant_id != tenant_id:
            owning_tenant = (
                await session.execute(select(Tenant.workspace_id).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
            if owning_tenant != ws.id:
                raise WorkspaceUnavailableError("workspace not available for this tenant")
        await _require_workspace_membership(session, workspace_id=ws.id, user_id=user_id)
        return ws.id, None
    return None, None


async def _role_permissions(session: AsyncSession, role_id: uuid.UUID) -> set[str]:
    rows = (
        await session.execute(
            select(Permission.code)
            .join(role_permissions, role_permissions.c.permission_id == Permission.id)
            .where(role_permissions.c.role_id == role_id)
        )
    ).all()
    return {code for (code,) in rows}


async def resolve_workspace_role(
    session: AsyncSession, *, user_id: uuid.UUID, workspace_id: uuid.UUID
) -> tuple[uuid.UUID | None, str | None] | None:
    """The role a user holds in ONE workspace, from ``workspace_memberships``.

    Returns ``(role_id, role_code)`` or ``None`` when there is no grant. The
    role may itself be ``None`` (a grant with no role) — that is a member
    with no permissions, not a non-member.
    """
    row = (
        await session.execute(
            select(WorkspaceMembership.role_id, Role.code)
            .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1]


async def resolve_effective_membership(
    session: AsyncSession, *, user_id: uuid.UUID, tenant_id: uuid.UUID
) -> tuple[uuid.UUID | None, str | None, bool]:
    """The (role_id, role_code, is_member) a user runs as inside one tenant.

    fe2026120315 — the workspace grant is the source of truth (Slack /
    GitHub / Shopify Organizations all govern access from the workspace-org
    membership and its role, not from a second per-store membership table).
    The grant consulted is the one on the store's OWNING workspace
    (``tenants.workspace_id``) — that workspace governs the store, so a
    grant on some other workspace the user happens to belong to never
    upgrades their permissions here, and naming a standalone workspace in
    the scope header cannot mint owner rights on a store where the caller
    is staff. ``tenant_users`` is only the legacy fallback, for rows the
    migration backfill could not see; where the two disagree, the workspace
    grant wins. ``is_member`` is False only when NEITHER table has a row.

    Readable before any tenant GUC is bound: both tables expose a caller's
    own rows via the ``app.user_id`` self-access branch, so this runs in
    the pre-bind phase of ``build_tenant_context`` (before the lifecycle
    gate, so a non-member never learns the tenant's state).
    """
    owning_workspace_id = (
        await session.execute(select(Tenant.workspace_id).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if owning_workspace_id is not None:
        grant = await resolve_workspace_role(
            session, user_id=user_id, workspace_id=owning_workspace_id
        )
        if grant is not None:
            return grant[0], grant[1], True
    legacy = (
        await session.execute(
            select(TenantUser.role_id, Role.code)
            .outerjoin(Role, Role.id == TenantUser.role_id)
            .where(TenantUser.user_id == user_id, TenantUser.tenant_id == tenant_id)
        )
    ).first()
    if legacy is not None:
        return legacy[0], legacy[1], True
    return None, None, False


async def actor_may_write_settings(
    session: AsyncSession, *, user_id: uuid.UUID, tenant_id: uuid.UUID
) -> bool:
    """Still-active member holding settings:write in this tenant, NOW.

    For bearer-state callbacks (Meta OAuth): the state was minted to a
    settings:write holder minutes ago, but a demotion/removal/deactivation
    in between must stop the connect — the callback re-asks instead of
    trusting the mint-time check for the state's whole TTL.
    """
    await session.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
    )
    active = (
        await session.execute(select(User.is_active).where(User.id == user_id))
    ).scalar_one_or_none()
    if not active:
        return False
    role_id, _code, is_member = await resolve_effective_membership(
        session, user_id=user_id, tenant_id=tenant_id
    )
    if not is_member or role_id is None:
        return False
    return "settings:write" in await _role_permissions(session, role_id)


async def tenant_ids_for_user(session: AsyncSession, *, user_id: uuid.UUID) -> list[uuid.UUID]:
    """Every tenant this user can enter.

    Legacy ``tenant_users`` rows first (stable order for the login fallback
    loop), then the stores owned by workspaces the user belongs to — a
    workspace-only member's stores arrive here even though they hold no
    ``tenant_users`` row at all. ``tenants`` is pre-auth readable, so this
    runs with only the ``app.user_id`` GUC bound.
    """
    legacy = (
        (await session.execute(select(TenantUser.tenant_id).where(TenantUser.user_id == user_id)))
        .scalars()
        .all()
    )
    derived = (
        (
            await session.execute(
                select(Tenant.id)
                .join(
                    WorkspaceMembership,
                    WorkspaceMembership.workspace_id == Tenant.workspace_id,
                )
                .where(WorkspaceMembership.user_id == user_id)
            )
        )
        .scalars()
        .all()
    )
    seen: set[uuid.UUID] = set()
    out: list[uuid.UUID] = []
    for tenant_id in [*legacy, *derived]:
        if tenant_id not in seen:
            seen.add(tenant_id)
            out.append(tenant_id)
    return out


async def default_tenant_for_user(session: AsyncSession, *, user_id: uuid.UUID) -> uuid.UUID | None:
    """The tenant login lands in.

    The default legacy membership first (existing behaviour, unchanged),
    then a default workspace grant's store, then any membership. A user
    whose only membership is a workspace grant lands in that workspace's
    store instead of nowhere.
    """
    row = (
        await session.execute(
            select(TenantUser.tenant_id).where(
                TenantUser.user_id == user_id, TenantUser.is_default.is_(True)
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        return row
    row = (
        await session.execute(
            select(Tenant.id)
            .join(
                WorkspaceMembership,
                WorkspaceMembership.workspace_id == Tenant.workspace_id,
            )
            .where(
                WorkspaceMembership.user_id == user_id,
                WorkspaceMembership.is_default.is_(True),
            )
            .order_by(WorkspaceMembership.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        return row
    ids = await tenant_ids_for_user(session, user_id=user_id)
    return ids[0] if ids else None


async def get_tenant_ctx(
    request: Request,
    session: DbSession,
    user: CurrentUserDep,
    x_tenant_id: Annotated[str | None, Header()] = None,
    x_workspace_id: Annotated[str | None, Header()] = None,
    x_location_id: Annotated[str | None, Header()] = None,
) -> TenantContext:
    """Resolve the active tenant, verify membership, enforce §48, bind RLS GUCs."""
    tenant_id = user.tenant_id
    if x_tenant_id:
        try:
            tenant_id = uuid.UUID(x_tenant_id)
        except ValueError as exc:
            raise PermissionDeniedError("invalid tenant header") from exc
    if tenant_id is None:
        raise PermissionDeniedError("no active tenant — switch or pick a tenant")

    # §151 — the scope headers are only parsed here; whether the caller may USE
    # the scope is decided by resolve_scope() after the tenant GUC is bound.
    workspace_hdr: uuid.UUID | None = None
    location_hdr: uuid.UUID | None = None
    if x_workspace_id:
        try:
            workspace_hdr = uuid.UUID(x_workspace_id)
        except ValueError as exc:
            raise PermissionDeniedError("invalid workspace header") from exc
    if x_location_id:
        try:
            location_hdr = uuid.UUID(x_location_id)
        except ValueError as exc:
            raise PermissionDeniedError("invalid location header") from exc

    from app.core.client_ip import client_ip

    return await build_tenant_context(
        session,
        user,
        tenant_id=tenant_id,
        path=request.url.path,
        workspace_id=workspace_hdr,
        location_id=location_hdr,
        request_ip=client_ip(request),
    )


async def build_tenant_context(
    session: AsyncSession,
    user: AuthedUser,
    *,
    tenant_id: uuid.UUID,
    path: str = "",
    workspace_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    request_ip: str | None = None,
) -> TenantContext:
    """Resolve one tenant context for one user, from any carrier.

    This is the whole of "who is calling and what may they do" — membership, the
    lifecycle gate, the role's permissions, the currency, the RLS binding and the
    hierarchy scope. ``get_tenant_ctx`` adds HTTP header parsing on top of it; a
    websocket adds a verified ticket. Both end up HERE, so a spoken turn cannot be
    governed by a second, weaker copy of these rules.
    """
    workspace_hdr = workspace_id
    location_hdr = location_id
    # Bind the user GUC first: the tenant_users AND workspace_memberships
    # self-access policies require it before any membership row is visible
    # (pre-tenant-context stage).
    await session.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
    )
    # fe2026120315 — the workspace grant is the RBAC source of truth (see
    # resolve_effective_membership): a workspace member with no tenant_users
    # row is a member here, with the permissions their workspace role
    # implies, and where the two grants disagree the workspace grant wins.
    role_id, role_code, is_member = await resolve_effective_membership(
        session, user_id=user.id, tenant_id=tenant_id
    )
    if not is_member:
        raise PermissionDeniedError("not a member of this tenant")

    # §48 — the lifecycle state gates the API. Checked AFTER membership so the
    # state is never disclosed to a non-member, and BEFORE binding the tenant
    # GUC so a blocked tenant never gets a queryable context. Before this,
    # nothing on the request path read the state at all: a suspended tenant
    # kept full API access indefinitely.
    #
    # The currency (§47) rides the SAME SELECT: it is a property of the same
    # row, the request needs it for every money write, and reading it here is
    # what keeps `orders`/`billing`/`catalog` from importing `identity` to ask —
    # an edge the module-boundary ratchet counts.
    tenant_row = (
        await session.execute(
            sa.select(Tenant.lifecycle_state, Tenant.currency).where(Tenant.id == tenant_id)
        )
    ).first()
    if tenant_row is None:
        raise PermissionDeniedError("tenant not found")
    lifecycle_state, tenant_currency = tenant_row
    if not tenant_may_use_api(lifecycle_state) and not _tenant_recovery_path(path):
        raise PermissionDeniedError(
            f"workspace is {lifecycle_state} — only sign-in, billing, export "
            "and notifications are available"
        )

    # security.ip_allowlist for the EFFECTIVE tenant: get_current_user
    # checks the token's tenant, but X-Tenant-Id can name another tenant
    # the caller belongs to — without this, a token minted in a tenant
    # with no allowlist walked straight into one that has it. Checked
    # after membership (a non-member learns nothing) and only when the
    # carrier has an address (the voice websocket has none to check).
    if request_ip is not None:
        from app.core.client_ip import ip_allowed
        from app.core.settings_read import resolve_setting

        allowlist = await resolve_setting(session, tenant_id, "security.ip_allowlist")
        if allowlist and not ip_allowed(request_ip, allowlist):
            raise PermissionDeniedError("this IP address is not allowed for this workspace")

    # team.require_2fa on the request path too (review team 3, S3-SEC-3):
    # this is where an X-Tenant-Id header lands, and a token minted for a
    # lax tenant must not enter a require-2FA tenant by naming it. The
    # pair-issuing paths check the same policy; enrollment itself lives
    # on /auth/* (CurrentUserDep, no tenant context), so a blocked member
    # can still enroll. Reads via app.core.settings_read (import cycle).
    from app.core.mfa import is_mfa_enabled
    from app.core.settings_read import setting_bool

    if await setting_bool(session, tenant_id, "team.require_2fa") and not await is_mfa_enabled(
        session, user_id=user.id
    ):
        raise PermissionDeniedError(
            "two-factor authentication is required — please enroll before signing in"
        )

    perms: set[str] = set()
    if role_id:
        perms = await _role_permissions(session, role_id)

    await bind_tenant(session, tenant_id)
    # Publish the resolved tenant for infrastructure that runs OUTSIDE this
    # session — DatabaseSecretStore (§68) opens its own session and binds the
    # same tenant for RLS from the ambient context.
    set_current_tenant(tenant_id)
    await session.execute(
        sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
    )
    # §151 — resolve and bind the workspace/location scope LAST: it needs the
    # tenant GUC (for hierarchy-table visibility) and the user GUC (for the
    # self-keyed user_location_access policy), both bound just above.
    # bind_scope always runs, even with no headers, so a stale scope can never
    # survive into this request from an earlier bind on the same transaction.
    scope_workspace_id, scope_location_id = await resolve_scope(
        session,
        tenant_id=tenant_id,
        user_id=user.id,
        workspace_id=workspace_hdr,
        location_id=location_hdr,
    )
    await bind_scope(session, scope_workspace_id, scope_location_id)
    # §151 Q4: publish the resolved scope for the request task — mixin rows and
    # outbox envelopes stamp from it. A contextvars .set() here is visible to
    # the endpoint (same task) and invisible to other requests (per-task copy).
    set_current_scope(scope_workspace_id, scope_location_id)
    return TenantContext(
        session=session,
        user=user,
        tenant_id=tenant_id,
        role_code=role_code,
        permission_codes=perms,
        currency=tenant_currency,
        workspace_id=scope_workspace_id,
        location_id=scope_location_id,
    )


async def build_tenant_context_for_user(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    path: str = "",
) -> TenantContext:
    """The same context, for a carrier that has no HTTP request (a websocket).

    Identity owns its own tables: a caller that has a user id and a tenant id asks
    HERE rather than importing ``User`` and rebuilding the rules, so a spoken turn
    and a typed one cannot drift apart.
    """
    user_row = await session.get(User, user_id)
    if user_row is None or not user_row.is_active:
        raise PermissionDeniedError("this caller is no longer active")
    # ``role_code`` is required and there is no such column on ``users``: the role is a
    # property of the membership, and ``build_tenant_context`` below resolves it from
    # ``workspace_memberships`` (with the ``tenant_users`` legacy fallback) itself.
    # Omitting the field (what this line used to do) raised
    # ``TypeError: AuthedUser.__init__() missing 1 required positional argument:
    # 'role_code'`` on the FIRST line of every spoken turn, so no voice turn ever
    # reached the model - measured live as turn_ms=160 with ``voice.delegation_failed``.
    caller = AuthedUser(
        id=user_row.id,
        tenant_id=tenant_id,
        role_code=None,
        is_active=True,
        is_platform_admin=bool(getattr(user_row, "is_platform_admin", False)),
        auth_version=int(getattr(user_row, "auth_version", 0) or 0),
    )
    return await build_tenant_context(session, caller, tenant_id=tenant_id, path=path)


TenantCtxDep = Annotated[TenantContext, Depends(get_tenant_ctx)]


class require_permission:
    """RBAC gate: usage — `ctx: TenantContext = Depends(require_permission("orders:write"))`."""

    def __init__(self, code: str) -> None:
        self.code = code

    async def __call__(self, ctx: TenantCtxDep) -> TenantContext:
        if self.code not in ctx.permission_codes:
            raise PermissionDeniedError(f"missing permission: {self.code}")
        return ctx


async def get_optional_user(
    request: Request,
    session: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthedUser | None:
    """Auth that tolerates anonymous callers (webchat, public webhooks)."""
    if not authorization and not request.cookies.get(cookies.ACCESS_COOKIE):
        return None
    try:
        return await get_current_user(request, session, authorization)
    except PermissionDeniedError:
        return None


def require_platform_admin(user: CurrentUserDep) -> AuthedUser:
    """§146/§147: break-glass dependency — only is_platform_admin=True users pass.

    Used by platform-level routes (cross-tenant admin, billing, system audit)
    that no tenant role can access.
    """
    if not user.is_platform_admin:
        raise PermissionDeniedError("platform admin access required")
    return user


__all__ = [
    "AuthedUser",
    "CurrentUserDep",
    "DbSession",
    "TenantContext",
    "TenantCtxDep",
    "default_tenant_for_user",
    "get_current_user",
    "get_db",
    "get_optional_user",
    "get_tenant_ctx",
    "resolve_effective_membership",
    "resolve_scope",
    "resolve_workspace_role",
    "require_permission",
    "require_platform_admin",
    "tenant_ids_for_user",
    "NotFoundError",
    "actor_may_write_settings",
    "ip_in_allowlist",
]
