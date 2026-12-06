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

import secrets
import uuid
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.core.security import verify_password_async
from app.modules.identity.errors import CurrentPasswordIncorrectError, VerificationTokenInvalidError
from app.modules.identity.models import EmailChangeToken, RefreshToken, User
from app.modules.identity.services._common import _hash_token, _now

CHANGE_TTL = timedelta(hours=24)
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
        """Queue both links. Returns the user and the normalized new address."""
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
        # the real owner clicking an old link.
        await session.execute(
            sa.update(EmailChangeToken)
            .where(EmailChangeToken.user_id == user.id, EmailChangeToken.consumed_at.is_(None))
            .values(consumed_at=now, encrypted_token="", lease_expires_at=None)
        )

        from app.core.secrets import get_envelope_store

        store = get_envelope_store()
        for side in SIDES:
            token = secrets.token_urlsafe(32)
            session.add(
                EmailChangeToken(
                    user_id=user.id,
                    side=side,
                    new_email=target,
                    token_hash=_hash_token(token),
                    encrypted_token=store.encrypt(token),
                    requested_at=now,
                    expires_at=now + CHANGE_TTL,
                    next_attempt_at=now,
                )
            )
        await session.flush()
        return user, target

    @staticmethod
    async def confirm(session, *, token: str) -> str:
        """Confirm one side. Returns 'old', 'new', or 'applied' when the swap ran."""
        now = _now()
        row = (
            await session.execute(
                select(EmailChangeToken)
                .where(EmailChangeToken.token_hash == _hash_token(token))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.consumed_at is not None:
            raise VerificationTokenInvalidError("this confirmation link is invalid or was used")
        if row.expires_at <= now:
            raise VerificationTokenInvalidError("this confirmation link has expired")

        row.consumed_at = now
        row.encrypted_token = ""
        row.lease_expires_at = None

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

        user = (
            await session.execute(select(User).where(User.id == row.user_id).with_for_update())
        ).scalar_one_or_none()
        if user is None:
            raise NotFoundError("account not available")
        user.email = row.new_email
        user.email_verified = True
        user.auth_version = int(user.auth_version or 0) + 1
        await session.execute(
            sa.update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        return "applied"
