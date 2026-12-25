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
    RateLimitExceededError,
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
    VerificationCodeLockedError,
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


def _is_tenant_slug_conflict(exc: Exception) -> bool:
    """True only for the tenants.slug unique index, nothing else.

    The slug-retry loop must not swallow an unrelated integrity failure
    (a broken FK, another unique index) and retry it six times with new
    slugs: that failure is real and must surface as itself.
    """
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint:
        return constraint == "tenants_slug_key"
    return "tenants_slug_key" in str(getattr(exc, "orig", exc))


#: Abuse ceiling on "+ new app" provisioning per account per day
#: (review team 3, S3-SEC-6). This is NOT a pricing cap — how many apps
#: an account may own, and whether later apps get trials, is HAMED's
#: product decision. Five creations a day is far above any real owner
#: adding shops, and far below trial-farming / provisioning churn.
APP_CREATE_DAILY_LIMIT = 5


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


def unverified_login_blocked(*, email_verified: bool, code_delivered: bool) -> bool:
    """Should this sign-in be refused because the address was never confirmed?

    Only when a verification code has really been delivered: an account that never
    received one has had no way to confirm, and refusing it would make an email
    outage permanent for that person. A verified account is never refused.
    """
    return (not email_verified) and code_delivered


async def _verification_code_was_delivered(session, user_id: uuid.UUID) -> bool:
    """Did we ever hand this account a verification code that could be typed in?"""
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


async def _seed_setting_history(session, tenant_id, key, user_id, now) -> None:
    """Record the first write of a registration-seeded setting in the history.

    The seeds in register() write tenant_settings with raw SQL (no identity ->
    settings import, which would close a cycle), so SettingsService.set — and
    its history row — never runs for them. A setting with no history is
    invisible to restore_to_snapshot: the restore reconstructs the past from
    history alone, so a history-less override looks "added after the snapshot"
    and a restore to before registration resets the brand name the owner typed
    at signup (or the sector/branches the signup form captured). The row is
    the first write (old_value NULL, source "preset", the value read off the
    live row so a conflicting upsert is recorded as it stands), and it is only
    added while no history exists yet for the key, so a re-run never invents
    a second first write.
    """
    await session.execute(
        sa.text(
            """
            INSERT INTO tenant_settings_history (
                id, tenant_id, setting_id, key, scope, scope_id,
                old_value, new_value, action, changed_by, source, created_at
            )
            SELECT :hid, ts.tenant_id, ts.id, ts.key, 'tenant', NULL,
                NULL, ts.value, 'set', :user_id, 'preset', :now
            FROM tenant_settings ts
            WHERE ts.tenant_id = :tenant_id
                AND ts.key = :key AND ts.scope = 'tenant' AND ts.scope_id IS NULL
                AND NOT EXISTS (
                    SELECT 1 FROM tenant_settings_history h
                    WHERE h.tenant_id = :tenant_id AND h.key = :key
                        AND h.scope = 'tenant' AND h.scope_id IS NULL
                )
            """
        ),
        {
            "hid": uuid.uuid4(),
            "tenant_id": tenant_id,
            "key": key,
            "user_id": user_id,
            "now": now,
        },
    )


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
        # The app (vertical) the owner chose on the signup card. Explicit
        # wins; otherwise the sector maps onto it (apparel -> apparel,
        # retail -> general). Validated against the one live-vertical list.
        vertical: str | None = None,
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

        # The slug is resolved inside _create_tenant_for_user (from the store
        # name, transliterated when Arabic) so a second app reuses the same
        # rule instead of growing a second copy of it.
        user = User(
            id=uuid.uuid4(),
            email=email.strip().lower(),
            password_hash=await hash_password_async(password) if password else "",
            full_name=full_name,
            phone=phone,
            email_verified=email_verified,
        )
        tenant, _workspace = await AuthService._create_tenant_for_user(
            session,
            user=user,
            tenant_name=tenant_name,
            tenant_slug=tenant_slug,
            country_code=country_code,
            phone=None,
            sector=sector,
            vertical=vertical,
            branches=branches,
            visitor_id=visitor_id,
            plan_code=plan_code,
            offer_activity_setup=offer_activity_setup,
            terms_accepted=terms_accepted,
        )
        if not email_verified:
            await AuthService.queue_email_verification(session, user=user)
        await AuthService._audit(
            session, None, "auth.registered", "user", str(user.id), tenant_id=tenant.id
        )
        return user, tenant

    @staticmethod
    async def _create_tenant_for_user(
        session,
        *,
        user: User,
        tenant_name: str,
        tenant_slug: str | None = None,
        country_code: str | None = None,
        # The shop's own phone (the new store's contact, written to the
        # business.phone setting). Registration keeps the owner's personal
        # phone on the User row instead and passes None here.
        phone: str | None = None,
        sector: str | None = None,
        vertical: str | None = None,
        branches: str | None = None,
        # The vertical's setup answers (the "+ new app" screen's shop-data
        # fields, frontend apps.js createApp): stored as business.*
        # settings on the new tenant, never on the first app.
        city: str | None = None,
        tables: str | None = None,
        service_model: str | None = None,
        licence_number: str | None = None,
        visitor_id: str | None = None,
        plan_code: str | None = None,
        offer_activity_setup: bool = False,
        terms_accepted: bool | None = None,
    ) -> tuple[Tenant, Workspace]:
        """Create the tenant + workspace + seeded defaults for an EXISTING user.

        The shared provisioning behind ``register()`` (a fresh account) and
        ``create_app()`` (a second app for the same account): one store,
        exactly one workspace, one starter subscription, the vertical set
        reliably, and the first-run setup offered. One atomic transaction —
        a failure anywhere rolls everything back, so a second app never
        lands half-built next to the first.

        The vertical is resolved here, once: an explicit ``vertical`` wins,
        otherwise the signup ``sector`` maps onto it (apparel -> apparel,
        retail -> the general shop); an unknown sector stores its answer
        without a vertical, exactly as before. A vertical that is not live
        is refused, never silently replaced by the default.
        """
        from app.core.errors import ConflictError
        from app.core.verticals import normalize_vertical, vertical_for_sector

        # The frontend's general-shop card is "retail": normalize_vertical
        # maps it to "general" (like a sector does). Anything else that is
        # not live is refused, never silently replaced by the default.
        normalized_vertical = normalize_vertical(vertical) if vertical is not None else None
        if vertical is not None and normalized_vertical is None:
            raise ValidationError(f"vertical is not live yet: {vertical}")
        effective_vertical = normalized_vertical or vertical_for_sector(sector)

        base: str | None = None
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
            # Born-in vertical on the tenant row too, so the legacy
            # fallback (core.verticals) can never call a general shop
            # 'apparel' from the column default. No vertical chosen
            # means the plain general shop, fail-closed for
            # apparel-only surfaces.
            application_key=effective_vertical or "general",
        )
        if country_code is not None:
            tenant.country_code = country_code
        # Born on its market's clock: country_code defaults to EG in the
        # schema, but timezone stayed NULL, so every NULL-reader fell
        # through to UTC (notifications screen, quiet hours, analytics
        # days) for a shop that never opened the timezone setting.
        from app.core.country import get_country

        _country = get_country(tenant.country_code)
        if _country is not None:
            tenant.timezone = _country.default_timezone
            tenant.currency = _country.currency
            tenant.dialect = _country.default_dialect
        # The slug check above is check-then-insert: two shops with the same
        # name registering at the same moment both see the slug free, and the
        # loser's flush died on tenants_slug_key as a 500. The unique index
        # is the real arbiter — retry the insert inside a savepoint with a
        # suffixed slug (auto-generated slugs only; an explicitly requested
        # slug that collides is a conflict, exactly as checked above).
        from sqlalchemy.exc import IntegrityError

        # Captured before any savepoint rollback can expire the ORM rows:
        # reading workspace.id / user.id / owner_role.id after a rollback
        # would lazy-load in async context (MissingGreenlet) and turn the
        # retry itself into the 500. Every later use in this function reads
        # these plain values, never the possibly-expired objects.
        _workspace_id = workspace.id
        _user_id = user.id
        _user_email = user.email
        _owner_role_id = owner_role.id
        _slug_retried = False
        for _slug_attempt in range(6):
            try:
                async with session.begin_nested():
                    session.add(tenant)
                    await session.flush()
                break
            except IntegrityError as exc:
                # Only the slug race retries. Any other integrity failure —
                # and an explicitly requested slug — surfaces as itself.
                if base is None or _slug_attempt == 5 or not _is_tenant_slug_conflict(exc):
                    raise
                _slug_retried = True
                # No expunge: the savepoint rollback already detached the
                # failed row, and expunging a detached object raises.
                tenant = Tenant(
                    slug=f"{base}-{uuid.uuid4().hex[:6]}",
                    name=tenant_name,
                    signup_visitor_id=visitor_id,
                    workspace_id=_workspace_id,
                    application_key=effective_vertical or "general",
                )
                if country_code is not None:
                    tenant.country_code = country_code
                _country = get_country(tenant.country_code)
                if _country is not None:
                    tenant.timezone = _country.default_timezone
                    tenant.currency = _country.currency
                    tenant.dialect = _country.default_dialect
        # Bind BEFORE the back-link: the workspaces UPDATE policy admits the
        # row while it is still tenant-less only via the owner branch
        # (owner_user_id = app.user_id), and admits the new tenant link only
        # once app.tenant_id is bound — with neither GUC the UPDATE matches
        # no row and the flush raises StaleDataError.
        await bind_tenant(session, tenant.id)
        if _slug_retried:
            # The savepoint rollback may have expired these rows; re-read
            # them over the identity map so no later attribute access (here
            # or in provision_default_workspace) lazy-loads in async context.
            workspace = (
                await session.execute(
                    select(Workspace)
                    .where(Workspace.id == _workspace_id)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
            user = (
                await session.execute(
                    select(User)
                    .where(User.id == _user_id)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
        workspace.tenant_id = tenant.id
        await session.flush()
        # The default is the FIRST app only: a second app must not steal
        # it. Every app used to mark its own membership default, so after
        # "+ new app" the user held two defaults and default_tenant_for_user
        # (scalar_one_or_none) blew up with MultipleResultsFound — login
        # itself failed. A fresh account has no default yet, so register
        # still lands exactly one.
        has_default = (
            await session.execute(
                sa.text(
                    "SELECT 1 FROM tenant_users WHERE user_id = :uid AND is_default IS TRUE LIMIT 1"
                ),
                {"uid": _user_id},
            )
        ).first() is not None
        is_first_app = not has_default
        session.add(
            TenantUser(
                tenant_id=tenant.id,
                user_id=_user_id,
                role_id=_owner_role_id,
                is_default=is_first_app,
            )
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
            session,
            tenant=tenant,
            user=user,
            owner_role_id=_owner_role_id,
            is_default=is_first_app,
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
            await seed_tenant_defaults(session, tenant.id, plan_code=plan_code, email=_user_email)
        finally:
            reset_current_scope(scope_token)
        ts_now = _now()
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
            await _seed_setting_history(session, tenant.id, "business.sector", _user_id, ts_now)
        if effective_vertical is not None:
            await session.execute(
                sa.text(upsert_setting_sql),
                {
                    "id": uuid.uuid4(),
                    "tenant_id": tenant.id,
                    "key": "business.vertical",
                    "value": json.dumps({"v": effective_vertical}),
                    "now": ts_now,
                },
            )
            await _seed_setting_history(session, tenant.id, "business.vertical", _user_id, ts_now)
            if effective_vertical == "apparel":
                # LOUD on purpose: the starter tree is part of what makes
                # this an apparel app. The old code swallowed ANY exception
                # here, so a shop could land "apparel" with no categories
                # and nobody knew. A failure now fails the whole signup
                # (atomic transaction) instead of landing a broken app.
                from app.core.shop_type import choose_vertical

                await choose_vertical(session, tenant.id, "apparel", user_id=_user_id)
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
        if phone:
            await session.execute(
                sa.text(upsert_setting_sql),
                {
                    "id": uuid.uuid4(),
                    "tenant_id": tenant.id,
                    "key": "business.phone",
                    "value": json.dumps({"v": phone}),
                    "now": ts_now,
                },
            )
        # The "+ new app" screen's remaining shop-data fields (frontend
        # apps.js createApp): the vertical's setup answers, kept as
        # business.* settings on THIS tenant only — the first app never
        # sees them, and a later app starts from its own answers.
        for key, value in (
            ("business.city", city),
            # The canonical address key the receipt/settings read: seeding
            # only business.city left the shop's city off every receipt
            # (UX pass part 2, finding 7).
            ("business.address.city", city),
            ("business.tables", tables),
            ("business.service_model", service_model),
            ("business.licence_number", licence_number),
        ):
            if value:
                await session.execute(
                    sa.text(upsert_setting_sql),
                    {
                        "id": uuid.uuid4(),
                        "tenant_id": tenant.id,
                        "key": key,
                        "value": json.dumps({"v": value}),
                        "now": ts_now,
                    },
                )
                await _seed_setting_history(
                    session, tenant.id, "business.branches", _user_id, ts_now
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
        await _seed_setting_history(session, tenant.id, "business.trade_name", _user_id, _now())
        await session.flush()
        if offer_activity_setup or terms_accepted is True:
            from app.core.tenancy import dispatch_signup_choices_hooks

            await dispatch_signup_choices_hooks(
                session,
                tenant.id,
                _user_id,
                {"offer_activity_setup": offer_activity_setup, "terms_accepted": terms_accepted},
            )
        from app.core.tenancy import dispatch_tenant_created_hooks

        await dispatch_tenant_created_hooks(session, tenant.id)
        return tenant, workspace

    @staticmethod
    async def _assert_app_create_budget(user_id: uuid.UUID) -> None:
        """Per-account daily ceiling on app provisioning (S3-SEC-6).

        Redis counter, fail-open on outage like the other account budgets
        — the strict auth bucket in front of POST /apps is the backstop
        that fails closed. The counter is charged before provisioning so
        a creation that dies halfway still counts against churn.
        """
        from app.modules.identity.services.verification_codes import _get_redis

        redis = _get_redis()
        if redis is None:
            return
        try:
            key = f"app_create:{user_id}"
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 24 * 60 * 60)
        except Exception:  # noqa: BLE001 — a cache outage must not block owners
            logger.warning("auth.app_create_budget_unreachable", exc_info=True)
            return
        if count > APP_CREATE_DAILY_LIMIT:
            raise RateLimitExceededError("too many apps created today — please try again tomorrow")

    @staticmethod
    async def create_app(
        session,
        *,
        user: User,
        shop_name: str,
        vertical: str,
        country_code: str | None = None,
        phone: str | None = None,
        plan_code: str | None = None,
        sector: str | None = None,
        city: str | None = None,
        branches: str | None = None,
        tables: str | None = None,
        service_model: str | None = None,
        licence_number: str | None = None,
    ) -> tuple[Tenant, Workspace, dict]:
        """Create a NEW app for the SAME account ("+ new app").

        Signup steps 2–3 only: the app choice (the card) and the shop data.
        No new person, no new password, no new email verification — the
        account already exists. The new app starts from the clean vertical
        pack: a new workspace + tenant + starter subscription, never a copy
        of the first app's data (no products, no settings carried over;
        import from the other app is an explicit opt-in the UI offers
        separately, never automatic).

        The frontend sends ``vertical`` AND ``sector`` together (``apps.js``
        ``createApp``) plus the vertical's setup answers (``city``,
        ``branches``, ``tables``, ``service_model``, ``licence_number``);
        they land as ``business.*`` settings on the new tenant only.

        Returns ``(tenant, workspace, plan)`` where ``plan`` is the
        plan/price summary the creation screen shows before confirming:
        plan code + name, monthly price after the trial, currency, trial
        length and trial end. A new app is a new subscription (starter
        trial per the existing logic); there is no checkout here — no
        Polar/Stripe checkout exists in the product.
        """
        from app.core.verticals import normalize_vertical

        store_name = " ".join((shop_name or "").split())
        if not store_name:
            raise ValidationError(
                "a store name is required to create an app: the store/brand "
                "name names the tenant and its workspace, and is never derived "
                "from the email address"
            )
        normalized = normalize_vertical(vertical)
        if normalized is None:
            raise ValidationError(f"vertical is not live yet: {vertical}")
        await AuthService._assert_app_create_budget(user.id)
        tenant, workspace = await AuthService._create_tenant_for_user(
            session,
            user=user,
            tenant_name=store_name,
            country_code=country_code,
            phone=phone,
            vertical=normalized,
            sector=sector,
            branches=branches,
            city=city,
            tables=tables,
            service_model=service_model,
            licence_number=licence_number,
            plan_code=plan_code,
            offer_activity_setup=True,
        )
        # The new app starts from the clean vertical pack (design §5): the
        # preset, the seed data and the capability defaults of its vertical.
        # "general" has no pack file — it is the plain shop, and its defaults
        # already landed in _create_tenant_for_user. A pack that cannot be
        # applied fails the creation loudly (the atomic transaction rolls the
        # app back), never a half-built app. Deliberately NO scope rebind
        # here: _create_tenant_for_user already planted the tree through
        # choose_vertical under this request's ambient scope, and
        # _has_categories is workspace-scoped while the category uniqueness
        # guard is tenant-wide — binding the NEW workspace here would make
        # apply_pack miss the tree that was just planted and re-plant it
        # into a ConflictError. The seed's other steps (size sets, colours,
        # charts, products) are tenant-scoped and do not read the scope.
        if normalized != "general":
            from app.core.vertical_packs import apply_pack

            await apply_pack(session, tenant.id, normalized, user_id=user.id)
        plan = await AuthService._plan_summary_for_tenant(session, tenant.id)
        await AuthService._audit(
            session, user.id, "auth.app_created", "tenant", str(tenant.id), tenant_id=tenant.id
        )
        return tenant, workspace, plan

    @staticmethod
    async def _plan_summary_for_tenant(session, tenant_id: uuid.UUID) -> dict:
        """The live subscription's plan/price, as the "+ new app" screen shows it.

        Read with parameter-bound SQL; which subscription states count
        as live is billing's vocabulary, imported lazily from its owner
        (a module-scope import would cycle) and bound as a parameter,
        and the price prefers the country-specific monthly row, falling back
        to the plan's own price. A tenant with no subscription (provision
        never ran) still answers — starter, price zero — because
        registration is deliberately tolerant of a missing plan.
        """
        from app.modules.billing.models import LIVE_SUBSCRIPTION_STATUSES

        sub = (
            await session.execute(
                sa.text(
                    "SELECT s.plan_id, s.current_period_start, s.current_period_end, "
                    "p.code, p.name, p.price, p.currency, t.country_code, t.currency "
                    "FROM subscriptions s "
                    "JOIN plans p ON p.id = s.plan_id "
                    "JOIN tenants t ON t.id = s.tenant_id "
                    "WHERE s.tenant_id = :tid "
                    "AND s.status = ANY(:live_statuses) "
                    "ORDER BY s.created_at DESC LIMIT 1"
                ),
                {"tid": tenant_id, "live_statuses": list(LIVE_SUBSCRIPTION_STATUSES)},
            )
        ).first()
        if sub is None:
            tenant_currency = (
                await session.execute(
                    sa.text("SELECT currency FROM tenants WHERE id = :tid"), {"tid": tenant_id}
                )
            ).scalar_one_or_none() or "EGP"
            return {
                "plan_code": "starter",
                "plan_name": None,
                "price": 0,
                "currency": tenant_currency,
                "trial_days": 14,
                "trial_ends_at": None,
            }
        _plan_id, period_start, period_end, code, name, price, currency, country, _tcurr = sub
        priced = (
            await session.execute(
                sa.text(
                    "SELECT price, currency FROM plan_prices "
                    "WHERE plan_id = :pid AND country_code = :cc "
                    "AND interval = 'month' AND is_active IS TRUE LIMIT 1"
                ),
                {"pid": _plan_id, "cc": country},
            )
        ).first()
        if priced is not None:
            price, currency = priced
        trial_days = 14
        if period_start is not None and period_end is not None:
            trial_days = max(0, (period_end - period_start).days)
        return {
            "plan_code": code,
            "plan_name": name,
            "price": price,
            "currency": currency,
            "trial_days": trial_days,
            "trial_ends_at": period_end,
        }

    @staticmethod
    async def plan_preview(session, *, plan_code: str, country_code: str | None = None) -> dict:
        """What a new app on ``plan_code`` costs — read BEFORE confirming.

        The second-app creation screen shows this price before the owner
        confirms, so billing per app is never a surprise. Only self-serve
        plans can be previewed; anything else falls back to starter.

        The self-serve set is re-stated here as a SQL literal on purpose:
        importing billing's ``SELF_SERVE_PLAN_CODES`` would add a new
        identity → billing import site (the module-boundary rule counts
        function-scope imports too), and the set is the same four codes
        billing's ``resolve_signup_plan`` allows. If billing ever changes
        the set, this literal changes with it — it is the only copy
        outside billing, and the comment here says so.

        An unknown code is refused, not fallen back to starter: the
        preview screen only ever offers real plan cards, so a bad code is
        a client bug. (Signup itself still falls back — see
        ``resolve_signup_plan`` — because a stale ``?plan=`` link must
        never fail a signup.)
        """
        row = (
            await session.execute(
                sa.text(
                    "SELECT p.id, p.code, p.name, p.price, p.currency FROM plans p "
                    "WHERE p.code = :code AND p.is_active IS TRUE "
                    "AND p.code IN ('starter', 'basic', 'pro', 'business') LIMIT 1"
                ),
                {"code": (plan_code or "starter").strip().lower()},
            )
        ).first()
        if row is None:
            raise ValidationError(f"unknown plan: {plan_code}")
        plan_id, code, name, price, currency = row
        if country_code:
            priced = (
                await session.execute(
                    sa.text(
                        "SELECT price, currency FROM plan_prices "
                        "WHERE plan_id = :pid AND country_code = :cc "
                        "AND interval = 'month' AND is_active IS TRUE LIMIT 1"
                    ),
                    {"pid": plan_id, "cc": country_code.upper()},
                )
            ).first()
            if priced is not None:
                price, currency = priced
        return {
            "plan_code": code,
            "plan_name": name,
            "price": price,
            "currency": currency,
            "trial_days": 14,
        }

    @staticmethod
    async def apps_for_user(session, *, user_id: uuid.UUID) -> list[dict]:
        """The person's apps (workspaces), one per workspace that owns a store.

        An app IS a workspace's vertical: the entry carries the workspace id
        (the app id the switcher sends), its born-in store, the vertical that
        store runs, and the caller's role in it. Standalone workspaces with
        no store are not apps — they have no vertical and no store to enter —
        and stay visible only through GET /workspaces.

        Binds ``app.user_id`` first: the membership rows this reads are
        RLS-guarded, and the caller may have the session bound to any
        tenant (creating a second app leaves it bound to the new one) —
        without the user binding the list would silently lose the other
        apps. /auth/me binds it too; the service does not rely on that.

        The per-app rows are read the way /auth/me already reads them:
        one tenant bound at a time. ``tenant_settings`` and ``workspaces``
        are RLS-guarded by ``app.tenant_id``, so a single query across
        all the person's tenants only ever sees the tenant the session
        happens to be bound to — the other apps would silently vanish.

        Flushes first, for the same reason as ``last_used_app_id``: rows
        a sibling call added in this session (a second app's tenant and
        membership) are pending until flushed, and the reads below are
        raw SQL.
        """
        await session.flush()
        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
        )
        from app.modules.identity.services.tenant import TenantService

        tenants = await TenantService.list_for_user(session, user_id)
        if not tenants:
            return []
        # Read while only app.user_id is bound (before any tenant is):
        # the default-app flags and the last-used timestamps are user
        # rows, not tenant rows.
        default_rows = (
            await session.execute(
                sa.text(
                    "SELECT workspace_id FROM workspace_memberships "
                    "WHERE user_id = :uid AND is_default IS TRUE"
                ),
                {"uid": user_id},
            )
        ).all()
        default_wids = {row[0] for row in default_rows}
        last_used_rows = (
            await session.execute(
                sa.text(
                    "SELECT t.workspace_id, MAX(rt.created_at) FROM refresh_tokens rt "
                    "JOIN tenants t ON t.id = rt.tenant_id "
                    "WHERE rt.user_id = :uid AND rt.tenant_id IS NOT NULL "
                    "AND rt.revoked_at IS NULL AND rt.expires_at > now() "
                    "GROUP BY t.workspace_id"
                ),
                {"uid": user_id},
            )
        ).all()
        last_used_by_workspace = {wid: last_used for wid, last_used in last_used_rows}
        apps: list[dict] = []
        by_workspace: dict[uuid.UUID, dict] = {}
        for tenant, role in tenants:
            # One tenant bound at a time — the /auth/me pattern: the
            # vertical and the workspace row are only visible under their
            # own tenant's binding.
            await bind_tenant(session, tenant.id)
            # One vertical source order (core.verticals): workspace /
            # tenant business.vertical, then sector, then the tenant
            # row's application_key. Reading only the tenant setting
            # made legacy apparel tenants (born before the setting,
            # application_key='apparel') resolve to general in the
            # frontend, hiding apparel-only surfaces like Brand
            # Marketing while the backend plan gate said entitled.
            from app.core.verticals import resolve_tenant_vertical

            vertical = await resolve_tenant_vertical(
                session, tenant.id, workspace_id=tenant.workspace_id
            )
            ws_row = (
                await session.execute(
                    sa.text("SELECT id, name, slug, tenant_id FROM workspaces WHERE id = :wid"),
                    {"wid": tenant.workspace_id},
                )
            ).first()
            if ws_row is None:
                continue
            wid, name, slug, born_in_tenant = ws_row
            entry = by_workspace.get(wid)
            if entry is None:
                entry = {
                    "id": wid,
                    # The frontend requires the workspace id under its own
                    # name (``apps.js`` normaliseApp): the app IS the
                    # workspace, so this is always the same value as ``id``.
                    "workspace_id": wid,
                    "name": name,
                    "slug": slug,
                    "vertical": vertical,
                    "tenant_id": tenant.id,
                    "tenant_name": tenant.name,
                    "role_code": role,
                    "is_default": wid in default_wids,
                    # When this app was last entered (the newest live
                    # refresh-token chain for it), so the frontend can
                    # order multi-app choice by recency.
                    "last_used_at": last_used_by_workspace.get(wid),
                }
                by_workspace[wid] = entry
                apps.append(entry)
            elif born_in_tenant == tenant.id:
                # The born-in store names the app; a store that joined
                # the workspace later never does.
                entry["vertical"] = vertical
                entry["tenant_id"] = tenant.id
                entry["tenant_name"] = tenant.name
                entry["role_code"] = role
        apps.sort(key=lambda a: (not a["is_default"], a["name"]))
        return apps

    @staticmethod
    async def last_used_app_id(session, *, user_id: uuid.UUID) -> uuid.UUID | None:
        """The workspace of the user's most recent live refresh-token chain.

        Switching apps rotates the refresh token, so the newest chain is the
        app the person last used. A fresh sign-in (no chains yet) falls back
        to the default app, and an account with no app at all answers None.
        Binds ``app.user_id`` first, like ``apps_for_user``: the refresh
        rows are RLS-guarded and the caller's tenant binding is arbitrary.
        Flushes first: a token issued by a sibling call in this same
        session (login, then switch, then /auth/me) is still pending
        otherwise, and the raw-SQL read below cannot see it — the switch
        would never move the last-used app.
        """
        await session.flush()
        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
        )
        row = (
            await session.execute(
                sa.text(
                    "SELECT t.workspace_id FROM refresh_tokens rt "
                    "JOIN tenants t ON t.id = rt.tenant_id "
                    "WHERE rt.user_id = :uid AND rt.tenant_id IS NOT NULL "
                    "AND rt.revoked_at IS NULL AND rt.expires_at > now() "
                    "ORDER BY rt.created_at DESC LIMIT 1"
                ),
                {"uid": user_id},
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        from app.modules.identity.deps import default_tenant_for_user

        default_tenant = await default_tenant_for_user(session, user_id=user_id)
        if default_tenant is None:
            return None
        workspace_id = (
            await session.execute(
                sa.text("SELECT workspace_id FROM tenants WHERE id = :tid"),
                {"tid": default_tenant},
            )
        ).scalar_one_or_none()
        return workspace_id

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
    async def _assert_2fa_policy(
        session, *, user_id: uuid.UUID, tenant_id: uuid.UUID | None
    ) -> None:
        """team.require_2fa, enforced on EVERY pair-issuing path.

        It used to be checked only on password login to the default
        tenant, so a member of a require-2FA tenant who also belonged to
        a lax one (or used Google) walked in without enrolling — the
        policy was decorative for exactly the multi-app population the
        sign-in layer creates (review team 3, S3-SEC-3). Reads via
        app.core.settings_read to avoid the import cycle.
        """
        if tenant_id is None:
            return
        from app.core.mfa import is_mfa_enabled
        from app.core.settings_read import setting_bool

        if not await setting_bool(session, tenant_id, "team.require_2fa"):
            return
        if await is_mfa_enabled(session, user_id=user_id):
            return
        raise PermissionDeniedError(
            "two-factor authentication is required — please enroll before signing in"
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
        # been given a code to type in. Accounts created while mail delivery was off
        # never received one, and locking them out would punish them for an outage
        # they could not see; the moment a verification mail is delivered, the
        # promise made on the register screen is enforceable.
        if unverified_login_blocked(
            email_verified=bool(user.email_verified),
            code_delivered=await _verification_code_was_delivered(session, user.id),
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
        if not mfa_enabled:
            await AuthService._assert_2fa_policy(session, user_id=user.id, tenant_id=tenant_id)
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
        if tenant_id is not None:
            # audit_logs RLS only accepts a row naming the bound tenant (google path).
            await bind_tenant(session, tenant_id)
            await AuthService._audit(
                session, user.id, "auth.login", "user", str(user.id), tenant_id=tenant_id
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
        # Carried in the signed OAuth state from the signup page, so the app
        # the person chose before the Google round trip still applies after
        # it: the vertical (app card), the plan card, and the country.
        sector: str | None = None,
        vertical: str | None = None,
        plan_code: str | None = None,
        country_code: str | None = None,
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
                sector=sector,
                vertical=vertical,
                plan_code=plan_code,
                country_code=country_code,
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
            await AuthService._assert_2fa_policy(session, user_id=user.id, tenant_id=tenant_id)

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
            # Grace covers EVERY racing tab inside the window, not one
            # redemption: with several tabs open (plus automation) three or
            # more refreshes present the same token, and expiring the row
            # on the first grace made the third "reuse" — revoking every
            # session the user owns (151 production events, 120 in one
            # day). Logout/password-reset still expire their rows, and an
            # expired row stays out of grace via the expires_at check
            # below. Past the window, replay is reuse (RFC 9700 §4.14).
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
        # A policy switched on after sign-in bites at the next refresh;
        # the still-valid access token is the enrollment window.
        await AuthService._assert_2fa_policy(session, user_id=user.id, tenant_id=row.tenant_id)
        if row.revoked_at is None:
            row.revoked_at = _now()  # rotation
        # Grace path: leave revoked_at/expires_at untouched so sibling
        # tabs racing inside the window are tolerated too; the window is
        # measured from the original rotation and cannot slide.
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
            if row.tenant_id is not None:
                await bind_tenant(session, row.tenant_id)
                await AuthService._audit(
                    session,
                    row.user_id,
                    "auth.logout",
                    "user",
                    str(row.user_id),
                    tenant_id=row.tenant_id,
                )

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
            # expires_at too: a merely-revoked row mints inside the 45s
            # reuse grace, so a stolen token could outlive the reset.
            .values(revoked_at=now, expires_at=now)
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
            sa.update(RefreshToken).where(*conditions).values(revoked_at=now, expires_at=now)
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
        """Queue a verification email for `user`; False when deliberately skipped.

        The email carries a 6-digit CODE, not a link (HAMED's order): the
        link flow is gone. The code is single-use, valid 10 minutes, and
        stored only as an HMAC hash — the raw code is never stored, logged
        or written to the row; it lives only in the leased delivery worker's
        envelope while the email is being sent, exactly as the old token
        did. A guess budget of 5 wrong tries per account gates the code
        (see ``verification_codes``): while the account is locked, no new
        code is issued — a 10-minute code issued into a 15-minute lockout
        would expire before the owner could use it. The 60-second resend
        throttle is unchanged.
        """
        if user.email_verified:
            return False
        now = _now()
        from app.modules.identity.services.verification_codes import (
            VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS,
            VERIFICATION_CODE_TTL,
            generate_verification_code,
            hash_verification_code,
            verification_code_status,
        )

        status = await verification_code_status(user.email)
        if status is not None and status.locked:
            return False
        recent = (
            await session.execute(
                select(EmailVerificationToken.id)
                .where(
                    EmailVerificationToken.user_id == user.id,
                    EmailVerificationToken.requested_at
                    > now - timedelta(seconds=VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS),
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

        def _bound(candidate: str) -> str:
            return hash_verification_code(
                candidate, purpose="email_verify", user_id=user.id, email=user.email
            )

        code = generate_verification_code()
        for _attempt in range(5):
            # The hash is bound to this account, so another owner drawing
            # the same six digits no longer collides. token_hash is still
            # unique across ALL rows (consumed ones keep theirs), so this
            # account redrawing a code it was issued before would clash —
            # redraw instead of failing the signup. (The unique constraint
            # stays as the backstop for the residual same-instant race,
            # because recovering from a failed flush would need a rollback,
            # and services never own the transaction.)
            clash = (
                await session.execute(
                    select(EmailVerificationToken.id)
                    .where(EmailVerificationToken.token_hash == _bound(code))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if clash is None:
                break
            code = generate_verification_code()
        else:
            raise ValidationError("could not issue a verification code, try again")
        session.add(
            EmailVerificationToken(
                user_id=user.id,
                token_hash=_bound(code),
                encrypted_token=get_envelope_store().encrypt(code),
                requested_at=now,
                expires_at=now + VERIFICATION_CODE_TTL,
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
    async def verify_email(session, *, email: str, code: str) -> User:
        """Consume one verification CODE and mark the account's email proven.

        The budget belongs to the ACCOUNT, not the code: a resend does not
        reset the 5 wrong tries, and a locked account answers locked before
        any code is even looked at, so an attacker cannot probe codes
        during a lockout. A correct code consumes itself and every sibling
        and clears the budget.
        """
        from app.modules.identity.errors import VerificationCodeInvalidError
        from app.modules.identity.services.verification_codes import (
            hash_verification_code,
            record_verification_failure,
            reset_verification_attempts,
            verification_code_status,
        )

        email = email.strip().lower()
        status = await verification_code_status(email)
        if status is not None and status.locked:
            raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
        now = _now()
        # Resolve the ACCOUNT first and scope the lookup to it: the hash is
        # bound to (purpose, user, email), so a code issued to someone else
        # can never match this account's row, and two accounts holding the
        # same six digits verify independently. The old global lookup also
        # 500'd when two live rows shared a code value.
        # Plain SELECT, no FOR UPDATE: users' UPDATE policy is self/token
        # scoped pre-GUC, so a locking read can silently match nothing
        # (the trap request_password_reset documents). The row lock is
        # taken below, once the code has proven possession.
        user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        row = None
        if user is not None:
            row = (
                await session.execute(
                    select(EmailVerificationToken)
                    .where(
                        EmailVerificationToken.user_id == user.id,
                        EmailVerificationToken.token_hash
                        == hash_verification_code(
                            code, purpose="email_verify", user_id=user.id, email=email
                        ),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
        if row is None:
            # This account has no such code: a wrong guess, charged to this
            # account's budget. The frontend reads this as "wrong — try
            # again", not "expired — ask for a fresh code" (see
            # VerificationCodeInvalidError).
            status = await record_verification_failure(email)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationCodeInvalidError()
        if row.consumed_at is not None or row.expires_at <= now:
            # The code was real but is spent or stale: expired, so the
            # owner asks for a fresh one instead of retyping this one.
            # The failure that spends the budget IS the lockout: the fifth
            # wrong code answers locked (with the countdown), not "wrong
            # code, try again" — the same shape the login lockout answers.
            status = await record_verification_failure(email)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationTokenInvalidError()

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active or user.email != email:
            status = await record_verification_failure(email)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationCodeInvalidError()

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
        await reset_verification_attempts(email)
        await session.flush()
        return user

    @staticmethod
    async def issue_session_after_email_verification(
        session,
        *,
        user: User,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> tuple[TokenPair | None, uuid.UUID | None]:
        """Sign the just-verified person in, or explain why not with None.

        The typed code proved inbox control (single-use, 10 minutes, the
        account's 5-try budget), which is the same proof a magic link
        carries — so a fresh signup goes straight to setup instead of
        re-typing the password it created a minute earlier. A code alone
        is NEVER enough when a stronger factor or policy stands in the
        way: MFA enrolled, a tenant ``team.require_2fa`` policy the
        account has not met, or a workspace lifecycle that refuses
        sign-in all return ``(None, None)`` and the caller answers
        ``sign_in_required`` — verification itself already succeeded and
        is not rolled back. Tenant resolution mirrors password login,
        including the lifecycle fallback to another of the person's apps.
        """
        if not user.is_active:
            return None, None
        await session.execute(
            sa.text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user.id)}
        )
        from app.modules.identity.deps import default_tenant_for_user, tenant_ids_for_user

        tenant_id = await default_tenant_for_user(session, user_id=user.id)
        try:
            if tenant_id is not None:
                try:
                    await AuthService._assert_tenant_allows_login(
                        session, tenant_id, user_id=user.id, ip=ip
                    )
                except PermissionDeniedError:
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
            from app.core.mfa import is_mfa_enabled

            if await is_mfa_enabled(session, user_id=user.id):
                # The code proved the inbox, not the authenticator: the
                # second factor still gets its say at sign-in.
                return None, None
            await AuthService._assert_2fa_policy(session, user_id=user.id, tenant_id=tenant_id)
        except PermissionDeniedError:
            return None, None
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
        return pair, tenant_id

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
        await AuthService._assert_2fa_policy(session, user_id=user.id, tenant_id=tenant_id)
        if not refresh_token:
            raise UnauthenticatedError("no refresh token supplied")
        old_hash = _hash_token(refresh_token)
        now = _now()
        # FOR UPDATE, like refresh: without the lock, a concurrent
        # switch+refresh (or two switches) both read the token as live
        # and both spend it.
        row = (
            await session.execute(
                select(RefreshToken)
                .where(RefreshToken.token_hash == old_hash, RefreshToken.user_id == user.id)
                .with_for_update()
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
        # created_at is set from the wall clock, not left to the column's
        # server_default: Postgres now() is the TRANSACTION start, so every
        # token issued in one transaction shares a created_at and the
        # newest-token order (the last-used app) ties. Issuance order is
        # wall-clock order — a switch issued after a login is strictly
        # newer, even inside one test transaction.
        session.add(
            RefreshToken(
                user_id=user.id,
                token_hash=_hash_token(refresh),
                tenant_id=tenant_id,
                created_at=_now(),
                expires_at=_now() + timedelta(seconds=settings.refresh_token_ttl_seconds),
                user_agent=user_agent,
                ip=ip,
            )
        )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            # The TTL the access token was actually minted with (a
            # per-tenant session timeout may have shortened it), so the
            # client's refresh timing is honest.
            expires_in=access_ttl_seconds or settings.access_token_ttl_seconds,
        )

    @staticmethod
    async def _audit(session, actor_user_id, action, resource_type, resource_id, tenant_id=None):
        await _record_audit(session, tenant_id, actor_user_id, action, resource_type, resource_id)
