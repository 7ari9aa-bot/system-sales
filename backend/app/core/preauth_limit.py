"""Per-address limits on the endpoints that send mail BEFORE sign-in.

The strict IP bucket in middleware §25 already caps how many credential
requests one address may make. It cannot stop a distributed attempt aimed at
ONE mailbox, which is the shape of reset-link spam and verification spam: many
addresses, one victim's inbox, one mail quota.

This counter is keyed by the normalized address (hashed, never raw, so a
hostile string cannot shape the key namespace) and is deliberately fail-OPEN.
The IP bucket already fails closed, so a Redis outage must not become "nobody
can reset a password"; it only gives up the per-mailbox cap.
"""

from __future__ import annotations

import hashlib
import time

from app.core.errors import RateLimitExceededError
from app.core.redis import get_redis_or_none

#: One mailbox may ask for this many mails of a given kind per window.
DEFAULT_LIMIT = 5
#: The window: an hour is short enough that a blocked person retries later and
#: long enough that a mail-bomb run cannot simply wait it out.
DEFAULT_WINDOW_SECONDS = 60 * 60

_PREFIX = "preauth_email"

# Sliding window in one call: prune, count, then record only if allowed.
_CHECK_LUA = """
local key       = KEYS[1]
local now_ms    = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit     = tonumber(ARGV[3])
local member    = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now_ms - window_ms)
local used = redis.call('ZCARD', key)
if used >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local oldest_ms = tonumber(oldest[2] or now_ms)
  local retry_ms = window_ms - (now_ms - oldest_ms)
  if retry_ms < 0 then retry_ms = 0 end
  return {0, used, retry_ms}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return {1, used + 1, 0}
"""


def email_key(purpose: str, email: str) -> str:
    """The Redis key for one (purpose, address) pair."""
    normalized = email.strip().lower()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return f"{_PREFIX}:{purpose}:{digest}"


async def check_email_quota(
    *,
    email: str,
    purpose: str,
    limit: int = DEFAULT_LIMIT,
    window_seconds: int = DEFAULT_WINDOW_SECONDS,
    clock: float | None = None,
) -> None:
    """Refuse the request when this address has used its allowance.

    ``purpose`` separates the budgets (a verification resend must not spend the
    reset allowance), because they are different user intents with different
    abuse shapes.
    """
    if not email or "@" not in email:
        return
    client = get_redis_or_none()
    if client is None:
        return
    now_ms = int((clock if clock is not None else time.time()) * 1000)
    window_ms = int(window_seconds * 1000)
    member = f"{now_ms}:{time.perf_counter_ns()}"
    try:
        allowed, _used, retry_ms = await client.eval(
            _CHECK_LUA,
            1,
            email_key(purpose, email),
            now_ms,
            window_ms,
            limit,
            member,
        )
    except Exception:  # noqa: BLE001 - fail open, the IP bucket fails closed
        return
    if int(allowed) == 0:
        raise RateLimitExceededError(
            "too many requests for this address",
            details={"tier": "preauth_email", "retry_after": round(int(retry_ms) / 1000, 1)},
            retry_after_seconds=int(retry_ms) / 1000,
        )
