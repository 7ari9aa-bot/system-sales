"""Changing the address an account signs in with.

Two inboxes prove one move: the OLD address confirms the account is leaving it,
the NEW address confirms it is the owner. Only when both are confirmed does the
swap run, and it runs once — the swap also moves ``auth_version`` and revokes
every refresh chain, so every other signed-in device is signed out by the change
itself. That is deliberate: the reason to change an address is usually that the
old one is no longer safe, and a session opened with the old identity should not
survive it.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.security import verify_password_async
from app.modules.identity.errors import (
    CurrentPasswordIncorrectError,
    VerificationCodeLockedError,
    VerificationTokenInvalidError,
)
from app.modules.identity.models import EmailChangeToken, RefreshToken, User
from app.modules.identity.services._common import _now

# The change-email codes share the signup code's policy (6 digits, 10
# minutes, 5 wrong tries per inbox) — one policy for every code the
# product sends, so the owner learns one shape and the lockout behaves
# the same everywhere.
CHANGE_TTL = timedelta(minutes=10)
SIDES = ("old", "new")


class EmailChangeService:
    @staticmethod
    async def request(
        session,
        *,
        user_id: uuid.UUID,
        current_password: str,
        new_email: str,
    ) -> tuple[User, str]:
        """Queue both codes. Returns the user and the normalized new address."""
        now = _now()
        user = (
            await session.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            raise NotFoundError("account not available")
        if not await verify_password_async(current_password, user.password_hash):
            raise CurrentPasswordIncorrectError()
        target = new_email.strip().lower()
        if not target or "@" not in target:
            raise ValidationError("a valid email address is required")
        if target == user.email.strip().lower():
            raise ValidationError("the new address is the same as the current one")
        taken = (
            await session.execute(select(User.id).where(User.email == target).limit(1))
        ).scalar_one_or_none()
        if taken is not None:
            raise ConflictError("that email address is already in use")

        # One live request per account: a second request replaces the first, so
        # an attacker who triggered a change cannot have it confirmed later by
        # the real owner entering an old code.
        await session.execute(
            sa.update(EmailChangeToken)
            .where(EmailChangeToken.user_id == user.id, EmailChangeToken.consumed_at.is_(None))
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )

        from app.core.secrets import get_envelope_store
        from app.modules.identity.services.verification_codes import (
            hash_verification_code,
        )

        store = get_envelope_store()
        for side in SIDES:
            inbox = user.email if side == "old" else target
            code = await EmailChangeService._draw_code(
                session, user_id=user.id, email=inbox, side=side
            )
            session.add(
                EmailChangeToken(
                    user_id=user.id,
                    side=side,
                    new_email=target,
                    token_hash=hash_verification_code(
                        code,
                        purpose="email_change",
                        user_id=user.id,
                        email=inbox,
                        side=side,
                    ),
                    encrypted_token=store.encrypt(code),
                    requested_at=now,
                    expires_at=now + CHANGE_TTL,
                    next_attempt_at=now,
                )
            )
        await session.flush()
        return user, target

    @staticmethod
    async def resend(session, *, user_id: uuid.UUID, email: str) -> bool:
        """Re-issue fresh codes for the user's pending address change.

        Frontend ``emailVerification.js`` ``resendEmailChangeCode``: the
        owner is on the change-confirm screen and the code never arrived
        (or expired). ``email`` is the pending NEW address the code goes
        to. Both sides are re-issued together — the two codes are one
        request batch, so a fresh code for the new inbox must not leave a
        stale code on the old one — with the same 60-second cooldown as
        the signup resend. Neutral by design: no pending change, an
        address that is not part of the pending change, or a cooldown in
        force all answer False, and the route still returns 202.
        """
        from app.modules.identity.services.verification_codes import (
            VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS,
            hash_verification_code,
        )

        now = _now()
        target = email.strip().lower()
        user = (
            await session.execute(select(User).where(User.id == user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None or not user.is_active:
            return False
        pending = (
            (
                await session.execute(
                    select(EmailChangeToken)
                    .where(
                        EmailChangeToken.user_id == user.id,
                        EmailChangeToken.consumed_at.is_(None),
                        EmailChangeToken.expires_at > now,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if not pending:
            return False
        new_email = pending[0].new_email
        if target not in (new_email, user.email.strip().lower()):
            return False
        if any(
            row.requested_at > now - timedelta(seconds=VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS)
            for row in pending
        ):
            return False
        # Retire the batch, then issue a fresh one with the same target.
        await session.execute(
            sa.update(EmailChangeToken)
            .where(EmailChangeToken.user_id == user.id, EmailChangeToken.consumed_at.is_(None))
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )
        from app.core.secrets import get_envelope_store

        store = get_envelope_store()
        for side in SIDES:
            inbox = user.email if side == "old" else new_email
            code = await EmailChangeService._draw_code(
                session, user_id=user.id, email=inbox, side=side
            )
            session.add(
                EmailChangeToken(
                    user_id=user.id,
                    side=side,
                    new_email=new_email,
                    token_hash=hash_verification_code(
                        code,
                        purpose="email_change",
                        user_id=user.id,
                        email=inbox,
                        side=side,
                    ),
                    encrypted_token=store.encrypt(code),
                    requested_at=now,
                    expires_at=now + CHANGE_TTL,
                    next_attempt_at=now,
                )
            )
        await session.flush()
        return True

    @staticmethod
    async def _draw_code(session, *, user_id, email: str, side: str) -> str:
        """A fresh code whose bound hash is unused.

        token_hash is unique across all rows (consumed ones keep theirs);
        the bound hash already separates accounts and sides, so the only
        clash left is this account redrawing a code it held before.
        """
        from app.modules.identity.services.verification_codes import (
            generate_verification_code,
            hash_verification_code,
        )

        for _attempt in range(5):
            code = generate_verification_code()
            clash = (
                await session.execute(
                    select(EmailChangeToken.id)
                    .where(
                        EmailChangeToken.token_hash
                        == hash_verification_code(
                            code,
                            purpose="email_change",
                            user_id=user_id,
                            email=email,
                            side=side,
                        )
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if clash is None:
                return code
        raise ValidationError("could not issue a confirmation code, try again")

    @staticmethod
    async def confirm(session, *, code: str, email: str | None = None) -> str:
        """Confirm one side. Returns 'old', 'new', or 'applied' when the swap ran.

        ``email`` — the inbox the code arrived in — is REQUIRED. It used to
        be optional, and a code-only confirm was checked against every live
        email-change code in the system while charging no account's guess
        budget: a guessing oracle whose hit rate scaled with the number of
        changes in flight (review team 3, S3-SEC-1). Naming the inbox
        scopes the lookup to that inbox's rows, the bound hash scopes it
        to the account and side, and every wrong guess is charged to that
        inbox's budget (5 tries, like the signup code).
        """
        import hmac as _hmac

        from app.modules.identity.errors import VerificationCodeInvalidError
        from app.modules.identity.services.verification_codes import (
            hash_verification_code,
            record_verification_failure,
            reset_verification_attempts,
            verification_code_status,
        )

        now = _now()
        inbox = email.strip().lower() if email else None
        if not inbox:
            raise ValidationError("the email address the code was sent to is required")
        # A locked inbox answers locked before any code is even looked at,
        # so it cannot be probed during a lockout.
        status = await verification_code_status(inbox)
        if status is not None and status.locked:
            raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)

        async def _fail(error):
            status = await record_verification_failure(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise error

        # Candidate rows for THIS inbox only: the old side of the account
        # currently at this address, or the new side of a change moving to
        # it. The bound hash then picks the exact account+side row; a code
        # issued to anyone else cannot match.
        candidates = (
            (
                await session.execute(
                    select(EmailChangeToken)
                    .join(User, User.id == EmailChangeToken.user_id)
                    .where(
                        sa.or_(
                            sa.and_(
                                EmailChangeToken.side == "old",
                                sa.func.lower(User.email) == inbox,
                            ),
                            sa.and_(
                                EmailChangeToken.side == "new",
                                EmailChangeToken.new_email == inbox,
                            ),
                        )
                    )
                    .order_by(EmailChangeToken.requested_at.desc())
                    .limit(20)
                    .with_for_update(of=EmailChangeToken)
                )
            )
            .scalars()
            .all()
        )
        row = None
        for candidate in candidates:
            expected = hash_verification_code(
                code,
                purpose="email_change",
                user_id=candidate.user_id,
                email=inbox,
                side=candidate.side,
            )
            if _hmac.compare_digest(expected, candidate.token_hash):
                row = candidate
                break
        if row is None:
            await _fail(VerificationCodeInvalidError("this confirmation code is incorrect"))
        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("account not available")
        if row.consumed_at is not None:
            await _fail(
                VerificationTokenInvalidError("this confirmation code is invalid or was used")
            )
        if row.expires_at <= now:
            await _fail(VerificationTokenInvalidError("this confirmation code has expired"))

        row.consumed_at = now
        row.encrypted_token = ""
        row.lease_expires_at = None
        await reset_verification_attempts(inbox)

        siblings = (
            (
                await session.execute(
                    select(EmailChangeToken)
                    .where(
                        EmailChangeToken.user_id == row.user_id,
                        EmailChangeToken.new_email == row.new_email,
                        EmailChangeToken.requested_at == row.requested_at,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if any(s.side != row.side and s.consumed_at is None for s in siblings):
            return row.side

        user.email = row.new_email
        user.email_verified = True
        user.auth_version = int(user.auth_version or 0) + 1
        await session.execute(
            sa.update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        return "applied"
