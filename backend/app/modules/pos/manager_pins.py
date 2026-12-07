"""Manager PINs: a manager approves one till action without signing in (D15, round 2).

The table (``manager_pins``, migration fe2026102104) existed with no flow:
an action above a cashier's authority — a discount over the ceiling, a void
on another cashier's drawer — could only be done by signing the manager in
on that till. The PIN is the counter-top version: the cashier stays signed
in, the manager types a short secret, and it covers till actions for ten
minutes.

Security shape, following the login lockout (``core.auth_lockout``):
- Only the bcrypt hash is stored (``core.security`` — the same hash the
  passwords use, so the 72-byte bcrypt limit and the cost are the app's
  usual ones). A PIN is 4-8 ASCII digits; the trivial ones (``0000``,
  ``1234``, ``1111``) are refused at set time.
- Failures live in Redis, per (tenant, manager), via the shared lockout
  helper: 5 consecutive bad guesses lock that manager's PIN for 15 minutes,
  doubling per further failure, capped at 24h. A locked PIN answers 429
  with a retry-after, never a hint about which half was wrong.
- A correct PIN mints a grant token: a random 32-byte token in Redis for
  10 minutes, bound to (tenant, manager, cashier). The till sends it as
  ``X-Manager-PIN-Grant``; ``pos.override.resolve_override`` treats it as
  the manager standing at the till. The token is transport, not truth —
  the durable fact is the hash in Postgres — and it expires on its own.
  Redis down fails the PIN path closed (no grant can be minted or read)
  while the ordinary permission path keeps working.
- Eligibility is the permission, not the row: a PIN only works for a user
  who holds ``pos:override`` in this tenant right now (owner/manager
  roles). Removing the permission disables the PIN without touching the
  row; the row is only the secret. The membership read is direct SQL —
  the boundary ratchet forbids importing identity models here (the same
  reason the AI hooks read the dialect with direct SQL).
"""

from __future__ import annotations

import json
import re
import secrets
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import auth_lockout
from app.core.errors import (
    PermissionDeniedError,
    RateLimitExceededError,
    ValidationError,
)
from app.core.security import hash_password_async, verify_password_async
from app.modules.pos.models import ManagerPin
from app.modules.pos.override import OVERRIDE_PERMISSION

#: A PIN is short on purpose (typed at a till), but not trivial: 4-8 digits.
_PIN_RE = re.compile(r"^[0-9]{4,8}$")
#: Grant lifetime: the manager is standing at the till. Ten minutes covers
#: the void or the discount; it does not cover the rest of the shift.
GRANT_TTL_SECONDS = 10 * 60
_GRANT_PREFIX = "manager_pin_grant"


def _lockout_subject(tenant_id: uuid.UUID, manager_user_id: uuid.UUID) -> str:
    """The lockout key subject for one manager's PIN (see auth_lockout: the
    subject is hashed before it becomes a key, so no raw id lands in Redis)."""
    return f"manager-pin:{tenant_id}:{manager_user_id}"


def _clean_pin(raw: object, *, what: str = "PIN") -> str:
    if not isinstance(raw, str) or not _PIN_RE.match(raw):
        raise ValidationError(f"{what} must be 4-8 digits")
    if len(set(raw)) == 1:
        raise ValidationError(f"{what} must not repeat one digit")
    ascending = "0123456789"
    descending = "9876543210"
    if raw in ascending or raw in descending:
        raise ValidationError(f"{what} must not be a simple sequence")
    return raw


class ManagerPinService:
    """Set, change, delete and verify a manager's till PIN."""

    @staticmethod
    async def has_pin(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        row = (
            await session.execute(
                select(ManagerPin.id).where(
                    ManagerPin.tenant_id == tenant_id, ManagerPin.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        return row is not None

    @staticmethod
    async def set_pin(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        pin: str,
        current_pin: str | None = None,
    ) -> ManagerPin:
        """Set (or rotate) the caller's own PIN. Rotating needs the current
        one — a manager who forgot it asks the owner to delete the row, not
        to guess at it."""
        clean = _clean_pin(pin)
        row = (
            await session.execute(
                select(ManagerPin).where(
                    ManagerPin.tenant_id == tenant_id, ManagerPin.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            if current_pin is None:
                raise ValidationError("the current PIN is required to change it")
            if not await verify_password_async(current_pin, row.pin_hash):
                raise PermissionDeniedError("the current PIN does not match")
            row.pin_hash = await hash_password_async(clean)
            row.set_at = func.now()
            await session.flush()
            return row
        row = ManagerPin(
            tenant_id=tenant_id,
            user_id=user_id,
            pin_hash=await hash_password_async(clean),
        )
        session.add(row)
        await session.flush()
        return row

    @staticmethod
    async def delete_pin(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        current_pin: str,
    ) -> None:
        """Remove the caller's own PIN. The current PIN is required: deleting
        is how a manager who forgot their PIN gets a fresh start, and the
        till must not let a cashier clear the manager's PIN for them."""
        row = (
            await session.execute(
                select(ManagerPin).where(
                    ManagerPin.tenant_id == tenant_id, ManagerPin.user_id == user_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return
        if not await verify_password_async(_clean_pin(current_pin), row.pin_hash):
            raise PermissionDeniedError("the current PIN does not match")
        await session.execute(
            delete(ManagerPin).where(
                ManagerPin.tenant_id == tenant_id, ManagerPin.user_id == user_id
            )
        )
        await session.flush()

    @staticmethod
    async def managers_with_pin_rights(session: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
        """The managers the till may ask for a PIN from: members of this
        tenant whose role carries ``pos:override`` right now, with their
        display name. Whether they HAVE a PIN is not listed — the prompt
        must not tell a cashier whose PIN is unset. Direct SQL, not an
        identity import: the boundary ratchet forbids importing identity
        models here (the same reason the AI hooks read the dialect with
        direct SQL)."""
        from sqlalchemy import text

        rows = (
            await session.execute(
                text(
                    "SELECT DISTINCT u.id, u.full_name FROM users u "
                    "JOIN workspace_memberships wm ON wm.user_id = u.id "
                    "JOIN role_permissions rp ON rp.role_id = wm.role_id "
                    "JOIN permissions p ON p.id = rp.permission_id "
                    "AND p.code = :code "
                    "WHERE wm.tenant_id = :tenant_id "
                    "UNION "
                    "SELECT DISTINCT u.id, u.full_name FROM users u "
                    "JOIN tenant_users tu ON tu.user_id = u.id "
                    "JOIN role_permissions rp ON rp.role_id = tu.role_id "
                    "JOIN permissions p ON p.id = rp.permission_id "
                    "AND p.code = :code "
                    "WHERE tu.tenant_id = :tenant_id "
                    "ORDER BY full_name ASC"
                ),
                {"tenant_id": str(tenant_id), "code": OVERRIDE_PERMISSION},
            )
        ).all()
        return [{"user_id": str(user_id), "name": name} for user_id, name in rows]

    @staticmethod
    async def verify_pin(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        manager_user_id: uuid.UUID,
        cashier_user_id: uuid.UUID,
        pin: str,
        redis_client,
    ) -> str:
        """Check a manager's PIN and mint a 10-minute grant token for this
        cashier. Wrong PINs count against the manager's lockout budget; a
        locked PIN answers 429. A manager without the override permission,
        or without a PIN at all, is refused the same way as a wrong PIN —
        the till must not learn which half failed."""
        clean = _clean_pin(pin)
        subject = _lockout_subject(tenant_id, manager_user_id)
        if redis_client is None:
            # No Redis, no grant can be minted or locked out: fail closed.
            raise PermissionDeniedError("manager PINs are unavailable right now")
        status = await auth_lockout.check(redis_client, ip="", email=subject)
        if status.locked:
            raise RateLimitExceededError(
                "too many wrong PINs — try again later",
                retry_after_seconds=status.retry_after_seconds,
            )
        row = (
            await session.execute(
                select(ManagerPin).where(
                    ManagerPin.tenant_id == tenant_id,
                    ManagerPin.user_id == manager_user_id,
                )
            )
        ).scalar_one_or_none()
        eligible = await _holds_override(session, tenant_id, manager_user_id)
        ok = bool(row is not None and eligible and await verify_password_async(clean, row.pin_hash))
        if not ok:
            failed = await auth_lockout.record_failure(redis_client, ip="", email=subject)
            if failed.locked:
                raise RateLimitExceededError(
                    "too many wrong PINs — try again later",
                    retry_after_seconds=failed.retry_after_seconds,
                )
            raise PermissionDeniedError("the manager PIN does not match")
        await auth_lockout.reset(redis_client, ip="", email=subject)
        token = secrets.token_urlsafe(32)
        payload = json.dumps(
            {
                "tenant_id": str(tenant_id),
                "manager_user_id": str(manager_user_id),
                "cashier_user_id": str(cashier_user_id),
            }
        )
        await redis_client.set(f"{_GRANT_PREFIX}:{token}", payload, ex=GRANT_TTL_SECONDS)
        return token

    @staticmethod
    async def revoke_grant(redis_client, token: str) -> None:
        if redis_client is None:
            return
        await redis_client.delete(f"{_GRANT_PREFIX}:{token}")

    @staticmethod
    async def read_grant(
        redis_client, token: str, *, tenant_id: uuid.UUID, cashier_user_id: uuid.UUID
    ) -> dict | None:
        """The grant a token names, or None when it is missing, expired, or
        bound to another tenant or cashier. A grant never crosses tenants:
        the till that minted it is the only till it works on."""
        if redis_client is None or not token:
            return None
        raw = await redis_client.get(f"{_GRANT_PREFIX}:{token}")
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return None
        if payload.get("tenant_id") != str(tenant_id) or payload.get("cashier_user_id") != str(
            cashier_user_id
        ):
            return None
        return payload


async def _holds_override(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Does this user hold ``pos:override`` in this tenant, right now? Read
    from the workspace grant (the membership source of truth), with the
    legacy ``tenant_users`` mirror as a fallback for grants the backfill
    could not see — the same two sources ``build_tenant_context`` reads."""
    from sqlalchemy import text

    row = (
        await session.execute(
            text(
                "SELECT 1 FROM workspace_memberships wm "
                "JOIN role_permissions rp ON rp.role_id = wm.role_id "
                "JOIN permissions p ON p.id = rp.permission_id AND p.code = :code "
                "WHERE wm.tenant_id = :tenant_id AND wm.user_id = :user_id "
                "UNION ALL "
                "SELECT 1 FROM tenant_users tu "
                "JOIN role_permissions rp ON rp.role_id = tu.role_id "
                "JOIN permissions p ON p.id = rp.permission_id AND p.code = :code "
                "WHERE tu.tenant_id = :tenant_id AND tu.user_id = :user_id "
                "LIMIT 1"
            ),
            {"tenant_id": str(tenant_id), "user_id": str(user_id), "code": OVERRIDE_PERMISSION},
        )
    ).first()
    return row is not None
