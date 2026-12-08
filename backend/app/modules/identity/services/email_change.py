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


async def _fresh_code_pair(session) -> tuple[str, str]:
    """Two codes whose hashes clash with no existing row and not each other.

    token_hash is unique across every change ever issued; a 6-digit draw
    collides by birthday long before a million users, and the loser used
    to get a 500 (or a code that confirmed someone else's side). Redraw
    like queue_email_verification does.
    """
    from app.modules.identity.services.verification_codes import (
        generate_verification_code,
        hash_verification_code,
    )

    codes: list[str] = []
    for _ in SIDES:
        for _attempt in range(10):
            code = generate_verification_code()
            if code in codes:
                continue
            clash = (
                await session.execute(
                    select(EmailChangeToken.id)
                    .where(EmailChangeToken.token_hash == hash_verification_code(code))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if clash is None:
                codes.append(code)
                break
        else:
            raise ValidationError("could not issue a confirmation code, try again")
    return codes[0], codes[1]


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
        from app.modules.identity.services.verification_codes import hash_verification_code

        store = get_envelope_store()
        pair = await _fresh_code_pair(session)
        for side, code in zip(SIDES, pair, strict=True):
            session.add(
                EmailChangeToken(
                    user_id=user.id,
                    side=side,
                    new_email=target,
                    token_hash=hash_verification_code(code),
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
        pair = await _fresh_code_pair(session)
        for side, code in zip(SIDES, pair, strict=True):
            session.add(
                EmailChangeToken(
                    user_id=user.id,
                    side=side,
                    new_email=new_email,
                    token_hash=hash_verification_code(code),
                    encrypted_token=store.encrypt(code),
                    requested_at=now,
                    expires_at=now + CHANGE_TTL,
                    next_attempt_at=now,
                )
            )
        await session.flush()
        return True

    @staticmethod
    async def confirm(
        session, *, code: str, email: str | None = None, ip: str | None = None
    ) -> str:
        """Confirm one side. Returns 'old', 'new', or 'applied' when the swap ran.

        ``email`` is the inbox the code arrived in: the old side's code goes
        to the current address, the new side's to the target, so the inbox
        disambiguates which side this code confirms. It is OPTIONAL
        (frontend ``emailVerification.js``): the code alone suffices,
        because each side's code is its own row and the side — and the
        inbox it went to — is read off the matching row. The guess budget
        is per inbox (5 wrong tries), like the signup code.
        """
        from app.modules.identity.errors import VerificationCodeInvalidError
        from app.modules.identity.services.verification_codes import (
            hash_verification_code,
            record_verification_failure,
            reset_verification_attempts,
            verification_code_status,
        )

        now = _now()
        inbox = email.strip().lower() if email else None
        # Code-only confirms name no inbox, so a wrong guess used to record
        # NO failure — the per-account 5-try budget was bypassed by simply
        # omitting the email. Unattributed guesses are budgeted per client
        # IP instead (the route always passes it), same limits.
        ip_key = f"ip:{ip}" if ip else None
        if inbox is None and ip_key is not None:
            status = await verification_code_status(ip_key)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
        if inbox is not None:
            # The strict path: a locked inbox answers locked before any
            # code is even looked at, so it cannot be probed during a
            # lockout.
            status = await verification_code_status(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
        row = (
            await session.execute(
                select(EmailChangeToken)
                .where(EmailChangeToken.token_hash == hash_verification_code(code))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            # No live row carries this code: a wrong guess.
            budget_key = inbox or ip_key
            if budget_key is not None:
                status = await record_verification_failure(budget_key)
                if status is not None and status.locked:
                    raise VerificationCodeLockedError(
                        retry_after_seconds=status.retry_after_seconds
                    )
            raise VerificationCodeInvalidError("this confirmation code is incorrect")
        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("account not available")
        # The inbox this code went to: the current address for the old
        # side, the target for the new one. Sent explicitly it must match;
        # omitted it is read off the row.
        expected_inbox = user.email.strip().lower() if row.side == "old" else row.new_email
        if inbox is None:
            inbox = expected_inbox
            status = await verification_code_status(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
        if inbox != expected_inbox:
            status = await record_verification_failure(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationCodeInvalidError("this confirmation code is incorrect")
        if row.consumed_at is not None:
            status = await record_verification_failure(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationTokenInvalidError("this confirmation code is invalid or was used")
        if row.expires_at <= now:
            status = await record_verification_failure(inbox)
            if status is not None and status.locked:
                raise VerificationCodeLockedError(retry_after_seconds=status.retry_after_seconds)
            raise VerificationTokenInvalidError("this confirmation code has expired")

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
            .values(revoked_at=now, expires_at=now)
        )
        return "applied"
