"""AuthService — registration, login, MFA, tokens, password reset, email verification.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import select

from app.core import auth_lockout
from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import (
    AccountInactiveError,
    PermissionDeniedError,
    SessionRevokedError,
    UnauthenticatedError,
    ValidationError,
)
from app.core.ids import uuid7
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password_async,
    verify_password_async,
)
from app.modules.identity.errors import (
    AccountLockedError,
    AccountNotFoundError,
    AccountUnavailableError,
    CurrentPasswordIncorrectError,
    EmailNotVerifiedError,
    InvalidCredentialsError,
    ResetTokenInvalidError,
    VerificationTokenInvalidError,
    WeakPasswordError,
)
from app.modules.identity.models import (
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    Role,
    Tenant,
    TenantUser,
    User,
    Workspace,
)
from app.modules.identity.schemas import TokenPair
from app.modules.identity.security_notices import (
    NEW_DEVICE,
    PASSWORD_CHANGED,
    describe_device,
    enqueue_security_notice,
    local_time_text,
)
from app.modules.identity.services._common import (
    _REFRESH_REUSE_GRACE_SECONDS,
    EmailAlreadyRegistered,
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

_ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def account_locked_error(status: auth_lockout.LockoutStatus) -> AccountLockedError:
    """The lockout refusal, with the wait the caller actually has.

    "حاول مرة أخرى بعد قليل" leaves the person guessing and invites an immediate
    retry that is refused again. The remaining lock time is already known from
    Redis, so the sentence states it in whole minutes (rounded up) and the same
    number rides in ``Retry-After`` and the body's ``retry_after``.
    """
    minutes = max(1, -(-int(status.retry_after_seconds) // 60))
    return AccountLockedError(
        f"محاولات دخول كثيرة خاطئة. حاول مرة أخرى بعد {minutes} دقيقة.".translate(_ARABIC_DIGITS),
        retry_after_seconds=status.retry_after_seconds,
    )


logger = logging.getLogger(__name__)


def _get_state_policies():
    global _STATE_POLICIES
    if _STATE_POLICIES is None:
        from app.modules.identity.services.lifecycle import STATE_POLICIES

        _STATE_POLICIES = STATE_POLICIES
    return _STATE_POLICIES


class GoogleMfaRequired(PermissionDeniedError):
    """Google sign-in refused because the account has MFA (use password + code)."""


def _validate_password_strength(password: str, *, required: bool, email: str | None = None) -> None:
    """Check a password against the tenant's policy (see password_policy.check).

    ``security.require_strong_passwords`` (default on) asks for twelve characters
    with letters and digits; a tenant that turns it off falls back to the eight
    character floor, never to "anything". Both branches refuse a known password
    and one built from the account's own email address.
    """
    from app.modules.identity.password_policy import check

    check(password, required=required, email=email)


async def _tenant_strong_passwords_required(session, tenant_id: uuid.UUID | None) -> bool:
    """Read ``security.require_strong_passwords`` via the settings resolver.

    Uses ``app.core.settings_read`` (in ``app.core``, not ``app.modules.settings``)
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


def unverified_login_blocked(*, email_verified: bool, link_delivered: bool) -> bool:
    """Should this sign-in be refused because the address was never confirmed?

    Only when a verification link has really been delivered: an account that never
    received one has had no way to confirm, and refusing it would make an email
    outage permanent for that person. A verified account is never refused.
    """
    return (not email_verified) and link_delivered


async def _verification_link_was_delivered(session, user_id: uuid.UUID) -> bool:
    """Did we ever hand this account a verification link that could be clicked?"""
    row = (
        await session.execute(
            select(EmailVerificationToken.id)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.sent_at.is_not(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return row is not None


# Arabic letters transliterated to the Latin slug alphabet, so a store named
# in Arabic still gets a readable URL slug ("براند كوتون" -> "brand-kwtwn")
# instead of an empty one. Shopify does the same: the store name a merchant
# types becomes their store URL, transliterated, never the email address.
_ARABIC_TO_LATIN = {
    "ا": "a",
    "أ": "a",
    "إ": "i",
    "آ": "a",
    "ٱ": "a",
    "ب": "b",
    "ت": "t",
    "ث": "th",
    "ج": "j",
    "ح": "h",
    "خ": "kh",
    "د": "d",
    "ذ": "dh",
    "ر": "r",
    "ز": "z",
    "س": "s",
    "ش": "sh",
    "ص": "s",
    "ض": "d",
    "ط": "t",
    "ظ": "z",
    "ع": "a",
    "غ": "gh",
    "ف": "f",
    "ق": "q",
    "ك": "k",
    "ل": "l",
    "م": "m",
    "ن": "n",
    "ه": "h",
    "و": "w",
    "ي": "y",
    "ى": "a",
    "ة": "a",
    "ء": "a",
    "ئ": "y",
    "ؤ": "w",
    "٠": "0",
    "١": "1",
    "٢": "2",
    "٣": "3",
    "٤": "4",
    "٥": "5",
    "٦": "6",
    "٧": "7",
    "٨": "8",
    "٩": "9",
}


def _slugify_store_name(name: str) -> str:
    """A URL slug from a store/brand name (Arabic transliterated, Latin kept).

    Returns "" when nothing in the name survives as a slug character, so the
    caller can fall back to a generated slug instead of inventing one from
    the owner's email address.
    """
    out: list[str] = []
    for char in name:
        if "a" <= char.lower() <= "z" or char in "0123456789":
            out.append(char.lower())
        elif char in _ARABIC_TO_LATIN:
            out.append(_ARABIC_TO_LATIN[char])
        elif char.isspace() or char in "-_.":
            out.append("-")
        # Diacritics and anything else are dropped, never kept raw.
    return re.sub(r"-+", "-", "".join(out)).strip("-")[:40].strip("-")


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
        phone: str | None = None,
        sector: str | None = None,
        branches: str | None = None,
        visitor_id: str | None = None,
        email_verified: bool = False,
        country_code: str | None = None,
        terms_accepted: bool | None = None,
        offer_activity_setup: bool = False,
        # F16: the pricing plan the signup came from (?plan=<code>). Resolved
        # by billing in seed_tenant_defaults; None = the starter default.
        plan_code: str | None = None,
    ) -> tuple[User, Tenant]:
        """Create user + tenant + owner membership + seeded defaults.

        ``password=None`` and ``email_verified=True`` are for an identity the
        provider already proved (Google sign-in): the account gets an empty
        password hash (``verify_password`` never accepts it, so it can only be
        entered through the provider or after a password reset) and no
        verification email is sent.

        The store/brand name is REQUIRED: it names the tenant and its
        workspace, and the tenant slug is derived from it (transliterated
        when Arabic). Nothing here is ever derived from the email address
        for the store or the workspace — Shopify and Slack both ask for the
        store/workspace name as a required signup step instead of inventing
        one from the email. The email local part is still used as a
        last-resort fallback for the USER's own display name only
        (``full_name``), never for the store or workspace.
        """
        from app.core.errors import ConflictError

        # The store name is the tenant's name: cleaned, and refused (400)
        # when missing rather than silently replaced by the email.
        store_name = " ".join((tenant_name or "").split())
        if not store_name:
            raise ValidationError(
                "a store name is required to create an account: the store/brand "
                "name names the tenant and its workspace, and is never derived "
                "from the email address"
            )
        tenant_name = store_name

        local_part = email.split("@", 1)[0]
        # Display name ignores plus-addressing and trailing unique suffixes
        # ("hamed.adel+a12@x.com", "hamed.adel-3f2a1b@x.com" -> "Hamed Adel").
        # This feeds ONLY the user's own name (full_name below): a store or
        # workspace must never be named after an email address.
        segments = [seg for seg in re.split(r"[._-]+", local_part.split("+", 1)[0]) if seg]
        if len(segments) > 1 and re.fullmatch(r"\d+|[0-9a-f]{6,}", segments[-1]):
            segments = segments[:-1]
        display_name = " ".join(segments).strip().title() or local_part
        full_name = full_name or display_name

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
                email=email,
            )

        if tenant_slug is None:
            # The slug comes from the STORE name, transliterated when Arabic
            # ("براند كوتون" -> "brand-kwtwn"). A name with no slug characters
            # at all gets a generated slug, never the owner's email.
            base = _slugify_store_name(tenant_name) or f"store-{uuid.uuid4().hex[:6]}"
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
        user = User(
            id=uuid.uuid4(),
            email=email.strip().lower(),
            password_hash=await hash_password_async(password) if password else "",
            full_name=full_name,
            phone=phone,
            email_verified=email_verified,
        )
        # fe2026120315 — one store, exactly one workspace: tenants.workspace_id
        # is NOT NULL, and the two rows reference each other, so the workspace
        # is created FIRST as a standalone workspace (tenant_id NULL is legal)
        # and the tenant points at it from birth; the back-link below makes it
        # the tenant's born-in workspace. The workspace is flushed on its own
        # FIRST: the two tables form an FK cycle, so one flush cannot order
        # the inserts and the tenant row would point at a workspace that does
        # not exist yet. The registration stays one atomic transaction — a
        # failure anywhere still rolls everything back. The ids are assigned
        # explicitly: column defaults fire at flush, so workspace.id / user.id
        # would still be None when the other row points at them.
        workspace = Workspace(
            id=uuid7(),
            tenant_id=None,
            owner_user_id=user.id,
            name=f"{tenant_name} Main Workspace",
            slug="main",
        )
        # Bind the user GUC BEFORE the workspace insert: the INSERT ... RETURNING
        # needs the row to pass the workspaces USING policy too, and the
        # tenant-less row is admitted only via the owner branch
        # (owner_user_id = app.user_id).
        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
        )
        session.add_all([user, workspace])
        await session.flush()
        tenant = Tenant(
            slug=tenant_slug,
            name=tenant_name,
            signup_visitor_id=visitor_id,
            workspace_id=workspace.id,
        )
        if country_code is not None:
            tenant.country_code = country_code
        session.add(tenant)
        await session.flush()
        # Bind BEFORE the back-link: the workspaces UPDATE policy admits the
        # row while it is still tenant-less only via the owner branch
        # (owner_user_id = app.user_id), and admits the new tenant link only
        # once app.tenant_id is bound — with neither GUC the UPDATE matches
        # no row and the flush raises StaleDataError.
        await bind_tenant(session, tenant.id)
        workspace.tenant_id = tenant.id
        await session.flush()
        session.add(
            TenantUser(tenant_id=tenant.id, user_id=user.id, role_id=owner_role.id, is_default=True)
        )
        await session.flush()
        from app.modules.identity.bootstrap import (
            provision_default_workspace,
            seed_tenant_defaults,
        )

        # Atomic provisioning: the workspace, the owner's grant on it and the
        # main branch are created in this same transaction, before any seed
        # row that assumes they exist. A registration must never land an
        # account without a workspace (49 of 75 pre-wipe tenants had none).
        provisioned = await provision_default_workspace(
            session, tenant=tenant, user=user, owner_role_id=owner_role.id
        )
        # Seed under the new workspace scope: seed_tenant_defaults reads
        # current_scope() — a ContextVar, not the RLS GUCs — for the
        # calendar / SLA workspace_id, so without this the seeded rows
        # land NULL-scoped even though the workspace already exists.
        from app.core.tenancy import reset_current_scope, set_current_scope

        scope_token = set_current_scope(
            provisioned.get("workspace_id"), provisioned.get("location_id")
        )
        try:
            await seed_tenant_defaults(session, tenant.id, plan_code=plan_code, email=email)
        finally:
            reset_current_scope(scope_token)
        if sector or branches:
            ts_now = _now()
            sec_val = sector.strip().lower() if sector else None
            upsert_setting_sql = """
                INSERT INTO tenant_settings (
                    id, tenant_id, key, scope, scope_id, value, updated_at
                ) VALUES (
                    :id, :tenant_id, :key, 'tenant', NULL, CAST(:value AS jsonb), :now
                )
                ON CONFLICT (tenant_id, key, scope, scope_id)
                DO UPDATE SET value = CAST(:value AS jsonb), updated_at = :now
            """
            if sector:
                await session.execute(
                    sa.text(upsert_setting_sql),
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": tenant.id,
                        "key": "business.sector",
                        "value": json.dumps({"v": sector}),
                        "now": ts_now,
                    },
                )
                if sec_val in ("apparel", "pharmacy", "restaurant", "general"):
                    await session.execute(
                        sa.text(upsert_setting_sql),
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": tenant.id,
                            "key": "business.vertical",
                            "value": json.dumps({"v": sec_val}),
                            "now": ts_now,
                        },
                    )
                    if sec_val == "apparel":
                        try:
                            from app.core.shop_type import choose_vertical

                            await choose_vertical(session, tenant.id, "apparel", user_id=user.id)
                        except Exception:
                            pass
            if branches:
                await session.execute(
                    sa.text(upsert_setting_sql),
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": tenant.id,
                        "key": "business.branches",
                        "value": json.dumps({"v": branches}),
                        "now": ts_now,
                    },
                )
        # The brand name starts as the store name the owner typed at signup. The
        # brand-identity page reads ``business.trade_name`` and nothing ever wrote it, so a
        # new shop opened that page to an empty field even though the store name was
        # registered. Seeded here — for every registration, not only when a sector or
        # branch count was given — so the receipt, the e-invoice seller and the page all
        # read the name the owner already gave. The owner can still change it later; the
        # upsert only fills the first value.
        await session.execute(
            sa.text(
                """
                INSERT INTO tenant_settings (
                    id, tenant_id, key, scope, scope_id, value, updated_at
                ) VALUES (
                    :id, :tenant_id, :key, 'tenant', NULL, CAST(:value AS jsonb), :now
                )
                ON CONFLICT (tenant_id, key, scope, scope_id)
                DO NOTHING
                """
            ),
            {
                "id": uuid.uuid4(),
                "tenant_id": tenant.id,
                "key": "business.trade_name",
                "value": json.dumps({"v": tenant_name}),
                "now": _now(),
            },
        )
        await session.flush()
        if offer_activity_setup or terms_accepted is True:
            from app.core.tenancy import dispatch_signup_choices_hooks

            await dispatch_signup_choices_hooks(
                session,
                tenant.id,
                user.id,
                {"offer_activity_setup": offer_activity_setup, "terms_accepted": terms_accepted},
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
            raise account_locked_error(lock_status)
        user = (
            await session.execute(select(User).where(User.email == email.strip().lower()))
        ).scalar_one_or_none()
        if user is None:
            # The address is not registered. The answer says so: the person is a
            # named B2B customer or an invited colleague, and "no account with
            # this email" is the only message that tells them what to do next.
            # The per-email pre-auth budget, not a vague sentence, is what stops
            # someone walking an address list.
            await _record_security_event(
                "login_unknown_email",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
                ip=ip,
            )
            await _lockout_op(auth_lockout.record_failure, ip=ip, email=email)
            raise AccountNotFoundError()
        if not await verify_password_async(password, user.password_hash):
            await _record_security_event(
                "login_failure",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
                ip=ip,
            )
            await _lockout_op(auth_lockout.record_failure, ip=ip, email=email)
            raise InvalidCredentialsError()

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
        # An unverified account is refused at the door only when it has actually
        # been given a link to click. Accounts created while mail delivery was off
        # never received one, and locking them out would punish them for an outage
        # they could not see; the moment a verification mail is delivered, the
        # promise made on the register screen is enforceable.
        if unverified_login_blocked(
            email_verified=bool(user.email_verified),
            link_delivered=await _verification_link_was_delivered(session, user.id),
        ):
            await _record_security_event(
                "login_blocked_unverified",
                details={"email_domain": email.split("@")[-1] if "@" in email else ""},
                ip=ip,
                actor_user_id=user.id,
            )
            raise EmailNotVerifiedError()

        # fe2026120315 — the default tenant comes from the workspace grant
        # too: a workspace-only member (no tenant_users row) lands in their
        # workspace's store instead of nowhere.
        from app.modules.identity.deps import default_tenant_for_user

        tenant_id = await default_tenant_for_user(session, user_id=user.id)
        if tenant_id is not None:
            try:
                await AuthService._assert_tenant_allows_login(
                    session, tenant_id, user_id=user.id, ip=ip
                )
            except PermissionDeniedError:
                from app.modules.identity.deps import tenant_ids_for_user

                candidates = [
                    tid
                    for tid in await tenant_ids_for_user(session, user_id=user.id)
                    if tid != tenant_id
                ]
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
        # The known-device question must be answered BEFORE the pair is issued:
        # issuing writes a refresh row for this very user agent, so a count taken
        # afterwards always finds one and the alert could never fire. That is
        # exactly how the queue stayed empty while every sign-in looked fine.
        known_device = await AuthService._user_agent_is_known(
            session, user_id=user.id, user_agent=user_agent
        )
        pair = AuthService._issue_pair(
            session,
            user,
            tenant_id,
            user_agent=user_agent,
            ip=ip,
            access_ttl_seconds=await AuthService._resolve_access_ttl(session, tenant_id),
        )
        await AuthService._queue_new_device_notice(
            session,
            user=user,
            tenant_id=tenant_id,
            user_agent=user_agent,
            known_device=known_device,
        )
        return pair, user, tenant_id

    @staticmethod
    async def login_with_google(
        session,
        *,
        email: str,
        email_verified: bool,
        tenant_name: str | None = None,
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

        ``tenant_name`` is the store/brand name the person typed on the
        sign-up page BEFORE the Google round trip (carried in the signed
        OAuth state): Slack asks for the workspace name after Google sign-in
        rather than skipping the step, and so do we — a new Google account
        with no store name is refused instead of being named after the email.
        """
        email = email.strip().lower()
        if not email_verified:
            raise EmailNotVerifiedError("google email is not verified")

        user = (
            await session.execute(select(User).where(sa.func.lower(User.email) == email))
        ).scalar_one_or_none()

        if user is None:
            user, tenant = await AuthService.register(
                session,
                tenant_name=tenant_name,
                tenant_slug=None,
                email=email,
                password=None,
                full_name=full_name,
                visitor_id=visitor_id,
                email_verified=True,
            )
            tenant_id: uuid.UUID | None = tenant.id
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
                raise EmailNotVerifiedError("account email is not verified")
            await session.execute(
                sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
            )
            # fe2026120315 — same workspace-aware default as password login.
            from app.modules.identity.deps import default_tenant_for_user

            tenant_id = await default_tenant_for_user(session, user_id=user.id)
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
            raise AccountUnavailableError()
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
            raise SessionRevokedError("invalid refresh token")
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
                raise SessionRevokedError("refresh token revoked")
            await _record_security_event(
                "token_refresh_race_tolerated",
                details={"token_id": str(row.id), "age_seconds": round(age_seconds, 3)},
                ip=ip,
                tenant_id=row.tenant_id,
                actor_user_id=row.user_id,
            )
        if row.expires_at < _now():
            raise SessionRevokedError("refresh token expired")

        user = (await session.execute(select(User).where(User.id == row.user_id))).scalar_one()
        if not user.is_active:
            raise AccountInactiveError("account disabled")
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
            now = _now()
            row.revoked_at = now
            # Refreshing a just-revoked token is tolerated on purpose, so two tabs
            # rotating at the same instant do not sign the person out. That grace
            # would also hand a brand-new pair to the token the user just logged
            # out, which makes "log out" mean "still signed in for a minute" on a
            # shared machine. Expiring the row closes that door without touching
            # rotation: a rotated row keeps its original expiry.
            row.expires_at = now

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
            raise ResetTokenInvalidError()

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise ResetTokenInvalidError()

        # Find the user's tenant so we can read the strong-password setting.
        # fe2026120315 — a workspace-only member has no tenant_users row, so
        # the default tenant comes from the workspace grant too.
        from app.modules.identity.deps import default_tenant_for_user

        user_tenant_id = await default_tenant_for_user(session, user_id=user.id)
        _validate_password_strength(
            password,
            required=await _tenant_strong_passwords_required(session, user_tenant_id),
            email=user.email,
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
            raise AccountUnavailableError()
        if not await verify_password_async(current_password, user.password_hash):
            raise CurrentPasswordIncorrectError()
        if current_password == new_password:
            raise WeakPasswordError("the new password must be different from the current one")

        # fe2026120315 — the default tenant comes from the workspace grant
        # too (same lookup as the reset path above).
        from app.modules.identity.deps import default_tenant_for_user

        user_tenant_id = await default_tenant_for_user(session, user_id=user.id)
        _validate_password_strength(
            new_password,
            required=await _tenant_strong_passwords_required(session, user_tenant_id),
            email=user.email,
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
        try:
            await enqueue_security_notice(
                session,
                user_id=user.id,
                tenant_id=user_tenant_id,
                email=user.email,
                kind=PASSWORD_CHANGED,
            )
        except Exception:  # noqa: BLE001 - the change already succeeded
            logger.warning("password change notice could not be queued", exc_info=True)
        return int(result.rowcount or 0)

    # -- email verification (audit finding 3: account pre-hijack) -----------

    @staticmethod
    async def _user_agent_is_known(session, *, user_id, user_agent: str | None) -> bool:
        """Whether this user agent already held a session for the account.

        Read before the new refresh token is written, because that token carries
        the same user agent and would otherwise count as its own precedent.
        A read that fails counts as known: a missing alert beats a false one.
        """
        try:
            known = await session.execute(
                sa.select(sa.func.count())
                .select_from(RefreshToken)
                .where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.user_agent == user_agent,
                )
            )
            return int(known.scalar_one() or 0) > 0
        except Exception:  # noqa: BLE001 - best effort, never fails a sign-in
            logger.warning("new device notice: device lookup failed", exc_info=True)
            return True

    @staticmethod
    async def _queue_new_device_notice(
        session,
        *,
        user: User,
        tenant_id: uuid.UUID | None,
        user_agent: str | None,
        known_device: bool = False,
    ) -> None:
        """Queue the new-device alert when this user agent never held a session.

        A sign-in that already succeeded must not fail because a security email
        could not be queued, so the whole block is best effort and logs instead
        of raising. The row is written in the request's own transaction; the
        worker sends it, never this path.
        """
        label = describe_device(user_agent)
        if not label or known_device:
            return
        try:
            await enqueue_security_notice(
                session,
                user_id=user.id,
                tenant_id=tenant_id,
                email=user.email,
                kind=NEW_DEVICE,
                device_label=label,
                when_text=local_time_text(datetime.now(UTC)),
            )
        except Exception:  # noqa: BLE001 - a failed alert never fails a sign-in
            logger.warning("new device notice could not be queued", exc_info=True)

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
            raise VerificationTokenInvalidError()

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise VerificationTokenInvalidError()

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
            # fe2026120315 — a workspace-only member holds no tenant_users
            # row; the grant on the store's owning workspace is membership.
            from app.modules.identity.deps import resolve_effective_membership

            _, _, is_member = await resolve_effective_membership(
                session, user_id=user.id, tenant_id=tenant_id
            )
            if not is_member:
                await _record_security_event(
                    "cross_tenant_access_denied",
                    details={"requested_tenant_id": str(tenant_id)},
                    actor_user_id=user.id,
                )
                raise PermissionDeniedError("not a member of this tenant")
        await AuthService._assert_tenant_allows_login(session, tenant_id, user_id=user.id)
        if not refresh_token:
            raise UnauthenticatedError("no refresh token supplied")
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
