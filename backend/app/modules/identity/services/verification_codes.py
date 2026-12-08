"""Email verification CODES (HAMED's order, 2026-12-07: the link system is cancelled).

The system used to send a magic LINK. It now sends a short numeric code the
person types in — signup verification and change-email confirmation alike.
The numbers follow the established pattern, not a guess:

* 6 digits — NIST SP 800-63B-4 §3.1.3.2 ("at least six decimal digits"),
  and the code every big platform sends (Google, Apple, Stripe, GitHub).
* 10-minute expiry — the NIST maximum for an out-of-band secret ("the
  authentication SHALL be considered invalid unless completed within 10
  minutes"); email can be delayed a minute or two, so the full window is
  used rather than a shorter one that turns slow delivery into a support call.
* 60-second resend cooldown — the throttle the old link flow already had,
  and the 30–60s the guides recommend; the resend button shows a countdown.
* 5 wrong attempts per ACCOUNT, then a 15-minute lockout (doubling, 24h cap)
  — the same escalation as the login lockout. The counter belongs to the
  account, NOT to the code: asking for a new code must not buy five fresh
  guesses (NIST: the failed-attempt count does not reset when a new secret
  is issued), and no new code is issued while the account is locked — a
  10-minute code issued into a 15-minute lockout would expire before it
  could be used.
* Single use, hash only: the code is stored as an HMAC-SHA256 with the
  server secret, never in plaintext and never in a log. A plain sha256 of a
  6-digit code is brute-forceable offline from a database leak (a million
  values); the keyed hash is not. The raw code is kept envelope-encrypted
  only while delivery is pending, exactly like the old link token, and
  cleared once sent.

The attempt budget lives in Redis under its own namespace (``prefix``), NOT
in the login lockout's: a run of bad passwords must not lock the owner out
of verifying their inbox, and a run of bad codes must not lock them out of
signing in. Fail-open on a Redis outage mirrors the login lockout — the §25
auth bucket in front of ``/auth/*`` still caps request volume, so an outage
degrades the per-account budget rather than taking verification down.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from app.core import auth_lockout
from app.core.config import get_settings
from app.core.redis import get_redis_or_none

logger = logging.getLogger(__name__)

#: Six digits, from a CSPRNG, zero-padded (NIST SP 800-63B-4 §3.1.3.2).
VERIFICATION_CODE_LENGTH = 6
#: A code lives ten minutes (the NIST maximum for an out-of-band secret).
VERIFICATION_CODE_TTL = timedelta(minutes=10)
#: Resend cooldown, in seconds (the old link flow's throttle, kept).
VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS = 60
#: Wrong guesses per account before the lockout.
VERIFICATION_CODE_MAX_ATTEMPTS = 5
#: First lockout after the attempts run out (doubling, 24h cap — the login
#: lockout's escalation, reused through auth_lockout's parameters).
VERIFICATION_CODE_LOCKOUT_SECONDS = 15 * 60
#: How long the failure counter itself survives without a new failure.
VERIFICATION_CODE_COUNTER_TTL_SECONDS = 24 * 60 * 60

_CODE_NAMESPACE = "email_verification_code"


def generate_verification_code() -> str:
    """One fresh code: ``secrets`` randomness, never a timestamp or counter."""
    return f"{secrets.randbelow(10**VERIFICATION_CODE_LENGTH):0{VERIFICATION_CODE_LENGTH}d}"


def hash_verification_code(
    code: str,
    *,
    purpose: str,
    user_id: object,
    email: str,
    side: str = "",
) -> str:
    """The keyed hash stored in ``token_hash``, BOUND to its context.

    HMAC-SHA256 with the server secret (``jwt_secret``) over
    ``purpose|user_id|email|side|code``: the row alone can never be
    brute-forced back to the code, a rotated secret invalidates only codes
    younger than ten minutes, and — the review-team-3 fix — the same six
    digits issued to two accounts (or to both sides of one email change)
    hash differently, so a code can only ever match the account, purpose
    and inbox it was issued for. Before the binding, lookups were global
    by hash alone: collisions 500'd on ``scalar_one_or_none`` and a guess
    was checked against every live code in the system.
    """
    secret = get_settings().jwt_secret.encode("utf-8")
    bound = f"{purpose}|{user_id}|{email.strip().lower()}|{side}|{code}"
    return hmac.new(secret, bound.encode("utf-8"), hashlib.sha256).hexdigest()


def lockout_key_for_email(email: str) -> str:
    """The Redis key that owns one address's code-guess budget."""
    return auth_lockout.lockout_key("", email, prefix=_CODE_NAMESPACE)


def _get_redis():
    """The Redis client, resolved the way ``_lockout_op`` resolves it: the
    identity service module's re-export wins when a test patches it there."""
    import sys

    svc = sys.modules.get("app.modules.identity.service")
    getter = getattr(svc, "get_redis_or_none", get_redis_or_none) if svc else get_redis_or_none
    return getter()


async def verification_code_status(email: str) -> auth_lockout.LockoutStatus | None:
    return await _status_for_key(email)


async def _status_for_key(key: str) -> auth_lockout.LockoutStatus | None:
    """The account's code-guess budget, or None when Redis is unavailable.

    None means "proceed": a cache outage must not take verification down
    (the same fail-open the login lockout documents), and the §25 bucket in
    front of /auth/* still caps raw request volume.
    """
    redis = _get_redis()
    if redis is None:
        return None
    try:
        return await auth_lockout.check(redis, ip="", email=key, prefix=_CODE_NAMESPACE)
    except Exception:  # noqa: BLE001 — any Redis failure means "skip the layer"
        logger.warning("auth.verification_code_lockout_unreachable", exc_info=True)
        return None


async def record_verification_failure(email: str) -> auth_lockout.LockoutStatus | None:
    return await _record_failure_for_key(email)


async def _record_failure_for_key(key: str) -> auth_lockout.LockoutStatus | None:
    """Record one wrong code for the account; None when Redis is unavailable."""
    redis = _get_redis()
    if redis is None:
        return None
    try:
        return await auth_lockout.record_failure(
            redis,
            ip="",
            email=key,
            threshold=VERIFICATION_CODE_MAX_ATTEMPTS,
            base_lock_seconds=VERIFICATION_CODE_LOCKOUT_SECONDS,
            max_lock_seconds=24 * 60 * 60.0,
            counter_ttl_seconds=VERIFICATION_CODE_COUNTER_TTL_SECONDS,
            prefix=_CODE_NAMESPACE,
        )
    except Exception:  # noqa: BLE001 — any Redis failure means "skip the layer"
        logger.warning("auth.verification_code_lockout_unreachable", exc_info=True)
        return None


async def reset_verification_attempts(email: str) -> None:
    """Clear the account's code-guess budget — call after a SUCCESSFUL verify."""
    redis = _get_redis()
    if redis is None:
        return
    try:
        await auth_lockout.reset(redis, ip="", email=email, prefix=_CODE_NAMESPACE)
    except Exception:  # noqa: BLE001 — best effort; a stale counter expires on its own
        logger.warning("auth.verification_code_lockout_unreachable", exc_info=True)
