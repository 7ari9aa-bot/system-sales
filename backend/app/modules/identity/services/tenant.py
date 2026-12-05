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
    _ROLE_RANK: dict[str, int] = {"owner": 3, "manager": 2, "staff": 1}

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
            if inviter_rank is None or inviter_rank <= invited_rank:
                raise PermissionDeniedError(
                    f"a {inviter_role_code or 'unknown'} role cannot invite a {role_code}"
                )
        pending = (
            await session.execute(
                select(Invitation).where(
                    Invitation.tenant_id == tenant_id,
                    Invitation.email == email,
                    Invitation.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if pending is not None:
            raise ConflictError("invitation already pending for this email")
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
        if current_code == "owner":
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
            target_rank = TenantService._ROLE_RANK.get(current_code or "")
            new_rank = TenantService._ROLE_RANK.get(role_code)
            if actor_rank is None or new_rank is None:
                raise PermissionDeniedError("unknown role in this request")
            if target_rank is None or actor_rank <= target_rank:
                raise PermissionDeniedError(
                    f"a {actor_role_code or 'unknown'} role cannot change a {current_code} member"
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
        # Owner actors only: the memberships WITH CHECK admits grant writes
        # by the workspace/tenant owner (or a self-grant with a non-owner
        # role), so a manager-initiated change cannot write the grant row —
        # it updates the legacy row here and the workspace grant is synced
        # the next time an owner saves the same member's role. Letting the
        # write attempt run for a manager would fail the whole request on
        # RLS; widening the gate to managers needs a per-command policy and
        # is a follow-up, not this slice.
        if actor_role_code == "owner":
            tenant_row = (
                await session.execute(select(Tenant).where(Tenant.id == tenant_id))
            ).scalar_one_or_none()
            if tenant_row is not None and tenant_row.workspace_id is not None:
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
        # grant is written as a self-grant — the invitee is the writer here
        # and no owner is present — which the RLS WITH CHECK admits into
        # an in-scope workspace with a non-owner role; an invitation's role
        # is never owner unless a platform admin issued it, and in that
        # case the flushed owner TenantUser row above makes the writer the
        # tenant owner, which the same check admits with any role. Tenants
        # without a workspace yet (pre-provisioning) get no grant.
        tenant_row = (
            await session.execute(select(Tenant).where(Tenant.id == invitation.tenant_id))
        ).scalar_one_or_none()
        if tenant_row is not None and tenant_row.workspace_id is not None:
            existing_grant = (
                await session.execute(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == tenant_row.workspace_id,
                        WorkspaceMembership.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if existing_grant is None:
                session.add(
                    WorkspaceMembership(
                        workspace_id=tenant_row.workspace_id,
                        user_id=user.id,
                        tenant_id=invitation.tenant_id,
                        role_id=invitation.role_id,
                        is_default=False,
                    )
                )
                await session.flush()
        invitation.status = "accepted"
        invitation.accepted_at = _now()
        return user, invitation
