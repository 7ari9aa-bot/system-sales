"""TenantService — listing tenants, invitations, and invitation acceptance.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import hash_password_async
from app.modules.identity.models import (
    Invitation,
    Role,
    Tenant,
    TenantUser,
    User,
    WorkspaceMembership,
)
from app.modules.identity.services._common import (
    _now,
    _record_security_event,
)


def _invite_hash(token: str) -> str:
    """The stored form of an invitation token: SHA-256 hex, never the token itself.

    An invitation row is read by every member listing that a manager opens; a
    token sitting there in clear text is a working key to the workspace for
    anyone who can read the table, a backup or a log. The raw value is returned
    to the inviting admin exactly once, at creation.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TenantService:
    # Tenant role hierarchy — the ORDER of the roles provision.py seeds.
    # Cashier is a peer of staff (rank 1): frontline, outranks nobody.
    _ROLE_RANK: dict[str, int] = {
        "owner": 4,
        "admin": 3,
        "manager": 2,
        # Cashier, staff and billing_manager all sit at the bottom: none of
        # them outranks another, so none of them can invite anyone. A
        # billing_manager is a billing specialist, not a people manager.
        "cashier": 1,
        "staff": 1,
        "billing_manager": 1,
    }

    @staticmethod
    async def list_for_user(session, user_id: uuid.UUID) -> list[tuple[Tenant, str | None]]:
        """Every tenant this user can enter, with their role in each.

        fe2026120315 — the union of the legacy ``tenant_users`` rows and the
        stores owned by workspaces the user belongs to. A workspace-only
        member's stores arrive here even though they hold no ``tenant_users``
        row at all. Where both exist, the workspace role wins (it is the
        source of truth now); ``/auth/me`` and the switcher list from this,
        so a workspace-only member sees their stores instead of an empty
        switcher.
        """
        legacy_rows = (
            await session.execute(
                select(Tenant, Role.code)
                .join(TenantUser, TenantUser.tenant_id == Tenant.id)
                .outerjoin(Role, Role.id == TenantUser.role_id)
                .where(TenantUser.user_id == user_id, Tenant.is_active.is_(True))
            )
        ).all()
        derived_rows = (
            await session.execute(
                select(Tenant, Role.code)
                .join(
                    WorkspaceMembership,
                    WorkspaceMembership.workspace_id == Tenant.workspace_id,
                )
                .outerjoin(Role, Role.id == WorkspaceMembership.role_id)
                .where(WorkspaceMembership.user_id == user_id, Tenant.is_active.is_(True))
            )
        ).all()
        merged: dict[uuid.UUID, tuple[Tenant, str | None]] = {}
        for tenant, role_code in legacy_rows:
            merged[tenant.id] = (tenant, role_code)
        for tenant, role_code in derived_rows:
            merged[tenant.id] = (tenant, role_code)
        return list(merged.values())

    @staticmethod
    async def invite(
        session,
        *,
        tenant_id: uuid.UUID,
        email: str,
        role_code: str | None,
        invited_by: uuid.UUID,
        inviter_role_code: str | None = None,
        inviter_is_platform_admin: bool = False,
    ) -> Invitation:
        email = email.strip().lower()

        # team.allow_member_invites: a tenant that disabled invites rejects
        # here, before any row is written. Reads via app.core.settings_read
        # to avoid the import cycle (identity → settings would grow the SCC).
        from app.core.settings_read import resolve_settings

        settings = await resolve_settings(
            session,
            tenant_id,
            ["team.allow_member_invites", "team.default_role"],
        )
        if settings["team.allow_member_invites"] is False:
            raise PermissionDeniedError("member invitations are disabled for this workspace")

        # team.default_role: when the caller does not specify a role, fall back
        # to the tenant's configured default (registry default: "cashier").
        if not role_code:
            role_code = settings["team.default_role"]

        role = (
            await session.execute(select(Role).where(Role.code == role_code))
        ).scalar_one_or_none()
        if role is None:
            raise ValidationError(f"unknown role: {role_code}")
        if role_code == "owner" and not inviter_is_platform_admin:
            raise PermissionDeniedError("owner invitations require a platform admin")
        if not inviter_is_platform_admin:
            inviter_rank = TenantService._ROLE_RANK.get(inviter_role_code or "")
            invited_rank = TenantService._ROLE_RANK.get(role_code)
            if inviter_rank is None or invited_rank is None or inviter_rank <= invited_rank:
                raise PermissionDeniedError(
                    f"a {inviter_role_code or 'unknown'} role cannot invite a {role_code}"
                )
        pending_rows = (
            (
                await session.execute(
                    select(Invitation).where(
                        Invitation.tenant_id == tenant_id,
                        Invitation.email == email,
                        Invitation.status == "pending",
                    )
                )
            )
            .scalars()
            .all()
        )
        for pending in pending_rows:
            if pending.expires_at is not None and pending.expires_at <= _now():
                pending.status = "expired"
            else:
                raise ConflictError("invitation already pending for this email")
        member = (
            await session.execute(
                select(TenantUser.user_id)
                .join(User, User.id == TenantUser.user_id)
                .where(TenantUser.tenant_id == tenant_id, User.email == email)
            )
        ).scalar_one_or_none()
        if member is not None:
            raise ConflictError("this person is already a member")
        raw_token = secrets.token_urlsafe(24)
        invitation = Invitation(
            tenant_id=tenant_id,
            email=email,
            role_id=role.id,
            invited_by_user_id=invited_by,
            token=_invite_hash(raw_token),
            status="pending",
            expires_at=_now() + timedelta(days=7),
        )
        # Shown once, to the admin who invited; never read back from the row.
        invitation._raw_token = raw_token  # noqa: SLF001
        # Queued for delivery in the same transaction that creates the invite:
        # the token is stored encrypted only until the message goes out, so the
        # worker can retry a failed send without the link ever being readable.
        from app.core.secrets import get_envelope_store

        invitation.encrypted_token = get_envelope_store().encrypt(raw_token)
        invitation.next_attempt_at = _now()
        session.add(invitation)
        await session.flush()
        return invitation

    @staticmethod
    async def set_member_role(
        session,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        role_code: str,
        actor_role_code: str | None,
        actor_is_platform_admin: bool = False,
        actor_user_id: uuid.UUID | None = None,
    ) -> None:
        """Change one membership's role, under the same rank guard as an invite.

        The rules that make this safe, in order:

        - the owner's role cannot be changed here at all: ownership is handed over,
          not reassigned, so this refuses instead of quietly moving a workspace to
          somebody else;
        - a caller may not touch someone at or above their own rank (the invite
          guard's rule, applied to a different verb);
        - a caller may not hand out a role at or above their own rank either, which
          is how "manager promotes self to owner" would otherwise be possible.

        The rank guard reads the target's EFFECTIVE role — the workspace grant
        first, the legacy row only as fallback (``resolve_effective_membership``)
        — not the legacy role: the two can diverge, and guarding on the legacy
        row would let a manager "demote" someone who effectively outranks
        them, or refuse a change to someone who effectively does not.

        The change lands on BOTH grants, on every successful call, whoever
        the actor is (round 5, security H2). The workspace grant is the
        source of truth, so a legacy-only update leaves the member running
        with the old permissions. An owner actor writes the grant through
        the ORM (the WITH CHECK admits owners); any other actor — a
        manager, or a platform admin with no grant of their own — writes
        it through the narrow SECURITY DEFINER function
        ``_workspace_set_member_role`` (fe2026120317), which re-checks the
        actor's rank itself, so the sync cannot be used to escalate.
        """
        membership = (
            await session.execute(
                select(TenantUser, Role.code)
                .outerjoin(Role, Role.id == TenantUser.role_id)
                .where(TenantUser.tenant_id == tenant_id, TenantUser.user_id == user_id)
            )
        ).first()
        if membership is None:
            raise NotFoundError("that person is not a member of this workspace")
        membership_row, current_code = membership
        # The rank guard reads the EFFECTIVE role (workspace grant wins),
        # not the legacy row: the two can diverge, and the guard must see
        # the role the member actually runs as. Function-scope import —
        # deps is the module that owns this read.
        from app.modules.identity.deps import resolve_effective_membership

        _eff_role_id, effective_code, _is_member = await resolve_effective_membership(
            session, user_id=user_id, tenant_id=tenant_id
        )
        effective_code = effective_code or current_code
        if effective_code == "owner":
            raise PermissionDeniedError("ownership is transferred, not reassigned")
        if role_code == "owner" and not actor_is_platform_admin:
            raise PermissionDeniedError("only a platform admin can assign the owner role")

        new_role = (
            await session.execute(select(Role).where(Role.code == role_code))
        ).scalar_one_or_none()
        if new_role is None:
            raise ValidationError(f"unknown role: {role_code}")

        if not actor_is_platform_admin:
            actor_rank = TenantService._ROLE_RANK.get(actor_role_code or "")
            target_rank = TenantService._ROLE_RANK.get(effective_code or "")
            new_rank = TenantService._ROLE_RANK.get(role_code)
            if actor_rank is None or new_rank is None:
                raise PermissionDeniedError("unknown role in this request")
            if target_rank is None or actor_rank <= target_rank:
                raise PermissionDeniedError(
                    f"a {actor_role_code or 'unknown'} role cannot change a {effective_code} member"
                )
            if actor_rank <= new_rank:
                raise PermissionDeniedError(
                    f"a {actor_role_code or 'unknown'} role cannot assign {role_code}"
                )

        membership_row.role_id = new_role.id
        await session.flush()
        # fe2026120315 — the workspace grant is the source of truth, so the
        # role change must land there too, or the two grants diverge and the
        # member keeps the old permissions. The grant lives on the store's
        # owning workspace; a member with no grant yet (legacy row only) gets
        # one, so the next request reads the new role from the workspace.
        # The sync runs on EVERY successful change regardless of actor
        # (round 5, security H2): a manager demote that updated only the
        # legacy row never took effect, because resolve_effective_membership
        # reads the workspace grant first.
        tenant_row = (
            await session.execute(select(Tenant).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        if tenant_row is not None and tenant_row.workspace_id is not None:
            if actor_role_code == "owner":
                grant = (
                    await session.execute(
                        select(WorkspaceMembership).where(
                            WorkspaceMembership.workspace_id == tenant_row.workspace_id,
                            WorkspaceMembership.user_id == user_id,
                        )
                    )
                ).scalar_one_or_none()
                if grant is None:
                    session.add(
                        WorkspaceMembership(
                            workspace_id=tenant_row.workspace_id,
                            user_id=user_id,
                            tenant_id=tenant_id,
                            role_id=new_role.id,
                            is_default=False,
                        )
                    )
                else:
                    grant.role_id = new_role.id
                await session.flush()
            else:
                # A non-owner actor cannot write the grant row through the
                # ORM — the WITH CHECK admits owners (and, since round 5,
                # nobody else) — so the sync goes through the narrow
                # SECURITY DEFINER function, which re-checks the actor's
                # rank, refuses self-changes and owner targets, and
                # refuses grants at or above the actor's rank. The actor's
                # id is required: without it the function cannot check
                # anything, and the change fails closed instead of
                # silently diverging.
                if actor_user_id is None:
                    raise PermissionDeniedError(
                        "the actor's identity is required to sync the "
                        "workspace grant for a non-owner role change"
                    )
                await TenantService._sync_workspace_grant(
                    session,
                    workspace_id=tenant_row.workspace_id,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    role_id=new_role.id,
                    actor_user_id=actor_user_id,
                )
        # Operations log: a permission change is an exception event, old role -> new.
        from app.modules.identity.services._common import _record_audit

        await _record_audit(
            session,
            tenant_id,
            actor_user_id,
            "team.role_changed",
            "user",
            user_id,
            before={"role": effective_code},
            after={"role": role_code},
        )

    @staticmethod
    async def _sync_workspace_grant(
        session,
        *,
        workspace_id: uuid.UUID,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        actor_user_id: uuid.UUID,
    ) -> None:
        """Upsert one workspace grant through ``_workspace_set_member_role``.

        The function (fe2026120317) is SECURITY DEFINER because the
        memberships WITH CHECK admits only owners; it re-checks the
        actor's authority itself — grant on the workspace (or a
        DB-verified platform admin), target below the actor's rank, new
        role below the actor's rank, no self-changes, no owner target —
        so a raw call cannot escalate either. Its refusal surfaces as a
        domain error, not a raw database error.
        """
        try:
            await session.execute(
                sa.text("SELECT public._workspace_set_member_role(:wid, :uid, :rid, :tid, :aid)"),
                {
                    "wid": workspace_id,
                    "uid": user_id,
                    "rid": role_id,
                    "tid": tenant_id,
                    "aid": actor_user_id,
                },
            )
        except sa.exc.DBAPIError as exc:
            raise PermissionDeniedError(
                f"the workspace grant could not be updated: {exc.orig}"
                if getattr(exc, "orig", None) is not None
                else "the workspace grant could not be updated"
            ) from exc

    @staticmethod
    async def remove_member(
        session,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_role_code: str | None,
        actor_is_platform_admin: bool = False,
    ) -> None:
        """Take one person out of the workspace.

        Refused for the owner (the workspace would be left unowned), refused for
        yourself (leaving is a different act with its own consequences, and a
        "remove me" button that silently works is how an admin locks themselves
        out), and refused across ranks.
        """
        if user_id == actor_user_id:
            raise PermissionDeniedError("you cannot remove yourself from the workspace")
        membership = (
            await session.execute(
                select(TenantUser, Role.code)
                .outerjoin(Role, Role.id == TenantUser.role_id)
                .where(TenantUser.tenant_id == tenant_id, TenantUser.user_id == user_id)
            )
        ).first()
        if membership is None:
            raise NotFoundError("that person is not a member of this workspace")
        membership_row, current_code = membership
        # Guard on the EFFECTIVE role (workspace grant wins), like
        # set_member_role: a diverged legacy row must not let a manager
        # remove someone who effectively outranks them — or the owner.
        from app.modules.identity.deps import resolve_effective_membership

        _eff_id, effective_code, _is_member = await resolve_effective_membership(
            session, user_id=user_id, tenant_id=tenant_id
        )
        current_code = effective_code or current_code
        if current_code == "owner":
            raise PermissionDeniedError("the workspace owner cannot be removed")
        if not actor_is_platform_admin:
            actor_rank = TenantService._ROLE_RANK.get(actor_role_code or "")
            target_rank = TenantService._ROLE_RANK.get(current_code or "")
            if actor_rank is None or target_rank is None or actor_rank <= target_rank:
                raise PermissionDeniedError(
                    f"a {actor_role_code or 'unknown'} role cannot remove a {current_code} member"
                )
        await session.delete(membership_row)
        await session.flush()
        # The TenantUser row was the membership; the workspace grants and
        # location grants that hung off it must go too, or the removed
        # person keeps entering workspaces and branches they no longer
        # belong to. (Location grants are best-effort under RLS when the
        # actor is a platform admin rather than a tenant member — the
        # location_access policy only admits a member writer — but they are
        # unreachable without a workspace grant, which this always removes.)
        # fe2026120315: delete by the owning workspace as well as by the
        # tenant id — a grant written while the workspace was standalone
        # carries tenant_id NULL, so the tenant-scoped delete alone would
        # leave the removed person inside the store's own workspace.
        owning_workspace_id = (
            await session.execute(select(Tenant.workspace_id).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        await session.execute(
            sa.text(
                "DELETE FROM public.workspace_memberships WHERE tenant_id = :tid AND user_id = :uid"
            ),
            {"tid": tenant_id, "uid": user_id},
        )
        if owning_workspace_id is not None:
            await session.execute(
                sa.text(
                    "DELETE FROM public.workspace_memberships "
                    "WHERE workspace_id = :wid AND user_id = :uid"
                ),
                {"wid": owning_workspace_id, "uid": user_id},
            )
        await session.execute(
            sa.text(
                "DELETE FROM public.user_location_access ula "
                "WHERE ula.user_id = :uid AND EXISTS ("
                "SELECT 1 FROM public.locations l "
                "WHERE l.id = ula.location_id AND l.tenant_id = :tid)"
            ),
            {"uid": user_id, "tid": tenant_id},
        )
        await session.flush()
        from app.modules.identity.services._common import _record_audit

        await _record_audit(
            session,
            tenant_id,
            actor_user_id,
            "team.member_removed",
            "user",
            user_id,
            before={"role": current_code},
            after={"role": None},
        )

    @staticmethod
    async def revoke_invitation(
        session, *, tenant_id: uuid.UUID, invitation_id: uuid.UUID
    ) -> Invitation:
        invitation = (
            await session.execute(
                select(Invitation).where(
                    Invitation.id == invitation_id,
                    Invitation.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if invitation is None:
            raise NotFoundError("invitation not found")
        if invitation.status != "pending":
            raise ConflictError("invitation is not pending")
        invitation.status = "revoked"
        return invitation

    @staticmethod
    async def preview_invitation(session, *, token: str) -> dict:
        """What the accept page shows BEFORE asking for a password: which
        workspace, which address, which role, who invited (deep-audit A17 —
        the page was phishing-shaped, asking for a password blind).

        Same authorization as accept: presenting the secret. The SECURITY
        DEFINER lookup returns only the tenant; the row is then read inside
        that tenant's RLS context. A used/expired/revoked invitation answers
        exactly like a missing one, so the endpoint is not a status oracle
        for tokens the caller does not hold... beyond the one they presented.
        """
        tenant_id = (
            await session.execute(
                sa.text(
                    "SELECT COALESCE("
                    "public.invitation_tenant_by_token(:hashed), "
                    "public.invitation_tenant_by_token(:raw))"
                ),
                {"hashed": _invite_hash(token), "raw": token},
            )
        ).scalar_one_or_none()
        if tenant_id is None:
            raise NotFoundError("invitation not found")
        await session.execute(
            sa.text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        invitation = (
            await session.execute(
                select(Invitation).where(
                    sa.or_(
                        Invitation.token == _invite_hash(token),
                        Invitation.token == token,
                    )
                )
            )
        ).scalar_one_or_none()
        if invitation is None or invitation.status != "pending" or invitation.expires_at < _now():
            raise NotFoundError("invitation not found")
        tenant = (
            await session.execute(select(Tenant).where(Tenant.id == invitation.tenant_id))
        ).scalar_one_or_none()
        role_code = None
        if invitation.role_id is not None:
            role = (
                await session.execute(select(Role).where(Role.id == invitation.role_id))
            ).scalar_one_or_none()
            role_code = role.code if role is not None else None
        inviter_name = None
        if invitation.invited_by_user_id is not None:
            inviter = (
                await session.execute(select(User).where(User.id == invitation.invited_by_user_id))
            ).scalar_one_or_none()
            inviter_name = inviter.full_name if inviter is not None else None
        return {
            "workspace_name": tenant.name if tenant is not None else "",
            "email": invitation.email,
            "role_code": role_code,
            "inviter_name": inviter_name,
            "expires_at": invitation.expires_at,
        }

    @staticmethod
    async def accept_invitation(
        session, *, token: str, password: str, full_name: str
    ) -> tuple[User, Invitation]:
        # ``invitations`` is FORCE RLS, and this public endpoint runs before the
        # caller has a tenant, so a plain SELECT would match no row and every
        # invitation would answer "not found". Presenting the 32-char secret is
        # the whole authorization: the SECURITY DEFINER lookup returns ONLY the
        # tenant the token belongs to, never the email, role or status, and the
        # row is then read through the canonical tenant policy once that tenant
        # is bound. (fe2026112609 — this replaced the permissive policy
        # fe2026112607 added beside tenant_isolation, which OR-opened the table.)
        # The row stores the SHA-256 of the token, never the token itself, so the
        # lookup must present the stored form. Rows created before tokens were
        # hashed still hold the clear value, hence the second call: same proof,
        # one round trip, no link that was already sent stops working.
        tenant_id = (
            await session.execute(
                sa.text(
                    "SELECT COALESCE("
                    "public.invitation_tenant_by_token(:hashed), "
                    "public.invitation_tenant_by_token(:raw))"
                ),
                {"hashed": _invite_hash(token), "raw": token},
            )
        ).scalar_one_or_none()
        if tenant_id is None:
            raise NotFoundError("invitation not found")
        # The token is proven ours; bind its tenant so the read below and the
        # accept's UPDATE and membership INSERT run inside a tenant RLS context.
        await session.execute(
            sa.text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        invitation = (
            await session.execute(select(Invitation).where(Invitation.token == _invite_hash(token)))
        ).scalar_one_or_none()
        if invitation is None:
            # A row created before tokens were hashed still holds the clear
            # value. It is proven here and converted on the way through, so no
            # link that was already sent stops working.
            invitation = (
                await session.execute(select(Invitation).where(Invitation.token == token))
            ).scalar_one_or_none()
            if invitation is not None:
                invitation.token = _invite_hash(token)
        if invitation is None:
            raise NotFoundError("invitation not found")
        if invitation.status != "pending":
            raise ConflictError("invitation already used or revoked")
        if invitation.expires_at < _now():
            invitation.status = "expired"
            await _record_security_event(
                "invitation_expired",
                details={
                    "email_domain": invitation.email.split("@")[-1]
                    if "@" in invitation.email
                    else "",
                    "invitation_id": str(invitation.id),
                },
                tenant_id=invitation.tenant_id,
            )
            raise ValidationError("invitation expired")
        existing = (
            await session.execute(
                select(User).where(User.email == invitation.email.strip().lower())
            )
        ).scalar_one_or_none()

        async def _bind_self_guc(uid: uuid.UUID) -> None:
            await session.execute(
                sa.text("SELECT set_config(:guc, :user_id, true)"),
                {"guc": "app.user_id", "user_id": str(uid)},
            )

        if existing is not None:
            user = existing
            if not user.email_verified:
                raise PermissionDeniedError(
                    "this account's email is not verified — confirm the "
                    "address (or complete a password reset) before accepting "
                    "this invitation"
                )
            await _bind_self_guc(user.id)
            membership_exists = (
                await session.execute(
                    select(TenantUser).where(
                        TenantUser.user_id == user.id,
                        TenantUser.tenant_id == invitation.tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if membership_exists is not None:
                raise ConflictError("already a member of this tenant")
        else:
            user = User(
                email=invitation.email.strip().lower(),
                password_hash=await hash_password_async(password),
                full_name=full_name,
                email_verified=True,
            )
            session.add(user)
            await session.flush()
            await _bind_self_guc(user.id)
        session.add(
            TenantUser(
                tenant_id=invitation.tenant_id,
                user_id=user.id,
                role_id=invitation.role_id,
                is_default=False,
            )
        )
        await session.flush()
        # The invitee needs a workspace grant for the tenant's workspace,
        # or resolve_scope 403s them on every workspace-scoped read. The
        # grant is minted through the narrow SECURITY DEFINER function
        # ``_workspace_grant_for_invitee`` (fe2026120317), which requires
        # a matching PENDING invitation for this tenant, role and the
        # invitee's own email — the invitation is the authorization. The
        # old WITH CHECK self-grant branch that let any member mint a
        # non-owner grant for themselves is gone (round 5, Sec-M1); an
        # invitation's role is never owner unless a platform admin issued
        # it, and in that case the invitation check itself admits the
        # owner role. Tenants without a workspace yet
        # (pre-provisioning) get no grant.
        tenant_row = (
            await session.execute(select(Tenant).where(Tenant.id == invitation.tenant_id))
        ).scalar_one_or_none()
        if tenant_row is not None and tenant_row.workspace_id is not None:
            await session.execute(
                sa.text("SELECT public._workspace_grant_for_invitee(:wid, :uid, :rid, :tid)"),
                {
                    "wid": tenant_row.workspace_id,
                    "uid": user.id,
                    "rid": invitation.role_id,
                    "tid": invitation.tenant_id,
                },
            )
        invitation.status = "accepted"
        invitation.accepted_at = _now()
        # Gap 11: the member joined — the owners' bell records it, in plain
        # Arabic, with the person's name. The notification is written here,
        # in the same transaction as the membership, so the join and the bell
        # commit (or roll back) together. Boundary note: this adds an
        # identity -> notifications edge, inside the already-merged
        # commerce component (measured on this base) — it creates no new
        # cycle and no new component.
        from app.modules.notifications.service import NotificationService

        await NotificationService.notify_roles(
            session,
            tenant_id=invitation.tenant_id,
            roles=("owner",),
            kind="member_joined",
            title=f"New member joined: {full_name}",
            title_ar=f"انضم عضو جديد: {full_name}",
            body=f"{full_name} accepted the invitation and joined the team.",
            body_ar=(
                f"انضم {full_name} إلى الفريق بعد قبول الدعوة. "
                "تأكد من أن لديه الصلاحيات التي يحتاجها."
            ),
            payload={
                "user_id": str(user.id),
                "full_name": full_name,
                "email": user.email,
                "invitation_id": str(invitation.id),
            },
            dedup_key=f"member_joined:{invitation.id}",
        )
        return user, invitation
