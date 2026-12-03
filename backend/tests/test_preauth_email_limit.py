"""Per-address limits on the mail-sending endpoints, and the invite bucket.

Two gaps from docs/reviews/auth-gap-inventory.md are pinned here:

* M5 - the strict IP bucket caps volume per address but not per MAILBOX, so a
  distributed run can mail-bomb one victim; register, resend and reset now also
  spend a per-address allowance.
* the invitation accept route lives outside /auth/ and was reaching the generic
  bucket even though it mints a session.
"""

from __future__ import annotations

import pytest

from app.core import preauth_limit
from app.core.errors import RateLimitExceededError
from app.core.middleware import _bucket_for


class _StubRedis:
    """Answers the Lua check with a scripted verdict and records the keys."""

    def __init__(self, verdict):
        self.verdict = verdict
        self.keys: list[str] = []

    async def eval(self, script, numkeys, key, *args):  # noqa: ANN001, ARG002
        self.keys.append(key)
        return self.verdict


class _BrokenRedis:
    async def eval(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("redis is down")


@pytest.fixture(autouse=True)
def _no_real_redis(monkeypatch):
    monkeypatch.setattr(preauth_limit, "get_redis_or_none", lambda: _StubRedis((1, 1, 0)))


def test_the_key_never_carries_the_address() -> None:
    key = preauth_limit.email_key("password_reset", "Someone@Example.com")
    assert "someone" not in key.lower()
    assert "example.com" not in key.lower()
    # Normalization: the same address in any case shares one budget.
    assert key == preauth_limit.email_key("password_reset", "someone@example.com")


def test_purposes_do_not_share_a_budget() -> None:
    assert preauth_limit.email_key("register", "a@b.co") != preauth_limit.email_key(
        "password_reset", "a@b.co"
    )


async def test_an_allowed_request_passes() -> None:
    await preauth_limit.check_email_quota(email="a@b.co", purpose="register")


async def test_an_exhausted_allowance_raises_429(monkeypatch) -> None:
    monkeypatch.setattr(
        preauth_limit, "get_redis_or_none", lambda: _StubRedis((0, 5, 42_000))
    )
    with pytest.raises(RateLimitExceededError) as raised:
        await preauth_limit.check_email_quota(email="a@b.co", purpose="register")
    assert raised.value.details["tier"] == "preauth_email"
    assert raised.value.details["retry_after"] == 42.0


async def test_redis_outage_fails_open(monkeypatch) -> None:
    monkeypatch.setattr(preauth_limit, "get_redis_or_none", lambda: _BrokenRedis())
    # The IP bucket fails closed; this one must not add a second outage mode.
    await preauth_limit.check_email_quota(email="a@b.co", purpose="register")


async def test_no_redis_configured_is_not_an_error(monkeypatch) -> None:
    monkeypatch.setattr(preauth_limit, "get_redis_or_none", lambda: None)
    await preauth_limit.check_email_quota(email="a@b.co", purpose="register")


async def test_an_address_without_at_is_ignored() -> None:
    await preauth_limit.check_email_quota(email="not-an-address", purpose="register")


def test_invitation_accept_uses_the_strict_bucket() -> None:
    assert _bucket_for("/api/v1/invitations/accept")[0] == "auth"


def test_the_mail_endpoints_use_the_strict_bucket() -> None:
    for path in ("/auth/register", "/auth/resend-verification", "/auth/password-reset/request"):
        assert _bucket_for("/api/v1" + path)[0] == "auth", path


# --- The 429 a person actually receives -------------------------------------
#
# The quota raised a correct status with an English sentence and dropped its
# retry hint (``details`` stay internal), so the screen said "Rate limit
# exceeded" and the client had nothing to back off with. These pin the contract.


def test_the_throttle_message_a_person_reads_is_arabic() -> None:
    from app.core.errors import build_error_body

    exc = RateLimitExceededError(
        "too many requests for this address", retry_after_seconds=42
    )
    body = build_error_body(exc)
    message = body["error"]["message"]
    assert any("\u0600" <= ch <= "\u06ff" for ch in message)
    # The canonical English stays on the exception for logs.
    assert exc.message == "too many requests for this address"


def test_a_throttled_client_is_told_how_long_to_wait() -> None:
    from app.core.errors import build_error_body, error_headers

    exc = RateLimitExceededError("too many requests for this address", retry_after_seconds=42.4)
    assert build_error_body(exc)["retry_after"] == 42
    assert error_headers(exc) == {"Retry-After": "42"}


def test_the_wait_is_never_zero() -> None:
    from app.core.errors import error_headers

    # Sub-second remainders round down to zero, and "Retry-After: 0" invites the
    # immediate retry the limiter exists to stop.
    exc = RateLimitExceededError("rate limit exceeded", retry_after_seconds=0.2)
    assert error_headers(exc) == {"Retry-After": "1"}


def test_an_error_without_a_wait_carries_no_header() -> None:
    from app.core.errors import build_error_body, error_headers

    exc = RateLimitExceededError("rate limit exceeded")
    assert error_headers(exc) == {}
    assert "retry_after" not in build_error_body(exc)


def test_the_middleware_throttle_lines_are_arabic_too() -> None:
    from app.core.user_messages import arabic_for

    for line in ("rate limit exceeded", "try again later"):
        assert arabic_for(line), line
