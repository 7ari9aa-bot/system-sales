"""Email verification is a CODE, not a link (HAMED's order, 2026-12-07).

The magic-link system is cancelled: signup (and change-email) verification
sends a short numeric code the person types in. The numbers follow the
established pattern (NIST SP 800-63B-4 §3.1.3.2 + the big-platform guides):
6 digits, 10-minute expiry, 60-second resend cooldown, 5 wrong attempts per
account, then a 15-minute lockout. The code is single-use, stored only as a
keyed hash (never plaintext, never logged), and the old link flow is gone —
no token is accepted anywhere, and no verification email contains a link.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.modules.identity.errors import (
    VerificationCodeInvalidError,
    VerificationCodeLockedError,
    VerificationTokenInvalidError,
)
from app.modules.identity.models import EmailChangeToken, EmailVerificationToken, User
from app.modules.identity.service import AuthService, EmailChangeService
from app.modules.identity.services.verification_codes import (
    VERIFICATION_CODE_LENGTH,
    VERIFICATION_CODE_LOCKOUT_SECONDS,
    VERIFICATION_CODE_MAX_ATTEMPTS,
    VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS,
    VERIFICATION_CODE_TTL,
    generate_verification_code,
    hash_verification_code,
    lockout_key_for_email,
)


@pytest.fixture(autouse=True)
async def _code_redis(monkeypatch):
    """One Redis client per test, on the test's own loop.

    The process-wide client in app.core.redis is bound to whichever loop
    created it, and pytest-asyncio gives every test a fresh loop — the same
    harness artifact tests/conftest.py documents for the DB engine. So the
    service is pointed at a fresh client here, exactly like
    test_auth_lockout's service_redis fixture does for the login lockout.
    (In production there is one loop, so this is purely a harness artifact.)
    """
    import os

    import redis.asyncio as aioredis

    from app.modules.identity import service as identity_service

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    monkeypatch.setattr(identity_service, "get_redis_or_none", lambda: client)
    yield client
    await client.aclose()


def _email() -> str:
    return f"code-{uuid.uuid4().hex[:8]}@test.local"


async def _register(db, **kw):
    return await AuthService.register(
        db,
        tenant_name=kw.pop("tenant_name", "Code Store"),
        tenant_slug=None,
        email=kw.pop("email", _email()),
        password="strong-password-1",
        full_name="Code Owner",
        **kw,
    )


async def _live_code_row(db, user_id):
    return (
        await db.execute(
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.consumed_at.is_(None),
            )
            .order_by(EmailVerificationToken.requested_at.desc())
        )
    ).scalar_one()


def _raw_code(row) -> str:
    from app.core.secrets import get_envelope_store

    return get_envelope_store().decrypt(row.encrypted_token).value


async def _clear_lockout(email: str) -> None:
    import os

    import redis.asyncio as aioredis

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    try:
        await client.delete(lockout_key_for_email(email))
    finally:
        await client.aclose()


# ── the policy numbers ───────────────────────────────────────────────────────


def test_the_code_policy_is_the_big_platform_pattern() -> None:
    """6 digits / 10 minutes / 60s resend / 5 attempts / 15-minute lockout.

    NIST SP 800-63B-4 §3.1.3.2: at least six digits, valid at most 10 minutes,
    single use, rate limiting required. The guides agree on the rest.
    """
    assert VERIFICATION_CODE_LENGTH == 6
    assert VERIFICATION_CODE_TTL == timedelta(minutes=10)
    assert VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS == 60
    assert VERIFICATION_CODE_MAX_ATTEMPTS == 5
    assert VERIFICATION_CODE_LOCKOUT_SECONDS == 15 * 60


def test_codes_are_six_digits_from_a_secure_random_source() -> None:
    seen = {generate_verification_code() for _ in range(200)}
    assert len(seen) > 190, "codes must not repeat meaningfully"
    assert all(len(c) == 6 and c.isdigit() for c in seen)


def test_the_stored_hash_is_keyed_not_a_plain_sha256() -> None:
    """A 6-digit code has only a million values: a plain sha256 of it is
    brute-forceable offline from a database leak. The stored hash is an HMAC
    with the server secret, so the row alone proves nothing."""
    code = "123456"
    bound = dict(purpose="email_verify", user_id=uuid.uuid4(), email="a@test.local")
    assert hash_verification_code(code, **bound) != hashlib.sha256(code.encode()).hexdigest()
    assert hash_verification_code(code, **bound) == hash_verification_code(code, **bound)


# ── the signup code flow ─────────────────────────────────────────────────────


async def test_signup_queues_a_code_not_a_link(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    assert len(code) == 6 and code.isdigit()
    assert row.token_hash == hash_verification_code(
        code, purpose="email_verify", user_id=user.id, email=email
    )
    assert row.expires_at - row.requested_at == VERIFICATION_CODE_TTL


async def test_the_correct_code_verifies_and_is_single_use(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)

    verified = await AuthService.verify_email(db, email=email, code=code)
    assert verified.id == user.id
    await db.refresh(user)
    assert user.email_verified is True

    with pytest.raises(VerificationTokenInvalidError):
        await AuthService.verify_email(db, email=email, code=code)


async def test_a_wrong_code_fails_and_does_not_verify(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    wrong = "000000" if code != "000000" else "111111"
    with pytest.raises(VerificationCodeInvalidError):
        await AuthService.verify_email(db, email=email, code=wrong)
    await db.refresh(user)
    assert user.email_verified is False
    # The real code still works after one wrong guess.
    await AuthService.verify_email(db, email=email, code=code)


async def test_an_expired_code_fails(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.flush()
    with pytest.raises(VerificationTokenInvalidError):
        await AuthService.verify_email(db, email=email, code=code)


async def test_five_wrong_codes_lock_the_account(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(VERIFICATION_CODE_MAX_ATTEMPTS - 1):
        with pytest.raises(VerificationCodeInvalidError):
            await AuthService.verify_email(db, email=email, code=wrong)
    with pytest.raises(VerificationCodeLockedError):
        await AuthService.verify_email(db, email=email, code=wrong)
    # Even the RIGHT code is refused while locked.
    with pytest.raises(VerificationCodeLockedError):
        await AuthService.verify_email(db, email=email, code=code)
    await db.refresh(user)
    assert user.email_verified is False
    # After the lockout lapses, a fresh code verifies.
    await _clear_lockout(email)
    # The 60-second resend cooldown still applies: age the row past it.
    row.requested_at = datetime.now(UTC) - timedelta(seconds=61)
    await db.flush()
    assert await AuthService.queue_email_verification(db, user=user) is True
    row = await _live_code_row(db, user.id)
    await AuthService.verify_email(db, email=email, code=_raw_code(row))


async def test_a_resend_does_not_reset_the_attempt_budget(db) -> None:
    """The counter belongs to the ACCOUNT, not to the code (NIST): asking for
    a new code must not buy five fresh guesses."""
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(3):
        with pytest.raises(VerificationCodeInvalidError):
            await AuthService.verify_email(db, email=email, code=wrong)
    # Resend (after the cooldown) issues a new code but keeps the budget.
    row.requested_at = datetime.now(UTC) - timedelta(seconds=61)
    await db.flush()
    assert await AuthService.queue_email_verification(db, user=user) is True
    # The fourth wrong guess is still "invalid"; the fifth spends the budget
    # and answers locked — the resend bought no fresh guesses.
    with pytest.raises(VerificationCodeInvalidError):
        await AuthService.verify_email(db, email=email, code=wrong)
    with pytest.raises(VerificationCodeLockedError):
        await AuthService.verify_email(db, email=email, code=wrong)
    with pytest.raises(VerificationCodeLockedError):
        await AuthService.verify_email(db, email=email, code=wrong)
    await _clear_lockout(email)


async def test_resend_is_throttled_for_sixty_seconds(db) -> None:
    email = _email()
    user, _tenant = await _register(db, email=email)
    assert await AuthService.queue_email_verification(db, user=user) is False


async def test_no_new_code_is_issued_while_locked(db) -> None:
    """A 10-minute code issued into a 15-minute lockout would expire before
    it could be used, so the queue refuses while the account is locked."""
    email = _email()
    user, _tenant = await _register(db, email=email)
    row = await _live_code_row(db, user.id)
    code = _raw_code(row)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(VERIFICATION_CODE_MAX_ATTEMPTS):
        try:
            await AuthService.verify_email(db, email=email, code=wrong)
        except (
            VerificationCodeInvalidError,
            VerificationTokenInvalidError,
            VerificationCodeLockedError,
        ):
            pass
    row.requested_at = datetime.now(UTC) - timedelta(seconds=61)
    await db.flush()
    assert await AuthService.queue_email_verification(db, user=user) is False
    await _clear_lockout(email)


async def test_the_old_link_token_is_refused(db) -> None:
    """A 32-char link token is not a code: the link flow is fully removed."""
    email = _email()
    user, _tenant = await _register(db, email=email)
    import secrets

    with pytest.raises(VerificationCodeInvalidError):
        await AuthService.verify_email(db, email=email, code=secrets.token_urlsafe(32))
    await db.refresh(user)
    assert user.email_verified is False


# ── the route shape ──────────────────────────────────────────────────────────


def test_verify_email_body_is_email_plus_six_digits() -> None:
    from pydantic import ValidationError as PydanticError

    from app.modules.identity.schemas import VerifyEmailRequest

    with pytest.raises(PydanticError):
        VerifyEmailRequest(token="a" * 43)  # the link body is gone
    with pytest.raises(PydanticError):
        VerifyEmailRequest(email="a@example.dev", code="12345")
    with pytest.raises(PydanticError):
        VerifyEmailRequest(email="a@example.dev", code="12345a")
    body = VerifyEmailRequest(email="a@example.dev", code="123456")
    assert body.code == "123456"


# ── the email itself ─────────────────────────────────────────────────────────


async def test_the_verification_email_contains_a_code_and_no_link(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.modules.identity import email_delivery
    from app.modules.identity.email_delivery import ResendEmailSender

    captured: dict = {}

    async def _fake_send(self, *, delivery_id, payload):
        captured.update(payload)

    monkeypatch.setattr(ResendEmailSender, "_send", _fake_send)
    # The sender refuses before it sends when delivery is unconfigured —
    # the same get_settings patch test_auth_emails_arabic._sender applies.
    monkeypatch.setattr(
        email_delivery,
        "get_settings",
        lambda: SimpleNamespace(
            auth_email_delivery_configured=True,
            frontend_public_url="https://fihrist.world",
            email_from="security@fihrist.world",
            resend_api_key="re_test",
        ),
    )
    sender = ResendEmailSender()
    await sender.send_email_verification(
        delivery_id=uuid.uuid4(), recipient="merchant@example.com", code="482916"
    )
    html = captured["html"]
    text = captured["text"]
    assert "482916" in html and "482916" in text
    assert "/verify-email" not in html and "/verify-email" not in text
    assert "#token=" not in html and "#token=" not in text
    assert "١٠" in text  # the email states the 10-minute expiry (Arabic digits)


# ── change-email uses codes too ──────────────────────────────────────────────


async def test_change_email_uses_two_codes_not_two_links(db, tenant_ctx) -> None:
    from app.modules.identity.services.email_change import CHANGE_TTL

    assert CHANGE_TTL == timedelta(minutes=10)
    user = tenant_ctx.user
    await EmailChangeService.request(
        db, user_id=user.id, current_password="secret-password", new_email="new@example.dev"
    )
    rows = (
        (
            await db.execute(
                select(EmailChangeToken)
                .where(EmailChangeToken.user_id == user.id)
                .order_by(EmailChangeToken.side)
            )
        )
        .scalars()
        .all()
    )
    assert [r.side for r in rows] == ["new", "old"]
    codes = {r.side: _raw_code(r) for r in rows}
    assert all(len(c) == 6 and c.isdigit() for c in codes.values())
    for r in rows:
        inbox = user.email if r.side == "old" else r.new_email
        assert r.token_hash == hash_verification_code(
            codes[r.side],
            purpose="email_change",
            user_id=user.id,
            email=inbox,
            side=r.side,
        )
        assert r.expires_at - r.requested_at == timedelta(minutes=10)


async def test_change_email_confirm_needs_code_and_inbox(db, tenant_ctx) -> None:
    from pydantic import ValidationError as PydanticError

    from app.modules.identity.schemas import EmailChangeConfirm

    with pytest.raises(PydanticError):
        EmailChangeConfirm(token="a" * 43)  # the link body is gone
    with pytest.raises(PydanticError):
        EmailChangeConfirm(code="12345", email="new@example.dev")
    body = EmailChangeConfirm(code="123456", email="new@example.dev")
    assert body.code == "123456"

    user = tenant_ctx.user
    old_email = user.email
    await EmailChangeService.request(
        db, user_id=user.id, current_password="secret-password", new_email="moved@example.dev"
    )
    rows = (
        (await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id)))
        .scalars()
        .all()
    )
    codes = {r.side: _raw_code(r) for r in rows}
    with pytest.raises(VerificationCodeInvalidError):
        await EmailChangeService.confirm(db, code="000000", email=old_email)
    assert await EmailChangeService.confirm(db, code=codes["old"], email=old_email) == "old"
    assert (
        await EmailChangeService.confirm(db, code=codes["new"], email="moved@example.dev")
        == "applied"
    )
    reloaded = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    assert reloaded.email == "moved@example.dev"


async def test_change_email_code_expiry_is_enforced(db, tenant_ctx) -> None:
    user = tenant_ctx.user
    await EmailChangeService.request(
        db, user_id=user.id, current_password="secret-password", new_email="late@example.dev"
    )
    rows = (
        (await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id)))
        .scalars()
        .all()
    )
    codes = {r.side: _raw_code(r) for r in rows}
    for r in rows:
        r.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.flush()
    with pytest.raises(VerificationTokenInvalidError):
        await EmailChangeService.confirm(db, code=codes["old"], email=user.email)


async def test_change_email_delivery_sends_a_code_not_a_link(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.modules.identity import email_delivery
    from app.modules.identity.email_delivery import ResendEmailSender

    captured: dict = {}

    async def _fake_send(self, *, delivery_id, payload):
        captured.update(payload)

    monkeypatch.setattr(ResendEmailSender, "_send", _fake_send)
    monkeypatch.setattr(
        email_delivery,
        "get_settings",
        lambda: SimpleNamespace(
            auth_email_delivery_configured=True,
            frontend_public_url="https://fihrist.world",
            email_from="security@fihrist.world",
            resend_api_key="re_test",
        ),
    )
    sender = ResendEmailSender()
    await sender.send_email_change_confirm(
        delivery_id=uuid.uuid4(),
        recipient="merchant@example.com",
        code="482916",
        side="new",
    )
    assert "482916" in captured["html"] and "482916" in captured["text"]
    assert "/confirm-email-change" not in captured["html"]
    assert "#token=" not in captured["html"]


# ── frontend alignment (Worker 2 contracts) ──────────────────────────────────


async def test_change_email_confirm_requires_the_inbox(db, tenant_ctx) -> None:
    """The inbox is required (review team 1, security): a code presented
    with no inbox named counted against nobody's guess budget, so wrong
    guesses were unlimited and a correct guess confirmed a side outright."""
    from pydantic import ValidationError as PydanticValidationError

    from app.core.errors import ValidationError
    from app.modules.identity.schemas import EmailChangeConfirm

    with pytest.raises(PydanticValidationError):
        EmailChangeConfirm(code="123456")

    user = tenant_ctx.user
    await EmailChangeService.request(
        db, user_id=user.id, current_password="secret-password", new_email="solo@example.dev"
    )
    rows = (
        (await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id)))
        .scalars()
        .all()
    )
    codes = {r.side: _raw_code(r) for r in rows}
    with pytest.raises(ValidationError):
        await EmailChangeService.confirm(db, code=codes["old"])
    assert await EmailChangeService.confirm(db, code=codes["old"], email=user.email) == "old"
    assert (
        await EmailChangeService.confirm(db, code=codes["new"], email="solo@example.dev")
        == "applied"
    )
    reloaded = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    assert reloaded.email == "solo@example.dev"


async def test_change_email_resend_issues_fresh_codes_for_both_sides(db, tenant_ctx) -> None:
    """POST /auth/email-change/resend's engine: fresh codes for the pending
    change, old batch retired, 60-second cooldown, neutral when there is
    nothing pending or the address is not part of the change."""
    user = tenant_ctx.user
    # Nothing pending: neutral False.
    assert await EmailChangeService.resend(db, user_id=user.id, email="new@example.dev") is False
    await EmailChangeService.request(
        db, user_id=user.id, current_password="secret-password", new_email="moved2@example.dev"
    )
    old_codes = {
        r.side: _raw_code(r)
        for r in (
            await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id))
        )
        .scalars()
        .all()
    }
    # Inside the cooldown: refused.
    assert await EmailChangeService.resend(db, user_id=user.id, email="moved2@example.dev") is False
    # An address that is not part of the change: refused, neutrally.
    rows = (
        (await db.execute(select(EmailChangeToken).where(EmailChangeToken.user_id == user.id)))
        .scalars()
        .all()
    )
    for r in rows:
        r.requested_at = datetime.now(UTC) - timedelta(seconds=61)
    await db.flush()
    assert (
        await EmailChangeService.resend(db, user_id=user.id, email="stranger@example.dev") is False
    )
    # Past the cooldown, the pending new address gets a fresh batch.
    assert await EmailChangeService.resend(db, user_id=user.id, email="moved2@example.dev") is True
    fresh = (
        (
            await db.execute(
                select(EmailChangeToken)
                .where(
                    EmailChangeToken.user_id == user.id,
                    EmailChangeToken.consumed_at.is_(None),
                )
                .order_by(EmailChangeToken.side)
            )
        )
        .scalars()
        .all()
    )
    assert [r.side for r in fresh] == ["new", "old"]
    fresh_codes = {r.side: _raw_code(r) for r in fresh}
    assert fresh_codes != old_codes
    # The retired codes no longer confirm — they are spent, so they read
    # as expired (ask for a fresh code), not as a wrong guess.
    with pytest.raises(VerificationTokenInvalidError):
        await EmailChangeService.confirm(db, code=old_codes["old"], email=user.email)
    assert await EmailChangeService.confirm(db, code=fresh_codes["old"], email=user.email) == "old"
    assert (
        await EmailChangeService.confirm(db, code=fresh_codes["new"], email="moved2@example.dev")
        == "applied"
    )


def test_the_email_change_resend_route_is_registered() -> None:
    from app.modules.identity.routers import auth as auth_router

    assert "/auth/email-change/resend" in {route.path for route in auth_router.router.routes}


def test_wrong_and_expired_codes_carry_different_error_codes() -> None:
    """The frontend classifies a failure from its error code
    (emailVerification.js classifyVerificationError): a wrong code is
    "wrong — try again", an expired one is "expired — ask for a fresh
    code". One error for both would mislabel a typo as expired."""
    assert VerificationCodeInvalidError.code == "verification_code_invalid"
    assert VerificationTokenInvalidError.code == "verification_token_invalid"
    assert VerificationCodeLockedError.code == "verification_code_locked"


# ── verification signs you in (design elevation phase 1) ────────────────────


async def test_verification_opens_a_session_straight_to_setup(db) -> None:
    """The typed code proved the inbox: the fresh signup gets the same
    token pair a password login returns instead of the login door."""
    from app.modules.identity.models import RefreshToken

    email = _email()
    user, tenant = await _register(db, email=email)
    code = _raw_code(await _live_code_row(db, user.id))

    verified = await AuthService.verify_email(db, email=email, code=code)
    pair, tenant_id = await AuthService.issue_session_after_email_verification(
        db, user=verified, user_agent="pytest", ip="127.0.0.1"
    )
    assert pair is not None
    assert pair.access_token and pair.refresh_token
    assert tenant_id == tenant.id
    rows = (
        (await db.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].tenant_id == tenant.id


async def test_verification_never_bypasses_mfa(db) -> None:
    """A code proves the inbox, not the authenticator: with MFA enrolled
    the session is withheld (sign_in_required) and verification stands."""
    from app.core import mfa

    email = _email()
    user, _tenant = await _register(db, email=email)
    enrolled = await mfa.enroll_mfa(db, user_id=user.id)
    await mfa.confirm_mfa(db, user_id=user.id, code=mfa._totp(enrolled.secret))
    code = _raw_code(await _live_code_row(db, user.id))

    verified = await AuthService.verify_email(db, email=email, code=code)
    await db.refresh(user)
    assert user.email_verified is True
    pair, tenant_id = await AuthService.issue_session_after_email_verification(
        db, user=verified, user_agent="pytest", ip="127.0.0.1"
    )
    assert pair is None
    assert tenant_id is None


# ── verification signs you in (design elevation phase 1) ────────────────────


async def test_verification_opens_a_session_straight_to_setup(db) -> None:
    """The typed code proved the inbox: the fresh signup gets the same
    token pair a password login returns instead of the login door."""
    from app.modules.identity.models import RefreshToken

    email = _email()
    user, tenant = await _register(db, email=email)
    code = _raw_code(await _live_code_row(db, user.id))

    verified = await AuthService.verify_email(db, email=email, code=code)
    pair, tenant_id = await AuthService.issue_session_after_email_verification(
        db, user=verified, user_agent="pytest", ip="127.0.0.1"
    )
    assert pair is not None
    assert pair.access_token and pair.refresh_token
    assert tenant_id == tenant.id
    rows = (
        (await db.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].tenant_id == tenant.id


async def test_verification_never_bypasses_mfa(db) -> None:
    """A code proves the inbox, not the authenticator: with MFA enrolled
    the session is withheld (sign_in_required) and verification stands."""
    from app.core import mfa

    email = _