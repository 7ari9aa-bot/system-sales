"""AuthService — registration, login, MFA, tokens, password reset, email verification.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy import select

from app.core import auth_lockout
from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import PermissionDeniedError, ValidationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password_async,
    verify_password_async,
)
from app.platform.identity.models import (
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    Role,
    Tenant,
    TenantUser,
    User,
)
from app.platform.identity.schemas import TokenPair
from app.platform.identity.services._common import (
    _REFRESH_REUSE_GRACE_SECONDS,
    EmailAlreadyRegistered,
    _dummy_password_hash,
    _hash_token,
    _lockout_op,
    _now,
    _record_audit,
    _record_security_event,
    _revoke_family_on_reuse,
)

# Late import to avoid circular: lifecycle uses AuthService indirectly via
# STATE_POLICIES which is defined in the lifecycle sub-module.
_STATE_POLICIES = None


def _get_state_policies():
    global _STATE_POLICIES
    if _STATE_POLICIES is None:
        from app.platform.identity.services.lifecycle import STATE_POLICIES

        _STATE_POLICIES = STATE_POLICIES
    return _STATE_POLICIES


class GoogleSignupRequired(Exception):
    """Google proved an address we have never seen: this is a signup, not a sign-in.

    Carries what the provider actually knows (the proven address and the profile name) so the
    callback can hand the person a ticket and send them to the one screen that asks for the shop.
    Nothing is created here: an abandoned Google signup leaves no half store behind.
    """

    def __init__(self, *, email: str, full_name: str | None) -> None:
        self.email = email
        self.full_name = full_name
        super().__init__("google signup needs the shop details")


class GoogleMfaRequired(PermissionDeniedError):
    """Google sign-in refused because the account has MFA (use password + code)."""


def _validate_password_strength(password: str, *, required: bool) -> None:
    """Check a password against the tenant's strong-password policy.

    The ``security.require_strong_passwords`` setting (default on) asks for at least
    8 characters and a mix of letters and digits. A tenant that turns it off gets
    the original minimal check (any non-empty password).
    """
    if not password:
        raise ValidationError("password is required")
    if not required:
        return
    if len(password) < 8:
        raise ValidationError("password must be at least 8 characters long")
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_letter and has_digit):
        raise ValidationError("password must contain both letters and numbers")


async def _tenant_strong_passwords_required(session, tenant_id: uuid.UUID | None) -> bool:
    """Read ``security.require_strong_passwords`` via the settings resolver.

    Uses ``app.core.settings_read`` (in ``app.core``, not ``app.platform.settings``)
    to avoid the import cycle: ``settings.router`` already imports
    ``identity.deps``, so ``identity`` cannot import ``settings.service`` without
    growing the cyclic SCC.  Returns the registry default (``True``) when no
    tenant is available (e.g. registration, before the tenant is created).
    """
    if tenant_id is None:
        from app.core.settings_read import get_default

        return bool(get_default("security.require_strong_passwords"))
    from app.core.settings_read import setting_bool

    return await setting_bool(session, tenant_id, "security.require_strong_passwords")


class AuthService:
    @staticmethod
    async def register(
        session,
        *,
        tenant_name: str | None,
        tenant_slug: str | None,
        email: str,
        password: str | None,
        full_name: str | None,
        visitor_id: str | None = None,
        email_verified: bool = False,
        country_code: str | None = None,
        terms_accepted: bool | None = None,
        phone: str | None = None,
        application_key: str | None = None,
        branches_count: int | None = None,
        store_type: str | None = None,
        product_focus: str | None = None,
        offer_activity_setup: bool = False,
    ) -> tuple[User, Tenant]:
        """Create user + tenant + owner membership + seeded defaults.

        ``password=None`` and ``email_verified=True`` are for an identity the
        provider already proved (Google sign-in): the account gets an empty
        password hash (``verify_password`` never accepts it, so it can only be
        entered through the provider or after a password reset) and no
        verification email is sent.
        """
        from app.core.errors import ConflictError, ValidationError
        from app.core.sectors import SECTOR_APPLICATIONS

        # The sector decides what the account opens on, so an unknown or not-yet-open one is
        # refused BEFORE anything is created: a store that opens on an application the customer
        # did not pick is worse than a signup that says "not yet".
        # The application is the answer that decides the dashboard, the settings and the
        # features, so there is no default for it any more: a caller that cannot say which
        # application the customer chose does not get to pick one on their behalf.
        if not application_key:
            raise ValidationError("application_required")
        sector = SECTOR_APPLICATIONS.get(application_key)
        if sector is None:
            raise ValidationError("unknown application")
        if not sector.is_open:
            raise ValidationError("application_not_open")

        # A person's name is theirs, not something to guess from their mailbox: "hamed.adel"
        # is not "Hamed Adel" and "info" is nobody. The signup form asks for it, so a caller
        # without it is refused instead of being given a name it did not choose.
        local_part = email.split("@", 1)[0]
        cleaned_name = (full_name or "").strip()
        if len(cleaned_name) < 2:
            raise ValidationError("name_required")
        tenant_name = tenant_name or cleaned_name
        full_name = cleaned_name

        existing_email = (
            await session.execute(select(User).where(User.email == email.strip().lower()))
        ).scalar_one_or_none()
        if existing_email is not None:
            await AuthService.queue_email_verification(session, user=existing_email)
            raise EmailAlreadyRegistered("email already registered")

        if password is not None:
            # security.require_strong_passwords: the tenant does not exist yet
            # at registration, so the registry default (True) is the policy.
            _validate_password_strength(
                password,
                required=await _tenant_strong_passwords_required(session, None),
            )

        if tenant_slug is None:
            base = re.sub(r"[^a-z0-9]+", "-", local_part.lower()).strip("-")[:40] or "workspace"
            tenant_slug = base
            for _attempt in range(6):
                taken = (
                    await session.execute(select(Tenant).where(Tenant.slug == tenant_slug))
                ).scalar_one_or_none()
                if taken is None:
                    break
                tenant_slug = f"{base}-{uuid.uuid4().hex[:6]}"
            else:
                raise ConflictError("tenant slug already taken")
        else:
            existing_slug = (
                await session.execute(select(Tenant).where(Tenant.slug == tenant_slug))
            ).scalar_one_or_none()
            if existing_slug is not None:
                raise ConflictError("tenant slug already taken")

        owner_role = (await session.execute(select(Role).where(Role.code == "owner"))).scalar_one()
        tenant = Tenant(
            slug=tenant_slug,
            name=tenant_name,
            signup_visitor_id=visitor_id,
            application_key=sector.key,
        )
        if country_code is not None:
            tenant.country_code = country_code
        user = User(
            email=email.strip().lower(),
            password_hash=await hash_password_async(password) if password else "",
            full_name=full_name,
            email_verified=email_verified,
            phone=phone,
        )
        session.add_all([tenant, user])
        await session.flush()
        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
        )
        await bind_tenant(session, tenant.id)
        session.add(
            TenantUser(tenant_id=tenant.id, user_id=user.id, role_id=owner_role.id, is_default=True)
        )
        await session.flush()
        from app.platform.identity.bootstrap import seed_tenant_defaults

        await seed_tenant_defaults(
            session, tenant.id, application_key=sector.key, owner_user_id=user.id
        )
        if offer_activity_setup or terms_accepted is True:
            from app.core.tenancy import dispatch_signup_choices_hooks

            await dispatch_signup_choices_hooks(
                session,
                tenant.id,
                user.id,
                {
                    "offer_activity_setup": offer_activity_setup,
                    "terms_accepted": terms_accepted,
                    "branches_count": branches_count,
                    "store_type": store_type,
                    "product_focus": product_focus,
                },
            )
        # The branches the form said the shop runs. Written after the workspace exists (bootstrap
        # created it above) so the outlets have somewhere to live; Google sign-in never collected
        # the answer, so it is left alone rather than guessed.
        if branches_count:
            from app.platform.identity.services.hierarchy import HierarchyService

            await HierarchyService.ensure_signup_locations(
                session, tenant.id, count=branches_count
            )
        from app.core.tenancy import dispatch_tenant_created_hooks

        await dispatch_tenant_created_hooks(session, tenant.id)
        if not email_verified:
            await AuthService.queue_email_verification(session, user=user)
        await AuthService._audit(
            session, None, "auth.registered", "user", str(user.id), tenant_id=tenant.id
        )
        return user, tenant

    @staticmethod
    async def _assert_tenant_allows_login(
        session,
        tenant_id: uuid.UUID | None,
        *,
        user_id: uuid.UUID | None = None,
        ip: str | None = None,
    ) -> None:
        """§48: a suspended or deleted tenant cannot sign in."""
        if tenant_id is None:
            return
        state = (
            await session.execute(sa.select(Tenant.lifecycle_state).where(Tenant.id == tenant_id))
        ).scalar_one_or_none()
        policy = _get_state_policies().get(state) if state else None
        if policy is None or not policy.allows_login:
            await _record_security_event(
                "tenant_login_blocked",
                details={"lifecycle_state": state or "unknown"},
                ip=ip,
                actor_user_id=user_id,
            )
            raise PermissionDeniedError(
                f"workspace is {state or 'unavailable'} — sign-in is disabled"
            )

    @staticmethod
    async def recent_login_failures(*, ip: str | None, email: str) -> int:
        """Consecutive failed sign-ins for this (ip, email); 0 if Redis is down.

        Fail-open on purpose: a cache outage must not lock people into a captcha
        they cannot be asked for, and the layered limiter in front of login still
        fails closed.
        """
        status = await _lockout_op(auth_lockout.check, ip=ip, email=email)
        return status.failures if status is not None else 0

    @staticmethod
    async def login(
        session,
        *,
        email: str,
        password: str,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> tuple[TokenPair, User, uuid.UUID | None]:
        lock_status = await _lockout_op(auth_lockout.check, ip=ip, email=email)
        if lock_status is not None and lock_status.locked:
            raise PermissionDeniedError("too many failed sign-in attempts — try again later")
        user = (
            await session.execute(select(User).where(User.email == email.strip().lower()))
        ).scalar_one_or_none()
        password_ok = await verify_password_async(
            password,
            user.password_hash if user is not None else await _dummy_password_hash(),
        )
        if user is None or not password_ok:
            await _record_security_event(
                "login_failure",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
                ip=ip,
            )
            await _lockout_op(auth_lockout.record_failure, ip=ip, email=email)
            raise PermissionDeniedError("invalid credentials")

        await _lockout_op(auth_lockout.reset, ip=ip, email=email)

        if not user.is_active:
            await _record_security_event(
                "account_disabled_login",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
                ip=ip,
                actor_user_id=user.id,
            )
            raise PermissionDeniedError("account disabled")

        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
        )
        membership = (
            await session.execute(
                select(TenantUser)
                .where(TenantUser.user_id == user.id)
                .order_by(TenantUser.is_default.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        tenant_id = membership.tenant_id if membership else None
        if membership is not None:
            try:
                await AuthService._assert_tenant_allows_login(
                    session, tenant_id, user_id=user.id, ip=ip
                )
            except PermissionDeniedError:
                candidates = (
                    (
                        await session.execute(
                            select(TenantUser.tenant_id).where(
                                TenantUser.user_id == user.id,
                                TenantUser.tenant_id != tenant_id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                tenant_id = None
                for candidate in candidates:
                    try:
                        await AuthService._assert_tenant_allows_login(
                            session, candidate, user_id=user.id, ip=ip
                        )
                    except PermissionDeniedError:
                        continue
                    tenant_id = candidate
                    break
                if tenant_id is None:
                    raise
        else:
            await AuthService._assert_tenant_allows_login(session, None, user_id=user.id, ip=ip)
        from app.core.mfa import MfaRequiredError, is_mfa_enabled, start_challenge

        mfa_enabled = await is_mfa_enabled(session, user_id=user.id)
        if not mfa_enabled and tenant_id is not None:
            # team.require_2fa: a tenant that requires 2FA blocks login until the
            # member enrolls. Reads via app.core.settings_read to avoid the
            # import cycle (identity → settings would grow the cyclic SCC).
            from app.core.settings_read import setting_bool

            require_2fa = await setting_bool(session, tenant_id, "team.require_2fa")
            if require_2fa:
                raise PermissionDeniedError(
                    "two-factor authentication is required — please enroll before signing in"
                )
        if mfa_enabled:
            challenge_id = await start_challenge(
                user.id, tenant_id, auth_version=getattr(user, "auth_version", 0)
            )
            raise MfaRequiredError(challenge_id)
        pair = AuthService._issue_pair(
            session,
            user,
            tenant_id,
            user_agent=user_agent,
            ip=ip,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, tenant_id),
        )
        return pair, user, tenant_id

    @staticmethod
    async def login_with_google(
        session,
        *,
        email: str,
        email_verified: bool,
        full_name: str | None = None,
        visitor_id: str | None = None,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> tuple[TokenPair, User, uuid.UUID | None]:
        """Sign in (or sign up) with an identity Google has already proven.

        Goes through the same gates as the password login so Google is not a
        side door: Google must vouch for the address, a taken-but-unverified
        password account is never handed over (pre-hijack), a suspended
        workspace cannot enter, MFA is not bypassed, and the token pair is
        recorded like any other session. A brand-new address gets a full
        workspace via ``register`` instead of an orphan user.
        """
        email = email.strip().lower()
        if not email_verified:
            raise PermissionDeniedError("google email is not verified")

        user = (
            await session.execute(select(User).where(sa.func.lower(User.email) == email))
        ).scalar_one_or_none()

        if user is None:
            # Google replaces the email field, not the form. An address we have never seen is a
            # signup that still owes us the shop, the phone, the market and the accepted terms, so
            # the callback sends the person to the completion screen instead of opening a store
            # nobody described. Nothing is written here.
            raise GoogleSignupRequired(email=email, full_name=full_name)
        else:
            if not user.is_active:
                await _record_security_event(
                    "account_disabled_login",
                    details={"email_domain": email.split("@")[-1], "via": "google"},
                    ip=ip,
                    actor_user_id=user.id,
                )
                raise PermissionDeniedError("account disabled")
            if not user.email_verified:
                # The password account was created by someone who never proved
                # the mailbox. Linking Google to it would let a squatter keep
                # access, so refuse until the owner verifies or resets.
                await _record_security_event(
                    "google_link_refused_unverified",
                    details={"email_domain": email.split("@")[-1]},
                    ip=ip,
                    actor_user_id=user.id,
                )
                raise PermissionDeniedError("account email is not verified")
            await session.execute(
                sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
            )
            membership = (
                await session.execute(
                    select(TenantUser)
                    .where(TenantUser.user_id == user.id)
                    .order_by(TenantUser.is_default.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            tenant_id = membership.tenant_id if membership else None
            await AuthService._assert_tenant_allows_login(
                session, tenant_id, user_id=user.id, ip=ip
            )
            from app.core.mfa import is_mfa_enabled

            if await is_mfa_enabled(session, user_id=user.id):
                # A redirect flow has no place to ask for the code. Send them
                # to the password + MFA form rather than skipping the factor.
                raise GoogleMfaRequired("mfa enabled: sign in with password")

        if tenant_id is not None:
            # The audit row below names this tenant, and audit_logs only accepts a row whose
            # tenant_id is NULL or equals app.tenant_id. A new account gets that GUC from
            # `register`; an existing one signs in with only app.user_id bound, so the INSERT
            # was refused by row-level security and every returning Google user got a 500.
            await bind_tenant(session, tenant_id)
        pair = AuthService._issue_pair(
            session,
            user,
            tenant_id,
            user_agent=user_agent,
            ip=ip,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, tenant_id),
        )
        await AuthService._audit(
            session, user.id, "auth.google_login", "user", str(user.id), tenant_id=tenant_id
        )
        return pair, user, tenant_id

    @staticmethod
    async def mfa_verify(
        session,
        *,
        challenge_id: str,
        code: str,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> tuple[TokenPair, User, uuid.UUID | None]:
        """§146 second step: a verified challenge + TOTP code mints the pair."""
        from app.core.mfa import check_challenge_code

        user_id, tenant_id = await check_challenge_code(
            session, challenge_id=challenge_id, code=code, ip=ip
        )
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None or not user.is_active:
            raise PermissionDeniedError("account not available")
        await AuthService._assert_tenant_allows_login(session, tenant_id, user_id=user.id, ip=ip)
        pair = AuthService._issue_pair(
            session,
            user,
            tenant_id,
            user_agent=user_agent,
            ip=ip,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, tenant_id),
        )
        return pair, user, tenant_id

    @staticmethod
    async def refresh(
        session, *, refresh_token: str, user_agent: str | None = None, ip: str | None = None
    ) -> tuple[TokenPair, User, uuid.UUID | None]:
        token_hash = _hash_token(refresh_token)
        row = (
            await session.execute(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            raise PermissionDeniedError("invalid refresh token")
        if row.revoked_at is not None:
            age_seconds = (_now() - row.revoked_at).total_seconds()
            if age_seconds > _REFRESH_REUSE_GRACE_SECONDS:
                await _revoke_family_on_reuse(row.user_id)
                await _record_security_event(
                    "token_reuse_detected",
                    details={"token_id": str(row.id)},
                    ip=ip,
                    tenant_id=row.tenant_id,
                    actor_user_id=row.user_id,
                )
                raise PermissionDeniedError("refresh token revoked")
            await _record_security_event(
                "token_refresh_race_tolerated",
                details={"token_id": str(row.id), "age_seconds": round(age_seconds, 3)},
                ip=ip,
                tenant_id=row.tenant_id,
                actor_user_id=row.user_id,
            )
        if row.expires_at < _now():
            raise PermissionDeniedError("refresh token expired")

        user = (await session.execute(select(User).where(User.id == row.user_id))).scalar_one()
        if not user.is_active:
            raise PermissionDeniedError("account disabled")
        await AuthService._assert_tenant_allows_login(
            session, row.tenant_id, user_id=user.id, ip=ip
        )
        if row.revoked_at is None:
            row.revoked_at = _now()  # rotation
        pair = AuthService._issue_pair(
            session,
            user,
            row.tenant_id,
            user_agent=user_agent,
            ip=ip,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, row.tenant_id),
        )
        return pair, user, row.tenant_id

    @staticmethod
    async def logout(session, *, refresh_token: str) -> None:
        token_hash = _hash_token(refresh_token)
        row = (
            await session.execute(
                select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
            )
        ).scalar_one_or_none()
        if row is not None and row.revoked_at is None:
            row.revoked_at = _now()

    @staticmethod
    async def request_password_reset(session, *, email: str) -> None:
        """Queue an account-recovery email without exposing account existence.

        No ``FOR UPDATE`` here. ``users`` is under row-level security and the
        UPDATE policy needs ``app.user_id`` or a reset token that already
        exists, so a locking read in this pre-auth path silently matched no
        rows: every real account got the neutral 202 and no token was ever
        created, while login (a plain SELECT on the same table) worked. The
        row lock was never what prevented double issuance anyway — the 60s
        throttle below is, and two concurrent requests at worst issue two
        single-use tokens.
        """
        now = _now()
        user = (
            await session.execute(select(User).where(User.email == email.strip().lower()))
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            return

        recent = (
            await session.execute(
                select(PasswordResetToken.id)
                .where(
                    PasswordResetToken.user_id == user.id,
                    PasswordResetToken.requested_at > now - timedelta(seconds=60),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if recent is not None:
            return

        await session.execute(
            sa.update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.consumed_at.is_(None),
            )
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )

        from app.core.secrets import get_envelope_store

        token = secrets.token_urlsafe(32)
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_hash_token(token),
                encrypted_token=get_envelope_store().encrypt(token),
                requested_at=now,
                expires_at=now + timedelta(hours=1),
                next_attempt_at=now,
            )
        )
        await session.flush()

    @staticmethod
    async def reset_password(session, *, token: str, password: str) -> None:
        """Consume one valid recovery link and invalidate every old session."""
        # security.require_strong_passwords: resolve the user's tenant and
        # read the setting via the resolver (not direct SQL).
        token_hash = _hash_token(token)
        now = _now()
        row = (
            await session.execute(
                select(PasswordResetToken)
                .where(PasswordResetToken.token_hash == token_hash)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.consumed_at is not None or row.expires_at <= now:
            raise ValidationError("password reset link is invalid or expired")

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise ValidationError("password reset link is invalid or expired")

        # Find the user's tenant so we can read the strong-password setting.
        user_tenant_id = (
            await session.execute(
                select(TenantUser.tenant_id)
                .where(TenantUser.user_id == user.id, TenantUser.is_default.is_(True))
                .limit(1)
            )
        ).scalar_one_or_none()
        _validate_password_strength(
            password,
            required=await _tenant_strong_passwords_required(session, user_tenant_id),
        )

        user.password_hash = await hash_password_async(password)
        user.auth_version = int(user.auth_version or 0) + 1
        user.email_verified = True
        row.consumed_at = now
        row.encrypted_token = ""
        row.lease_expires_at = None

        await session.execute(
            sa.update(RefreshToken)
            .where(
                RefreshToken.user_id == user.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await session.execute(
            sa.update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.id != row.id,
                PasswordResetToken.consumed_at.is_(None),
            )
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )
        await session.flush()

    # -- changing the password while signed in ------------------------------

    @staticmethod
    async def change_password(
        session,
        *,
        user_id: uuid.UUID,
        current_password: str,
        new_password: str,
        keep_token_hash: str | None = None,
        ip: str | None = None,
    ) -> int:
        """Replace the password of a SIGNED-IN account, keeping this device signed in.

        The recovery email stays the way back in for someone who has lost the
        password; this is the path for someone who still has it and does not want
        to wait for a link. Three guards, in order: the current password must
        prove the request, the new one must differ, and the tenant's strength
        policy must accept it.

        Every other refresh chain is revoked, so a password change is also a
        sign-out-everywhere-else — the reason someone changes it. The caller's own
        chain survives (`keep_token_hash`), and `auth_version` moves so access
        tokens minted before this moment stop working.

        Returns how many other sessions were revoked.
        """
        now = _now()
        user = (
            await session.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise PermissionDeniedError("account not available")
        if not await verify_password_async(current_password, user.password_hash):
            raise ValidationError("current password is incorrect")
        if current_password == new_password:
            raise ValidationError("the new password must be different from the current one")

        user_tenant_id = (
            await session.execute(
                select(TenantUser.tenant_id)
                .where(TenantUser.user_id == user.id, TenantUser.is_default.is_(True))
                .limit(1)
            )
        ).scalar_one_or_none()
        _validate_password_strength(
            new_password,
            required=await _tenant_strong_passwords_required(session, user_tenant_id),
        )

        user.password_hash = await hash_password_async(new_password)
        user.auth_version = int(user.auth_version or 0) + 1

        conditions = [RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)]
        if keep_token_hash:
            conditions.append(RefreshToken.token_hash != keep_token_hash)
        result = await session.execute(
            sa.update(RefreshToken).where(*conditions).values(revoked_at=now)
        )
        await session.flush()

        await _record_security_event(
            "password_changed",
            details={"sessions_revoked": int(result.rowcount or 0)},
            ip=ip,
            tenant_id=user_tenant_id,
            actor_user_id=user.id,
        )
        return int(result.rowcount or 0)

    # -- email verification (audit finding 3: account pre-hijack) -----------

    @staticmethod
    async def queue_email_verification(session, *, user: User) -> bool:
        """Queue a verification email for `user`; False when deliberately skipped."""
        if user.email_verified:
            return False
        now = _now()
        recent = (
            await session.execute(
                select(EmailVerificationToken.id)
                .where(
                    EmailVerificationToken.user_id == user.id,
                    EmailVerificationToken.requested_at > now - timedelta(seconds=60),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if recent is not None:
            return False

        await session.execute(
            sa.update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user.id,
                EmailVerificationToken.consumed_at.is_(None),
            )
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )

        from app.core.secrets import get_envelope_store

        token = secrets.token_urlsafe(32)
        session.add(
            EmailVerificationToken(
                user_id=user.id,
                token_hash=_hash_token(token),
                encrypted_token=get_envelope_store().encrypt(token),
                requested_at=now,
                expires_at=now + timedelta(hours=24),
                next_attempt_at=now,
            )
        )
        await session.flush()
        return True

    @staticmethod
    async def request_email_verification(session, *, email: str) -> None:
        """The resend endpoint's engine: neutral, like request_password_reset."""
        user = (
            await session.execute(select(User).where(User.email == email.strip().lower()))
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            return
        await AuthService.queue_email_verification(session, user=user)

    @staticmethod
    async def verify_email(session, *, token: str) -> User:
        """Consume one verification link and mark the account's email proven."""
        now = _now()
        row = (
            await session.execute(
                select(EmailVerificationToken)
                .where(EmailVerificationToken.token_hash == _hash_token(token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.consumed_at is not None or row.expires_at <= now:
            raise ValidationError("email verification link is invalid or expired")

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise ValidationError("email verification link is invalid or expired")

        user.email_verified = True
        row.consumed_at = now
        row.encrypted_token = ""
        row.lease_expires_at = None
        await session.execute(
            sa.update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user.id,
                EmailVerificationToken.id != row.id,
                EmailVerificationToken.consumed_at.is_(None),
            )
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )
        await session.flush()
        return user

    @staticmethod
    async def switch_tenant(
        session, *, user: User, tenant_id: uuid.UUID, refresh_token: str
    ) -> TokenPair:
        if not user.is_active:
            raise PermissionDeniedError("account disabled")
        await session.execute(
            sa.text("SELECT set_config(:guc, :user_id, true)"),
            {"guc": "app.user_id", "user_id": str(user.id)},
        )
        membership = (
            await session.execute(
                select(TenantUser).where(
                    TenantUser.user_id == user.id, TenantUser.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if membership is None:
            await _record_security_event(
                "cross_tenant_access_denied",
                details={"requested_tenant_id": str(tenant_id)},
                actor_user_id=user.id,
            )
            raise PermissionDeniedError("not a member of this tenant")
        await AuthService._assert_tenant_allows_login(session, tenant_id, user_id=user.id)
        if not refresh_token:
            raise PermissionDeniedError("no refresh token supplied")
        old_hash = _hash_token(refresh_token)
        now = _now()
        row = (
            await session.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == old_hash, RefreshToken.user_id == user.id
                )
            )
        ).scalar_one_or_none()
        if row is None or row.revoked_at is not None or row.expires_at <= now:
            raise PermissionDeniedError("invalid or expired refresh token")
        row.revoked_at = now
        return AuthService._issue_pair(
            session,
            user,
            tenant_id,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, tenant_id),
        )

    # -- internals ---------------------------------------------------------

    @staticmethod
    async def _resolve_access_ttl(session, tenant_id: uuid.UUID | None) -> int | None:
        """``team.session_timeout_minutes`` → access-token TTL in seconds.

        Returns ``None`` when the setting is absent or zero (no limit).
        Reads via ``app.core.settings_read`` to avoid the import cycle
        (identity → settings would grow the cyclic SCC).
        """
        if tenant_id is None:
            return None
        from app.core.settings_read import resolve_setting

        timeout_minutes = await resolve_setting(session, tenant_id, "team.session_timeout_minutes")
        if timeout_minutes and timeout_minutes > 0:
            return timeout_minutes * 60
        return None

    @staticmethod
    def _issue_pair(
        session,
        user: User,
        tenant_id: uuid.UUID | None,
        *,
        user_agent: str | None = None,
        ip: str | None = None,
        access_ttl_seconds: int | None = None,
    ) -> TokenPair:
        settings = get_settings()
        claims: dict = {"tenant_id": str(tenant_id)} if tenant_id else {}
        claims["auth_version"] = int(getattr(user, "auth_version", 0) or 0)
        if getattr(user, "is_platform_admin", False):
            claims["is_platform_admin"] = True
        access = create_access_token(str(user.id), claims, ttl_seconds=access_ttl_seconds)
        refresh = create_refresh_token(str(user.id), claims)
        session.add(
            RefreshToken(
                user_id=user.id,
                token_hash=_hash_token(refresh),
                tenant_id=tenant_id,
                expires_at=_now() + timedelta(seconds=settings.refresh_token_ttl_seconds),
                user_agent=user_agent,
                ip=ip,
            )
        )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=settings.access_token_ttl_seconds,
        )

    @staticmethod
    async def _audit(session, actor_user_id, action, resource_type, resource_id, tenant_id=None):
        await _record_audit(session, tenant_id, actor_user_id, action, resource_type, resource_id)
