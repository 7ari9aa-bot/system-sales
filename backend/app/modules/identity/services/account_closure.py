"""AccountClosureService — the person's own exit from the platform.

Two questions, both answered from rows that already exist:

- Can this person leave? A member can. A SOLE OWNER cannot: the shop would be
  left with nobody able to administer it, so the request is refused and the
  screen names the shop that must be handed over first. The check is the same
  one the API enforces — the service is the only writer, the router only parses.
- What did they ask for? At most one OPEN request exists per person (a partial
  unique index backs that), so the card shows either the pending request or the
  form, never both.

Nothing here deletes anything: ``mode`` records intent (close vs delete) and the
platform decides. That is deliberate — erasing an account that other people's
shops reference is an operation with a handover, not a self-service button.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy import func, select

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.security import verify_password_async
from app.modules.identity.errors import CurrentPasswordIncorrectError
from app.modules.identity.models import (
    AccountClosureRequest,
    RefreshToken,
    Role,
    Tenant,
    TenantUser,
    User,
)
from app.modules.identity.services._common import _now

#: Days between the request and the sweep that executes it. Fourteen days is
#: long enough that a stolen session cannot erase an account before the owner
#: notices, and short enough that the promise stays a promise.
GRACE_DAYS = 14

#: Roles that can administer a shop on their own. A sole holder of any of these
#: blocks closure; the person has to hand the shop over or invite a second one.
_ADMIN_ROLES = ("owner",)


class AccountClosureService:
    @staticmethod
    async def _blockers(session, user_id: uuid.UUID) -> list[dict]:
        """Shops this person administers alone — the reason a closure must wait."""
        memberships = (
            await session.execute(
                select(TenantUser.tenant_id, Tenant.name, Role.code)
                .join(Tenant, Tenant.id == TenantUser.tenant_id)
                .outerjoin(Role, Role.id == TenantUser.role_id)
                .where(
                    TenantUser.user_id == user_id,
                    Tenant.lifecycle_state != "deleted",
                )
                .order_by(Tenant.name.asc())
            )
        ).all()

        admin_tenant_ids = [
            row.tenant_id for row in memberships if (row.code or "") in _ADMIN_ROLES
        ]
        if not admin_tenant_ids:
            return []

        counts = dict(
            (
                await session.execute(
                    select(TenantUser.tenant_id, func.count())
                    .join(Role, Role.id == TenantUser.role_id)
                    .where(
                        TenantUser.tenant_id.in_(admin_tenant_ids),
                        Role.code.in_(_ADMIN_ROLES),
                    )
                    .group_by(TenantUser.tenant_id)
                )
            ).all()
        )

        return [
            {
                "tenant_id": row.tenant_id,
                "tenant_name": row.name,
                "role_code": row.code,
            }
            for row in memberships
            if (row.code or "") in _ADMIN_ROLES and counts.get(row.tenant_id, 0) <= 1
        ]

    @staticmethod
    async def state(session, user_id: uuid.UUID) -> dict:
        """The open (or latest decided) request plus what would block a new one."""
        latest = (
            await session.execute(
                select(AccountClosureRequest)
                .where(AccountClosureRequest.user_id == user_id)
                .order_by(AccountClosureRequest.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        memberships = (
            await session.execute(
                select(func.count())
                .select_from(TenantUser)
                .join(Tenant, Tenant.id == TenantUser.tenant_id)
                .where(
                    TenantUser.user_id == user_id,
                    Tenant.lifecycle_state != "deleted",
                )
            )
        ).scalar_one()
        return {
            "request": latest,
            "blockers": await AccountClosureService._blockers(session, user_id),
            "memberships": int(memberships or 0),
        }

    @staticmethod
    def due_action(request, blockers: list[dict], now) -> str:
        """What the sweep should do with one request, as a word.

        Pure on purpose: the decision is the part worth testing, and it must not
        depend on a database to be read. ``hold`` is not a failure — it means the
        person became a sole owner after asking, and the shop has to be handed
        over before the account can go.
        """
        if request.status != "pending":
            return "skip"
        if blockers:
            return "hold"
        if request.effective_at is not None and request.effective_at > now:
            return "wait"
        return "purge"

    @staticmethod
    async def open(
        session, user_id: uuid.UUID, *, mode: str, reason: str | None, password: str
    ) -> AccountClosureRequest:
        """Record the intent. Refuses a sole owner, a wrong password, a duplicate."""
        user = (
            await session.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("account not available")
        if not await verify_password_async(password, user.password_hash):
            raise CurrentPasswordIncorrectError()
        blockers = await AccountClosureService._blockers(session, user_id)
        if blockers:
            names = "، ".join(blocker["tenant_name"] for blocker in blockers)
            # The shop names travel inside the Arabic sentence because the answer is
            # shown to a shop owner on an Arabic screen; an English sentence here
            # reached the screen raw, the same way the register answer once did.
            raise ValidationError(
                f"لا يمكن إغلاق الحساب قبل نقل ملكية هذه المتاجر أو مشاركتها: {names}"
            )

        existing = (
            await session.execute(
                select(AccountClosureRequest).where(
                    AccountClosureRequest.user_id == user_id,
                    AccountClosureRequest.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("a closure request is already open for this account")

        cleaned_reason = " ".join((reason or "").split()) or None
        request = AccountClosureRequest(
            user_id=user_id,
            mode=mode,
            reason=cleaned_reason,
            status="pending",
            effective_at=_now() + timedelta(days=GRACE_DAYS),
        )
        session.add(request)
        await session.flush()
        return request

    @staticmethod
    async def cancel(session, user_id: uuid.UUID) -> AccountClosureRequest:
        """Withdraw the open request. A decided one is history, not editable."""
        request = (
            await session.execute(
                select(AccountClosureRequest).where(
                    AccountClosureRequest.user_id == user_id,
                    AccountClosureRequest.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if request is None:
            raise NotFoundError("no open closure request")
        request.status = "cancelled"
        request.decided_at = func.now()
        await session.flush()
        return request

    @staticmethod
    def apply_execution(user, request, moment) -> None:
        """The account's new state, applied in memory. The caller commits.

        Split from the sweep so the part that decides what "closed" means can be
        read and tested without a database — it is the part with the consequences:
        the account stops being able to sign in (``is_active`` is what the login
        guard refuses on, and ``auth_version`` invalidates every access token
        already issued), and in ``delete`` mode the fields that identify the
        person are overwritten while the rows the shops reference keep their id.
        """
        user.is_active = False
        user.auth_version = int(user.auth_version or 0) + 1
        if request.mode == "delete":
            user.email = f"deleted-{user.id}@removed.invalid"
            user.full_name = "حساب محذوف"
            user.phone = None
            user.avatar_url = None
            user.email_verified = False
            user.password_hash = secrets.token_urlsafe(48)
        request.status = "completed"
        request.decided_at = moment

    @staticmethod
    async def execute_due(session, *, now=None) -> int:
        """Run every pending request whose grace period has passed.

        Called by the scheduler sweep. Returns how many were executed. A request
        that now has a sole-ownership blocker is held (left pending) rather than
        failed: the person can still hand the shop over and the request runs on a
        later sweep.
        """
        moment = now or _now()
        rows = (
            (
                await session.execute(
                    select(AccountClosureRequest)
                    .where(
                        AccountClosureRequest.status == "pending",
                        sa.or_(
                            AccountClosureRequest.effective_at.is_(None),
                            AccountClosureRequest.effective_at <= moment,
                        ),
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )

        executed = 0
        for request in rows:
            blockers = await AccountClosureService._blockers(session, request.user_id)
            if AccountClosureService.due_action(request, blockers, moment) != "purge":
                continue
            user = (
                await session.execute(
                    select(User).where(User.id == request.user_id).with_for_update()
                )
            ).scalar_one_or_none()
            if user is None:
                request.status = "completed"
                request.decided_at = moment
                continue

            # Sign every device out first: a live refresh token would otherwise
            # mint an access token for an account that is closing.
            await session.execute(
                sa.update(RefreshToken)
                .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=moment, expires_at=moment)
            )
            AccountClosureService.apply_execution(user, request, moment)
            executed += 1

        await session.flush()
        return executed
