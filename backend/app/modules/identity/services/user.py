"""UserService — profile, activation, token decoding.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import re
import uuid

import sqlalchemy as sa
from sqlalchemy import select

from app.core.errors import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import decode_token
from app.modules.identity.models import (
    Permission,
    Role,
    Tenant,
    TenantUser,
    User,
    role_permissions,
)
from app.modules.identity.services.settings import timezone_refusal

#: The closed sets the preferences screen offers. They are duplicated in the
#: migration's CHECK constraints on purpose: the database refuses a value that a
#: future code path forgot to validate, and this module refuses it with a message
#: a person can read instead of a 500 from the constraint.
LOCALES = ("ar", "en")
THEMES = ("system", "light", "dark")
DATE_FORMATS = ("dmy", "mdy", "ymd")
#: Where "/" may land. A stored route is a redirect target, so the API whitelists
#: it: an arbitrary path here would be a redirect primitive with a database row.
DEFAULT_PAGES = ("/dashboard", "/inbox", "/cashier", "/customers", "/settings")


class UserService:
    @staticmethod
    async def get(session, user_id: uuid.UUID) -> User:
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            raise NotFoundError("user not found")
        return user

    @staticmethod
    async def names(session, user_ids) -> dict[uuid.UUID, str | None]:
        """full_name per user id, in ONE query. A removed user is simply absent."""
        ids = set(user_ids)
        if not ids:
            return {}
        rows = await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        return {row.id: row.full_name for row in rows}

    @staticmethod
    async def members_with_permission(
        session, tenant_id: uuid.UUID, permission_code: str
    ) -> list[dict]:
        """Active members of this tenant whose role grants ``permission_code``.

        The read model other modules ask instead of reaching into identity's
        tables (the inbox assignee roster is the first caller). Membership
        and the effective role mirror ``deps._membership_row`` exactly: a
        grant on the store's workspace wins — even a grant with no role,
        which is a member with no permissions — and the legacy
        ``tenant_users`` row is only the fallback for grants the backfill
        could not see. A deactivated account is never listed: it cannot
        sign in, so work handed to it would sit unseen.

        Each row is ``{id, name, role_code}``. ``name`` is the display name,
        or the part of the address before the @ when no name is on file —
        the address itself never leaves identity. ``role_code`` is for the
        caller's own server-side gates (channel access treats owner/manager
        as all-access); it is not part of any wire shape.

        Colleagues' grants are read through
        ``public._workspace_grants_for_tenant`` (fe2026121801), not the
        table: under RLS a grant row is visible to a colleague only when
        it carries this tenant_id, so a tenant-less grant — or one stamped
        with a sister store of the same workspace — was invisible here
        while ``deps`` resolved that same member from it through the
        self-access branch. The eligible member vanished from the roster,
        or the divergent legacy mirror answered in the grant's place. The
        function is the narrow trusted path: it re-checks that the bound
        tenant is this tenant and that the bound caller's own effective
        role holds ``permission_code``, and returns only ``(user_id,
        role_id)`` for grants on this store's owning workspace.
        """
        workspace_role = sa.orm.aliased(Role)
        legacy_role = sa.orm.aliased(Role)
        grant = sa.func.public._workspace_grants_for_tenant(
            tenant_id, permission_code
        ).table_valued("user_id", "role_id", name="workspace_grant")
        effective_role_id = sa.case(
            (grant.c.user_id.is_not(None), grant.c.role_id),
            else_=TenantUser.role_id,
        )
        effective_role_code = sa.case(
            (grant.c.user_id.is_not(None), workspace_role.code),
            else_=legacy_role.code,
        )
        # A member is whoever holds a workspace grant on this store's
        # workspace OR a legacy tenant row — the same union
        # ``tenant_ids_for_user`` walks from the other direction.
        member_ids = sa.union(
            select(grant.c.user_id),
            select(TenantUser.user_id).where(TenantUser.tenant_id == tenant_id),
        ).subquery()
        permitted_roles = (
            select(role_permissions.c.role_id)
            .join(Permission, Permission.id == role_permissions.c.permission_id)
            .where(Permission.code == permission_code)
        )
        rows = (
            await session.execute(
                select(
                    User.id,
                    User.email,
                    User.full_name,
                    effective_role_code.label("role_code"),
                )
                .select_from(member_ids)
                .join(User, User.id == member_ids.c.user_id)
                .join(Tenant, Tenant.id == tenant_id)
                .outerjoin(grant, grant.c.user_id == User.id)
                .outerjoin(
                    TenantUser,
                    sa.and_(
                        TenantUser.tenant_id == Tenant.id,
                        TenantUser.user_id == User.id,
                    ),
                )
                .outerjoin(workspace_role, workspace_role.id == grant.c.role_id)
                .outerjoin(legacy_role, legacy_role.id == TenantUser.role_id)
                .where(
                    User.is_active.is_(True),
                    effective_role_id.in_(permitted_roles),
                )
                .order_by(User.full_name.asc(), User.email.asc())
            )
        ).all()
        return [
            {
                "id": row.id,
                "name": (row.full_name or "").strip() or row.email.split("@")[0],
                "role_code": row.role_code,
            }
            for row in rows
        ]

    @staticmethod
    async def update_profile(
        session,
        user_id: uuid.UUID,
        *,
        full_name: str | None = None,
        phone: str | None = None,
        job_title: str | None = None,
    ) -> User:
        """Rewrite the account's own display name, phone and job title.

        The name is shown to colleagues, on the POS receipt header and beside
        every audit row this person writes, so the stored value is the cleaned
        one: surrounding and repeated whitespace collapses to single spaces and
        a name that is only whitespace is refused (400) rather than saved as an
        invisible identity. ``None`` means "leave it alone", which is what keeps
        this usable as a partial update.

        The phone and the job title are optional facts, so an EMPTY string is a
        real instruction: it clears the field. A non-empty phone is reduced to
        the digits and one leading ``+`` (people write "+20 100 123 4567"), and
        a value that is not a phone number after that is refused instead of
        stored as decoration.
        """
        user = await UserService.get(session, user_id)
        changed = False
        if full_name is not None:
            cleaned = " ".join(full_name.split())
            if not cleaned:
                raise ValidationError("a profile name cannot be empty")
            if cleaned != user.full_name:
                user.full_name = cleaned
                changed = True
        if phone is not None:
            cleaned_phone = UserService._clean_phone(phone)
            if cleaned_phone != user.phone:
                user.phone = cleaned_phone
                changed = True
        if job_title is not None:
            cleaned_title = " ".join(job_title.split()) or None
            if cleaned_title != user.job_title:
                user.job_title = cleaned_title
                changed = True
        if changed:
            await session.flush()
        return user

    @staticmethod
    async def update_preferences(
        session,
        user_id: uuid.UUID,
        *,
        locale: str | None = None,
        theme: str | None = None,
        timezone: str | None = None,
        date_format: str | None = None,
        default_page: str | None = None,
    ) -> User:
        """Rewrite the caller's own presentation preferences.

        Same contract as ``update_profile``: ``None`` means "leave it alone", so the
        screen can save one control at a time, and an EMPTY string is a real
        instruction — it clears the field back to the default. Every value is
        checked against the set the screen offers, and the timezone is resolved with
        ``zoneinfo`` rather than merely shape-checked: a stored zone that Python
        cannot resolve would silently bucket a Cairo account in UTC.
        """
        user = await UserService.get(session, user_id)
        changed = False

        def _one_of(value: str, allowed: tuple[str, ...], label: str) -> str | None:
            cleaned = (value or "").strip().lower()
            if not cleaned:
                return None
            if cleaned not in allowed:
                raise ValidationError(f"'{cleaned}' is not a valid {label}")
            return cleaned

        if locale is not None:
            cleaned = _one_of(locale, LOCALES, "language")
            if cleaned != user.locale:
                user.locale = cleaned
                changed = True
        if theme is not None:
            cleaned = _one_of(theme, THEMES, "appearance")
            if cleaned != user.theme:
                user.theme = cleaned
                changed = True
        if date_format is not None:
            cleaned = _one_of(date_format, DATE_FORMATS, "date format")
            if cleaned != user.date_format:
                user.date_format = cleaned
                changed = True
        if timezone is not None:
            raw = (timezone or "").strip()
            if not raw:
                cleaned_tz = None
            else:
                refusal = timezone_refusal(raw)
                if refusal is not None:
                    raise ValidationError(refusal)
                cleaned_tz = raw
            if cleaned_tz != user.timezone:
                user.timezone = cleaned_tz
                changed = True
        if default_page is not None:
            raw = (default_page or "").strip()
            if not raw:
                cleaned_page = None
            elif raw not in DEFAULT_PAGES:
                raise ValidationError(f"'{raw}' is not a page this account may land on")
            else:
                cleaned_page = raw
            if cleaned_page != user.default_page:
                user.default_page = cleaned_page
                changed = True

        if changed:
            await session.flush()
        return user

    #: Digits with an optional leading "+", the only shape a stored phone takes.
    _PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")

    @staticmethod
    def _clean_phone(value: str) -> str | None:
        """Reduce a typed phone number to its digits, or clear it.

        Anything that still is not a phone after stripping the punctuation
        people type (spaces, dashes, brackets) is refused: a stored value that
        cannot be dialled is worse than an empty field.
        """
        raw = (value or "").strip()
        if not raw:
            return None
        stripped = re.sub(r"[^0-9+]", "", raw)
        if stripped.startswith("+"):
            stripped = "+" + stripped[1:].replace("+", "")
        else:
            stripped = stripped.replace("+", "")
        if not UserService._PHONE_RE.match(stripped):
            raise ValidationError("a phone number must be 7 to 15 digits")
        return stripped

    @staticmethod
    async def set_avatar_url(session, user_id: uuid.UUID, value: str | None) -> User:
        """Point the account at its picture, or clear it. No commit here."""
        user = await UserService.get(session, user_id)
        user.avatar_url = value
        await session.flush()
        return user

    @staticmethod
    async def clear_avatar_url(session, user_id: uuid.UUID) -> User:
        return await UserService.set_avatar_url(session, user_id, None)

    @staticmethod
    async def set_active(session, user_id: uuid.UUID, *, is_active: bool) -> User:
        user = await UserService.get(session, user_id)
        user.is_active = is_active
        return user

    @staticmethod
    async def decode_access(token: str) -> dict:
        """Decode + sanity-check an access token (type claim)."""
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise PermissionDeniedError("wrong token type")
        return payload
