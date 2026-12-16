"""Vision indexer (spec §12.6) — offline embedding of approved product media.

One vector per approved catalog image, pinned to the embedding model by the
UNIQUE constraint (uq_product_embeddings_image_model_version): re-running is
an idempotent upsert, and a provider-model change is a full re-index by
construction — a row for the old model simply stops matching retrieval's
model filter. Catalog reads ride parameter-bound ``sa.text()`` SQL (the
read-model precedent; a NEW cross-module import site would raise the boundary
ratchet), and only images of SELLABLE products are embedded, so retrieval can
never surface a draft or archived product.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import time
import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ExternalProviderError
from app.core.storage import get_storage
from app.modules.ai.agents.customer.vision.retrieval import MODEL_VERSION
from app.modules.ai.models import ProductEmbedding
from app.modules.ai.providers import MultimodalContent
from app.modules.ai.tools import sellable_product_statuses

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Provider pacing (2026-12-12 incident).
#
# Jina answered HTTP 429 at 218k-221k tokens/min against a 100k/min key
# limit and vision processed stayed at zero. Three defects compounded:
# batches of 16 with no token budget, a per-image isolation fallback that
# re-sent every image singly after a 429 (multiplying the very consumption
# the provider had just refused), and a per-tenant transaction that rolled
# back earlier successful batches when a later batch failed.
#
# The fix is pacing BEFORE the call, not apologising after it: reserve a
# conservative per-image token estimate from a shared token bucket
# (80k/min, leaving headroom for retrieval/rerank on the same key), in
# batches of two, with capped exponential backoff + jitter on transient
# failures, a circuit that stops the sweep instead of hammering, per-batch
# commits so partial success survives, and a tenant-fair round-robin sweep.
# Permanent per-image failures (dead URL) still isolate to that image and
# are remembered so they are not re-sent every pass; auth/config failures
# never isolate (sixteen singles cannot fix a bad key).
# ---------------------------------------------------------------------------

_TRANSIENT_STATUSES = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
# Statuses where ONE bad item can poison a batch and isolating items helps.
_PERMANENT_ITEM_STATUSES = frozenset({400, 404, 410, 422})
_PERMANENT_FAILURE_TTL_SECONDS = 24 * 3600
# 404/410 prove the ITEM is gone on the first failure. 400/422 can equally
# be a model/config/payload error, so they are remembered only after a
# streak of consecutive isolated failures for the SAME image+URL: production
# 2026-12-12..16 had one external image the provider could not load
# (400 "Failed to load image") re-sent every 5-minute sweep for days —
# 680 provider errors in 7 days, processed stuck at 0, quota burned on a
# corpse. A config error reaches the same streak for every image and then
# goes quiet for the TTL instead of hammering forever; the remember is
# logged loudly either way, and the TTL retry re-probes after a fix.
_REMEMBERED_ITEM_STATUSES = frozenset({404, 410})
_PERMANENT_FAILURE_STREAK = 3
_MAX_RETRY_AFTER_SECONDS = 300.0


class VisionIndexDeferred(Exception):
    """The provider cannot take this batch now; retry it on a later pass.

    Raised internally for rate limits, an open circuit, and sweep-deadline
    exhaustion. ``index_product_images`` converts it into deferred stats
    (committing whatever already succeeded) instead of failing the tenant.
    """

    def __init__(self, reason: str, *, retry_after_seconds: float | None = None):
        super().__init__(reason)
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds


def provider_status(exc: BaseException) -> int | None:
    """The upstream HTTP status an exception carries, if it carries one."""
    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        status = details.get("status_code")
        if status:
            return int(status)
    status = getattr(exc, "status_code", None)
    return int(status) if status else None


def is_transient_provider_error(exc: BaseException) -> bool:
    """429/5xx/timeout/circuit-open: wait and retry, never isolate items."""
    if isinstance(exc, VisionIndexDeferred):
        return True
    if getattr(exc, "code", None) == "circuit_open":
        return True
    status = provider_status(exc)
    if status is not None:
        return status in _TRANSIENT_STATUSES
    # No status: only an explicitly transport-shaped failure (the provider
    # layer marks httpx transport errors transient=True) is retryable. A
    # malformed response or an unclassified error is NOT assumed transient:
    # retrying it as a 429 would defer healthy images and open the circuit.
    details = getattr(exc, "details", None)
    return isinstance(exc, ExternalProviderError) and bool(
        isinstance(details, dict) and details.get("transient")
    )


def is_permanent_item_error(exc: BaseException) -> bool:
    """A dead/unfetchable image: isolating items can save the rest."""
    return provider_status(exc) in _PERMANENT_ITEM_STATUSES


def backoff_seconds(
    attempt: int,
    *,
    retry_after_seconds: float | None = None,
    jitter: float = 0.0,
) -> float:
    """Capped exponential backoff with jitter; Retry-After wins if larger.

    ``attempt`` is 1-based (first retry waits ~5s, then ~10s, capped 60s).
    ``jitter`` is a 0..1 fraction supplied by the caller so tests can pin
    it; production passes ``random.random()``.
    """
    base = min(60.0, 5.0 * (2 ** max(attempt - 1, 0)))
    wait = base + base * 0.25 * min(max(jitter, 0.0), 1.0)
    if retry_after_seconds is not None:
        wait = max(wait, min(float(retry_after_seconds), _MAX_RETRY_AFTER_SECONDS))
    return wait


_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_per_ms = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local t = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local tokens = tonumber(redis.call('HGET', key, 'tokens'))
local updated = tonumber(redis.call('HGET', key, 'updated_ms'))
if tokens == nil then tokens = capacity end
if updated == nil then updated = now_ms end
tokens = math.min(capacity, tokens + math.max(0, now_ms - updated) * refill_per_ms)
local wait_ms = 0
if tokens >= cost then
    tokens = tokens - cost
else
    wait_ms = math.ceil((cost - tokens) / refill_per_ms)
end
redis.call('HSET', key, 'tokens', tokens, 'updated_ms', now_ms)
redis.call('PEXPIRE', key, 180000)
return wait_ms
"""


class VisionTokenBucket:
    """Token-aware pacing for the indexing lane, shared across workers.

    The provider limit is per API key, so the bucket must be too: Redis
    holds it atomically when available, with a process-local bucket as the
    conservative fallback (same rate, so a Redis outage slows indexing
    rather than un-pacing it). Capacity is ONE batch, not a full minute:
    a 100k burst at the top of a minute is exactly what earns a 429 even
    when the minute average looks legal.
    """

    def __init__(
        self,
        *,
        tokens_per_minute: int,
        capacity_tokens: int,
        redis_client=None,
        key: str = "vision:index:tokens",
        clock=time.monotonic,
        sleep=asyncio.sleep,
    ):
        self.tokens_per_minute = max(int(tokens_per_minute), 1)
        self.capacity_tokens = max(int(capacity_tokens), 1)
        self._redis = redis_client
        self._key = key
        self._clock = clock
        self._sleep = sleep
        self._local_tokens = float(self.capacity_tokens)
        self._local_updated = clock()
        self._local_lock = asyncio.Lock()
        self._redis_retry_at = 0.0

    @property
    def _refill_per_second(self) -> float:
        return self.tokens_per_minute / 60.0

    async def _reserve_redis(self, cost: int) -> float:
        wait_ms = await self._redis.eval(
            _TOKEN_BUCKET_LUA,
            1,
            self._key,
            self.capacity_tokens,
            self._refill_per_second / 1000.0,
            cost,
        )
        return int(wait_ms) / 1000.0

    async def _reserve_local(self, cost: int) -> float:
        async with self._local_lock:
            now = self._clock()
            self._local_tokens = min(
                float(self.capacity_tokens),
                self._local_tokens + max(0.0, now - self._local_updated) * self._refill_per_second,
            )
            self._local_updated = now
            # One-token tolerance: float refill arithmetic can land at
            # cost - 4e-12, and waiting ~0s for that epsilon busy-loops.
            if self._local_tokens >= cost - 1:
                self._local_tokens = max(0.0, self._local_tokens - cost)
                return 0.0
            return (cost - self._local_tokens) / self._refill_per_second

    async def acquire(self, cost: int, *, deadline: float | None = None) -> float:
        """Reserve ``cost`` estimated tokens, waiting for refill if needed.

        Returns total seconds waited. Raises VisionIndexDeferred when the
        wait would cross ``deadline`` (the sweep's time budget), so a pass
        ends cleanly with work deferred instead of being killed mid-batch.
        """
        cost = max(int(cost), 1)
        if cost > self.capacity_tokens:
            # A batch that can never fit the bucket would wait forever;
            # clamp the reservation to capacity (the batch size setting
            # is the real guard, this is the safety net).
            cost = self.capacity_tokens
        waited = 0.0
        while True:
            if self._redis is not None and self._clock() >= self._redis_retry_at:
                try:
                    wait = await self._reserve_redis(cost)
                except Exception:  # noqa: BLE001 — fall back, never un-pace
                    logger.warning("vision.index_token_bucket_redis_failed", exc_info=True)
                    # Do not disable Redis for the process lifetime, and do
                    # not grant a fresh full local bucket on top of whatever
                    # Redis already granted: the local bucket restarts EMPTY
                    # and Redis is retried after a cooldown.
                    self._redis_retry_at = self._clock() + 30.0
                    self._local_tokens = 0.0
                    self._local_updated = self._clock()
                    wait = await self._reserve_local(cost)
            else:
                wait = await self._reserve_local(cost)
            if wait <= 0:
                return waited
            if deadline is not None and self._clock() + wait > deadline:
                raise VisionIndexDeferred(
                    "token budget exhausted for this pass", retry_after_seconds=wait
                )
            await self._sleep(wait)
            waited += wait


class VisionIndexCircuit:
    """Stop-the-sweep circuit for the indexing lane.

    The gateway breaker already backs off the endpoint; this one exists so
    the SWEEP stops cleanly (committing partial success, deferring the
    rest) after a few transient failures instead of walking every tenant
    into the same 429. Half-open is implicit: after the cooldown the next
    batch is the probe, and its success resets the failure count.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock=time.monotonic,
    ):
        self.failure_threshold = max(int(failure_threshold), 1)
        self.cooldown_seconds = max(float(cooldown_seconds), 0.0)
        self._clock = clock
        self._failures = 0
        self._open_until = 0.0

    @property
    def is_open(self) -> bool:
        return self._clock() < self._open_until

    def before_call(self) -> None:
        if self.is_open:
            raise VisionIndexDeferred(
                "vision indexing circuit open",
                retry_after_seconds=self._open_until - self._clock(),
            )

    def record_success(self) -> None:
        self._failures = 0
        self._open_until = 0.0

    def record_failure(self, *, retry_after_seconds: float | None = None) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            cooldown = self.cooldown_seconds
            if retry_after_seconds is not None:
                cooldown = max(cooldown, min(float(retry_after_seconds), _MAX_RETRY_AFTER_SECONDS))
            self._open_until = self._clock() + cooldown
            logger.warning(
                "vision.index_circuit_open failures=%s cooldown_seconds=%.1f",
                self._failures,
                cooldown,
            )


_LIMITERS: dict[str, VisionTokenBucket] = {}
_CIRCUITS: dict[str, VisionIndexCircuit] = {}
_PERMANENT_FAILURES_LOCAL: dict[str, float] = {}
_PERMANENT_FAILURE_STREAKS_LOCAL: dict[str, tuple[int, float]] = {}
# Keys whose streak a SUCCESS cleared locally while the Redis delete was
# not confirmed (Redis down / delete failed). The orphaned Redis counter
# must not count toward a later streak — two 400s, a success, one 400
# would bench a healthy image — so _record_permanent_failure either
# deletes the orphan first or ignores Redis and counts locally while a
# marker lives. Markers expire with the streak TTL they outlive.
_PERMANENT_FAILURE_STREAK_CLEARED_LOCAL: dict[str, float] = {}
# The local fallbacks are process memory with a 24h TTL: without a cap a
# large catalog of dead images (or a config error touching every image)
# grows them without bound for the life of the worker. Expired entries go
# first, then the soonest-to-expire; Redis remains the shared store.
_LOCAL_FAILURE_CACHE_MAX = 4096
# Pages of fetch_limit rows one limited pass may scan while paging past
# known-dead/excluded head rows (see index_product_images).
_MAX_FETCH_PAGES = 50


def _prune_local_failure_cache(cache: dict, now: float) -> None:
    """Evict expired entries, then soonest-expiring, down to the cap.

    Values are either an expiry float (remembered-dead) or a
    ``(count, expiry)`` streak tuple whose expiry is FIXED at the first
    failure of the streak — it never slides, so a streak window always
    ends _PERMANENT_FAILURE_TTL_SECONDS after it opened.
    """

    def _expiry(value) -> float:
        return value[1] if isinstance(value, tuple) else value

    for key in [k for k, v in cache.items() if _expiry(v) <= now]:
        del cache[key]
    overflow = len(cache) - _LOCAL_FAILURE_CACHE_MAX
    if overflow > 0:
        for key, _value in sorted(cache.items(), key=lambda item: _expiry(item[1]))[:overflow]:
            del cache[key]


def _pacing_key(settings) -> str:
    host = (settings.ai_embedding_vision_base_url or "").split("//")[-1].split("/")[0]
    return f"{settings.ai_embedding_vision_provider}:{host}:{settings.ai_embedding_vision_model}"


def _shared_limiter(settings, batch_size: int) -> VisionTokenBucket:
    key = _pacing_key(settings)
    per_image = max(int(settings.ai_embedding_vision_index_estimated_tokens_per_image), 1)
    tokens_per_minute = max(int(settings.ai_embedding_vision_index_tokens_per_minute), 1)
    # Capacity is one batch but never more than the whole minute budget:
    # a large configured batch_size must not burst past the provider limit.
    capacity = min(per_image * max(batch_size, 1), tokens_per_minute)
    limiter = _LIMITERS.get(key)
    if limiter is not None and (
        limiter.capacity_tokens != capacity or limiter.tokens_per_minute != tokens_per_minute
    ):
        limiter = None
    if limiter is None:
        redis_client = None
        try:
            from app.core.redis import get_redis_or_none

            redis_client = get_redis_or_none()
        except Exception:  # noqa: BLE001 — local bucket is the fallback
            redis_client = None
        limiter = VisionTokenBucket(
            tokens_per_minute=tokens_per_minute,
            capacity_tokens=capacity,
            redis_client=redis_client,
            key=f"vision:index:tokens:{key}",
        )
        _LIMITERS[key] = limiter
    return limiter


def _shared_circuit(settings) -> VisionIndexCircuit:
    key = _pacing_key(settings)
    circuit = _CIRCUITS.get(key)
    if circuit is None:
        circuit = VisionIndexCircuit(
            cooldown_seconds=settings.ai_embedding_vision_index_circuit_cooldown_seconds
        )
        _CIRCUITS[key] = circuit
    return circuit


def _permanent_failure_key(settings, model_version: str, image_id, url: str = "") -> str:
    url_hash = hashlib.sha256((url or "").encode()).hexdigest()[:16]
    return f"vision:index:permanent:{_pacing_key(settings)}:{model_version}:{image_id}:{url_hash}"


async def _remember_permanent_failures(settings, model_version: str, entries) -> None:
    """Remember confirmed-dead images (id, url) so passes stop re-sending."""
    entries = list(entries)
    if not entries:
        return
    keys = [
        _permanent_failure_key(settings, model_version, image_id, url) for image_id, url in entries
    ]
    try:
        from app.core.redis import get_redis_or_none

        redis_client = get_redis_or_none()
    except Exception:  # noqa: BLE001
        redis_client = None
    if redis_client is not None:
        try:
            pipe = redis_client.pipeline()
            for key in keys:
                pipe.set(key, "1", ex=_PERMANENT_FAILURE_TTL_SECONDS)
            await pipe.execute()
        except Exception:  # noqa: BLE001 — memory below still covers this process
            logger.warning("vision.index_permanent_store_failed", exc_info=True)
    # Always populate the local union too: if Redis later goes down, a
    # remembered-dead image must stay benched in this process instead of
    # resurrecting for another streak of provider calls. The lookup
    # already unions both stores; the cap bounds the memory.
    now = time.monotonic()
    expiry = now + _PERMANENT_FAILURE_TTL_SECONDS
    for key in keys:
        _PERMANENT_FAILURES_LOCAL[key] = expiry
    _prune_local_failure_cache(_PERMANENT_FAILURES_LOCAL, now)


async def _record_permanent_failure(
    settings, model_version: str, image_id, url: str, status: int | None
) -> bool:
    """Count one isolated permanent failure; True when it should be remembered.

    404/410 remember immediately. Other permanent statuses (400/422) need
    _PERMANENT_FAILURE_STREAK consecutive failures for the same image+URL
    inside the TTL window — one bad sweep never benches a healthy image,
    and a dead one stops burning provider quota every pass. The window is
    FIXED at the first failure (the TTL is set once, never refreshed), so
    a slow drip of failures cannot keep a streak alive forever; a success
    clears the streak entirely (``_clear_permanent_failure_streaks``).
    """
    if status in _REMEMBERED_ITEM_STATUSES:
        return True
    key = _permanent_failure_key(settings, model_version, image_id, url) + ":streak"
    try:
        from app.core.redis import get_redis_or_none

        redis_client = get_redis_or_none()
    except Exception:  # noqa: BLE001
        redis_client = None
    if redis_client is not None:
        streak: int | None = None
        try:
            if _PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.get(key, 0.0) > time.monotonic():
                # A success cleared this streak but the Redis delete was
                # never confirmed: the counter still in Redis predates
                # the success and must not count. Delete the orphan and
                # start fresh; if the delete still fails, fall through
                # to the local streak below (streak stays None via the
                # raise) instead of incrementing the orphan.
                await redis_client.delete(key)
                _PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.pop(key, None)
            streak = int(await redis_client.incr(key))
            if streak == 1:
                # Set the TTL only when the window opens. Refreshing it on
                # every failure would slide the window forever.
                await redis_client.expire(key, _PERMANENT_FAILURE_TTL_SECONDS)
            elif await redis_client.ttl(key) == -1:
                # An earlier INCR landed but its EXPIRE (and the cleanup
                # delete) failed: this key has no TTL and would count
                # failures across an unbounded window forever. Repair
                # the TTL now — only immortal keys are touched, a live
                # window is never refreshed.
                await redis_client.expire(key, _PERMANENT_FAILURE_TTL_SECONDS)
        except Exception:  # noqa: BLE001 — local streak below still bounds this process
            logger.warning("vision.index_permanent_streak_failed", exc_info=True)
            if streak is not None:
                # INCR landed but EXPIRE did not: the key would live
                # forever. Delete it so the local streak below is the one
                # source of truth instead of a parallel immortal counter.
                try:
                    await redis_client.delete(key)
                except Exception:  # noqa: BLE001
                    logger.warning("vision.index_permanent_streak_cleanup_failed", exc_info=True)
            streak = None
        if streak is not None:
            if streak >= _PERMANENT_FAILURE_STREAK:
                try:
                    await redis_client.delete(key)
                except Exception:  # noqa: BLE001 — remembered-dead below still benches it
                    logger.warning("vision.index_permanent_streak_cleanup_failed", exc_info=True)
                logger.warning(
                    "vision.indexing_image_remembered_dead image=%s status=%s streak=%s",
                    image_id,
                    status,
                    streak,
                )
                return True
            return False
    now = time.monotonic()
    _prune_local_failure_cache(_PERMANENT_FAILURE_STREAK_CLEARED_LOCAL, now)
    count, expiry = _PERMANENT_FAILURE_STREAKS_LOCAL.get(key, (0, 0.0))
    if expiry > now:
        # Same fixed window: keep the original expiry, do not slide it.
        count += 1
    else:
        count, expiry = 1, now + _PERMANENT_FAILURE_TTL_SECONDS
    if count >= _PERMANENT_FAILURE_STREAK:
        _PERMANENT_FAILURE_STREAKS_LOCAL.pop(key, None)
        logger.warning(
            "vision.indexing_image_remembered_dead image=%s status=%s streak=%s",
            image_id,
            status,
            count,
        )
        return True
    _PERMANENT_FAILURE_STREAKS_LOCAL[key] = (count, expiry)
    _prune_local_failure_cache(_PERMANENT_FAILURE_STREAKS_LOCAL, now)
    return False


async def _clear_permanent_failure_streaks(settings, model_version: str, entries) -> None:
    """A success proves the image loads: its failure streak is over.

    Without this, two 400s, a success, and one later 400 would bench a
    healthy image on a "streak" that was never consecutive. Clears both
    stores. When the Redis delete is not confirmed (Redis down or the
    delete failed), a local cleared-marker is left behind so the next
    failure deletes/ignores the orphaned pre-success counter instead of
    incrementing it — TTL expiry alone would still let one post-success
    failure complete a streak that was never consecutive.
    """
    entries = list(entries)
    if not entries:
        return
    keys = [
        _permanent_failure_key(settings, model_version, image_id, url) + ":streak"
        for image_id, url in entries
    ]
    for key in keys:
        _PERMANENT_FAILURE_STREAKS_LOCAL.pop(key, None)
    try:
        from app.core.redis import get_redis_or_none

        redis_client = get_redis_or_none()
    except Exception:  # noqa: BLE001
        redis_client = None
    redis_cleared = False
    if redis_client is not None:
        try:
            await redis_client.delete(*keys)
            redis_cleared = True
        except Exception:  # noqa: BLE001 — marker below neutralises the orphan
            logger.warning("vision.index_permanent_streak_clear_failed", exc_info=True)
    now = time.monotonic()
    if redis_cleared:
        for key in keys:
            _PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.pop(key, None)
    else:
        for key in keys:
            _PERMANENT_FAILURE_STREAK_CLEARED_LOCAL[key] = now + _PERMANENT_FAILURE_TTL_SECONDS
        _prune_local_failure_cache(_PERMANENT_FAILURE_STREAK_CLEARED_LOCAL, now)


async def _known_permanent_failures(settings, model_version: str, entries) -> set:
    entries = list(entries)
    if not entries:
        return set()
    keys = {
        _permanent_failure_key(settings, model_version, image_id, url): image_id
        for image_id, url in entries
    }
    known: set = set()
    try:
        from app.core.redis import get_redis_or_none

        redis_client = get_redis_or_none()
    except Exception:  # noqa: BLE001
        redis_client = None
    if redis_client is not None:
        try:
            values = await redis_client.mget(list(keys))
            known.update(keys[k] for k, v in zip(keys, values, strict=True) if v)
            # Fall through to the local union below: entries remembered
            # locally during a Redis outage must stay benched after Redis
            # recovers, not resurrect because Redis never saw them.
        except Exception:  # noqa: BLE001
            logger.warning("vision.index_permanent_lookup_failed", exc_info=True)
    now = time.monotonic()
    _prune_local_failure_cache(_PERMANENT_FAILURES_LOCAL, now)
    known.update(
        image_id for key, image_id in keys.items() if _PERMANENT_FAILURES_LOCAL.get(key, 0.0) > now
    )
    return known


def round_robin_order(tenant_ids: list, start: int = 0) -> list:
    """Rotate tenant order so no tenant is structurally first every pass."""
    if not tenant_ids:
        return []
    offset = start % len(tenant_ids)
    return tenant_ids[offset:] + tenant_ids[:offset]


if TYPE_CHECKING:
    from app.modules.ai.providers import MultimodalEmbeddingProvider

# The search_path the ADMIN connection must resolve bare names through —
# the application's path verbatim (migrations/search_path.py
# MIGRATION_SEARCH_PATH, fe2026120529/fe2026120802): commerce tables
# (products, product_images, product_embeddings) live in ``apparel``,
# owner-console objects in ``platform``, identity tables in ``public``,
# pgvector in ``extensions``. The app role carries this path as a role
# setting, but the admin (``postgres``) role does NOT — its own setting is
# ``"$user", public, extensions`` — so a bare ``FROM product_images`` on
# the admin connection dies with UndefinedTable (or, worse, silently reads
# a stale ``public`` copy if one ever exists). The sweep therefore sets
# the path on its admin connection before enumerating, exactly like the
# migration connection does; the SQL itself stays bare-named and no
# ``public`` copies are created.
ADMIN_SEARCH_PATH = "apparel, platform, public, extensions"

# Cross-tenant enumeration for the sweep: every tenant holding a sellable
# product image that lacks an embedding for the current model+version.
# Bare table names on purpose — resolution is the connection's
# search_path (see ADMIN_SEARCH_PATH), never a schema qualifier.
_TENANTS_MISSING_SQL = sa.text(
    """
    SELECT DISTINCT pi.tenant_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND NOT EXISTS (
          SELECT 1 FROM product_embeddings pe
          WHERE pe.product_image_id = pi.id
            AND pe.model = :model
            AND pe.model_version = :model_version
      )
    """
)


async def _apply_admin_search_path(conn) -> None:
    """Pin the admin connection to the application's search_path.

    ``set_config`` with the value as a bind parameter, not ``SET`` — SET
    is a utility statement and rejects ``$1`` placeholders (the same
    reason migrations/search_path.py and app.core.db.bind_tenant use
    set_config). Session-scoped (``is_local=false``): the enumeration
    runs outside a tenant transaction, and the connection is disposed
    with the throwaway admin engine right after, so nothing leaks into
    the app pool. Postgres silently skips schemas that do not exist yet,
    so this is safe on a fresh database too.
    """
    await conn.execute(
        sa.text("SELECT set_config('search_path', :path, false)"),
        {"path": ADMIN_SEARCH_PATH},
    )


async def _enumerate_tenants_missing_embeddings(
    admin_engine,
    *,
    sellable: list[str],
    model: str,
    model_version: str = MODEL_VERSION,
) -> list[uuid.UUID]:
    """Enumerate tenants with unindexed sellable images, cross-tenant.

    Runs on the ADMIN connection (RLS would hide every row from an
    unbound app-role session) with the search_path pinned FIRST — before
    any bare-named table is touched.
    """
    async with admin_engine.connect() as conn:
        await _apply_admin_search_path(conn)
        return (
            (
                await conn.execute(
                    _TENANTS_MISSING_SQL,
                    {
                        "sellable": sellable,
                        "model": model,
                        "model_version": model_version,
                    },
                )
            )
            .scalars()
            .all()
        )


_IMAGES_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
    ORDER BY pi.id
    """
)

_IMAGES_LIMIT_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND (CAST(:after_id AS uuid) IS NULL OR pi.id > CAST(:after_id AS uuid))
    ORDER BY pi.id
    LIMIT :row_limit
    """
)

# Reconciliation variant: ONLY images lacking an embedding for the CURRENT
# model+version. A model change empties the matching set (new model_version
# matches nothing) and the sweep re-indexes the whole catalog by itself —
# the same lever a manual full re-index used to pull.
_IMAGES_MISSING_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND NOT EXISTS (
          SELECT 1 FROM product_embeddings pe
          WHERE pe.product_image_id = pi.id
            AND pe.model = :model
            AND pe.model_version = :model_version
      )
    ORDER BY pi.id
    """
)

_IMAGES_MISSING_LIMIT_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND NOT EXISTS (
          SELECT 1 FROM product_embeddings pe
          WHERE pe.product_image_id = pi.id
            AND pe.model = :model
            AND pe.model_version = :model_version
      )
      AND (CAST(:after_id AS uuid) IS NULL OR pi.id > CAST(:after_id AS uuid))
    ORDER BY pi.id
    LIMIT :row_limit
    """
)


def _empty_index_stats() -> dict:
    """The stats contract every caller (sweep, script, tests) indexes into."""
    return {
        "indexed": 0,
        "batches": 0,
        "deferred": 0,
        "permanent_failed": 0,
        "skipped_permanent": 0,
        "failed_image_ids": [],
        "estimated_tokens_reserved": 0,
        "rate_limited": False,
        "circuit_open": False,
        "provider_blocked": False,
    }


async def index_product_images(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    batch_size: int | None = None,
    model_version: str = MODEL_VERSION,
    only_missing: bool = False,
    limit: int | None = None,
    exclude_image_ids=None,
    commit_each_batch: bool = False,
    skip_permanent_failures: bool = False,
    deadline: float | None = None,
    _provider: MultimodalEmbeddingProvider | None = None,
    _client=None,
    _limiter: VisionTokenBucket | None = None,
    _circuit: VisionIndexCircuit | None = None,
    _sleep=asyncio.sleep,
    _clock=time.monotonic,
    _jitter=random.random,
) -> dict:
    """Embed approved product images and upsert their vectors, paced.

    Idempotent: a second run over unchanged images rewrites the same rows
    (ON CONFLICT on image+model+version). Each item carries the image plus
    its alt text when present — the same image+caption shape the retrieval
    query embeds, so both sides land in one vector space.

    Pacing contract (2026-12-12 Jina 429 incident): every provider attempt
    first reserves ``estimated_tokens_per_image * items`` from the shared
    token bucket; transient failures (429/5xx/timeout/circuit) retry the
    SAME batch with capped backoff + jitter and then defer — they never
    fan out per image. Only permanent per-item failures (dead URL) isolate
    to single images, and those are remembered. With
    ``commit_each_batch`` each successful batch commits immediately (and
    the tenant GUC is re-bound), so a later deferral cannot roll back
    partial success — the exact failure that kept processed at zero.
    """
    settings = get_settings()
    if _provider is None and (
        not settings.ai_embedding_vision_base_url or not settings.ai_embedding_vision_api_key
    ):
        # Unconfigured provider: do not burn the sweep budget reserving
        # tokens tenant by tenant for calls that can never succeed. An
        # injected provider is the caller's own transport (tests/manual),
        # so missing settings credentials must not block it. Return the
        # stats contract with provider_blocked set — the sweep stops the
        # pass on it — never a bare int callers cannot index.
        logger.warning("vision.indexing_sweep_unconfigured")
        stats = _empty_index_stats()
        stats["provider_blocked"] = True
        return stats
    statuses = sorted(sellable_product_statuses())
    if batch_size is None:
        batch_size = int(settings.ai_embedding_vision_index_batch_size)
    batch_size = max(int(batch_size), 1)
    per_image_tokens = max(int(settings.ai_embedding_vision_index_estimated_tokens_per_image), 1)
    tokens_per_minute = max(int(settings.ai_embedding_vision_index_tokens_per_minute), 1)
    # A batch whose estimate exceeds the whole minute budget is exactly the
    # 429 burst being fixed; chunk down to what the budget can pace.
    batch_size = max(1, min(batch_size, tokens_per_minute // per_image_tokens or 1))
    max_attempts = max(int(settings.ai_embedding_vision_index_max_attempts), 1)
    if _provider is not None and _limiter is None and _circuit is None:
        # Injected provider (tests/manual): fresh process-local pacing, never
        # the shared production limiter/circuit — shared state made tests
        # sleep real refill waits and leak circuit state across tests.
        limiter = VisionTokenBucket(
            tokens_per_minute=tokens_per_minute,
            capacity_tokens=per_image_tokens * batch_size,
        )
        circuit = VisionIndexCircuit(
            cooldown_seconds=settings.ai_embedding_vision_index_circuit_cooldown_seconds
        )
    else:
        limiter = _limiter or _shared_limiter(settings, batch_size)
        circuit = _circuit or _shared_circuit(settings)

    # Bound the row scan when a limit is set. With permanent-failure
    # skipping, page past known-dead/excluded rows at the head: a single
    # bounded-multiple fetch starved the tenant forever once more than
    # fetch_limit dead rows sorted first (every pass fetched the same
    # dead head, indexed nothing, and images behind it never reached
    # the provider). Paging is bounded too — at most _MAX_FETCH_PAGES
    # pages of fetch_limit — so a huge dead backlog cannot turn one
    # pass into a whole-catalog scan.
    fetch_limit = None
    if limit is not None:
        fetch_limit = max(int(limit), 0)
        if skip_permanent_failures and fetch_limit:
            fetch_limit = min(fetch_limit * 10, fetch_limit + 100)
    params: dict = {"tenant_id": str(tenant_id), "sellable": statuses}
    if only_missing:
        params.update(model=settings.ai_embedding_vision_model, model_version=model_version)
    excluded = {str(i) for i in (exclude_image_ids or ())}
    skipped_permanent = 0

    async def _fetch_page(after_id) -> list:
        if fetch_limit is None:
            sql = _IMAGES_MISSING_SQL if only_missing else _IMAGES_SQL
            return (await session.execute(sql, params)).all()
        sql = _IMAGES_MISSING_LIMIT_SQL if only_missing else _IMAGES_LIMIT_SQL
        page_params = {
            **params,
            "row_limit": fetch_limit,
            "after_id": str(after_id) if after_id is not None else None,
        }
        return (await session.execute(sql, page_params)).all()

    rows: list = []
    after_id = None
    for _page in range(_MAX_FETCH_PAGES):
        if deadline is not None and _clock() >= deadline:
            break
        page = await _fetch_page(after_id)
        raw_len = len(page)
        if not raw_len:
            break
        # Keyset cursor on the last RAW row: OFFSET would rescan the
        # dead head on every page.
        after_id = page[-1].image_id
        if excluded:
            page = [row for row in page if str(row.image_id) not in excluded]
        if skip_permanent_failures and page:
            known = await _known_permanent_failures(
                settings, model_version, [(row.image_id, row.url) for row in page]
            )
            if known:
                known_ids = {str(i) for i in known}
                skipped_permanent += sum(1 for row in page if str(row.image_id) in known_ids)
                page = [row for row in page if str(row.image_id) not in known_ids]
        rows.extend(page)
        # Stop when the batch is full, when there is no limit to fill,
        # or when a short raw page says the backlog is exhausted.
        if limit is None or len(rows) >= max(int(limit), 0):
            break
        if fetch_limit is None or raw_len < fetch_limit:
            break
    if limit is not None:
        rows = rows[: max(int(limit), 0)]

    stats = _empty_index_stats()
    stats["skipped_permanent"] = skipped_permanent
    if not rows:
        return stats

    async def _embed_once(subset: list[MultimodalContent]) -> list[list[float]]:
        if _provider is not None:
            return await _provider.embed(
                base_url=settings.ai_embedding_vision_base_url,
                api_key=settings.ai_embedding_vision_api_key,
                model=settings.ai_embedding_vision_model,
                contents=subset,
                expected_dimensions=settings.ai_embedding_vision_dimensions,
                _client=_client,
            )
        # Governed default (see retrieval): budget, egress, breaker, record.
        from app.modules.ai.gateway import AIGateway

        return await AIGateway().embed_vision(session, tenant_id, contents=subset, _client=_client)

    async def _embed_paced(subset: list[MultimodalContent]) -> list[list[float]]:
        """One batch through bucket + circuit + bounded transient retry."""
        last_exc: BaseException | None = None
        for attempt in range(1, max_attempts + 1):
            circuit.before_call()
            cost = per_image_tokens * len(subset)
            await limiter.acquire(cost, deadline=deadline)
            stats["estimated_tokens_reserved"] += cost
            try:
                vectors = await _embed_once(subset)
            except Exception as exc:  # noqa: BLE001 — classified below
                if not is_transient_provider_error(exc):
                    raise
                last_exc = exc
                if provider_status(exc) == 429:
                    stats["rate_limited"] = True
                details = getattr(exc, "details", None) or {}
                retry_after = details.get("retry_after_seconds")
                circuit.record_failure(retry_after_seconds=retry_after)
                if attempt >= max_attempts or circuit.is_open:
                    break
                wait = backoff_seconds(attempt, retry_after_seconds=retry_after, jitter=_jitter())
                if deadline is not None and _clock() + wait > deadline:
                    break
                logger.warning(
                    "vision.indexing_transient_retry attempt=%s wait_seconds=%.1f (%s)",
                    attempt,
                    wait,
                    str(exc)[:120],
                )
                await _sleep(wait)
            else:
                circuit.record_success()
                return vectors
        stats["circuit_open"] = circuit.is_open
        raise VisionIndexDeferred(f"provider unavailable after {max_attempts} attempts: {last_exc}")

    cursor = 0
    while cursor < len(rows):
        chunk = rows[cursor : cursor + batch_size]
        contents = []
        for row in chunk:
            image_url = get_storage().resolve_product_image_url(row.url, tenant_id=tenant_id)
            if row.alt:
                contents.append(MultimodalContent(image=image_url, text=row.alt))
            else:
                contents.append(MultimodalContent(image=image_url))
        try:
            vectors = await _embed_paced(contents)
            embedded = list(zip(chunk, vectors, strict=True))
            await _clear_permanent_failure_streaks(
                settings, model_version, [(row.image_id, row.url) for row in chunk]
            )
        except VisionIndexDeferred as exc:
            stats["deferred"] = len(rows) - cursor
            stats["circuit_open"] = circuit.is_open
            logger.warning(
                "vision.indexing_deferred tenant=%s indexed=%s deferred=%s (%s)",
                tenant_id,
                stats["indexed"],
                stats["deferred"],
                exc.reason,
            )
            break
        except ExternalProviderError as exc:
            if not is_permanent_item_error(exc) or len(contents) == 1:
                if is_permanent_item_error(exc):
                    # Single dead image: record it, cost only itself.
                    stats["permanent_failed"] += 1
                    stats["failed_image_ids"].append(str(chunk[0].image_id))
                    if await _record_permanent_failure(
                        settings,
                        model_version,
                        chunk[0].image_id,
                        chunk[0].url,
                        provider_status(exc),
                    ):
                        await _remember_permanent_failures(
                            settings, model_version, [(chunk[0].image_id, chunk[0].url)]
                        )
                    cursor += 1
                    continue
                # Auth/config/other permanent batch failure: singles cannot
                # fix it and would only multiply consumption. Defer the
                # rest of this tenant and surface it loudly.
                stats["deferred"] = len(rows) - cursor
                stats["provider_blocked"] = True
                logger.warning(
                    "vision.indexing_permanent_batch_failure tenant=%s (%s)",
                    tenant_id,
                    str(exc)[:160],
                )
                break
            # One dead image URL used to fail the WHOLE chunk. Isolate per
            # image — but only for permanent item failures, never for 429.
            embedded = []
            remembered: list[tuple] = []
            processed_in_chunk = 0
            deferred_rest = False
            for row, content in zip(chunk, contents, strict=True):
                try:
                    (vector,) = await _embed_paced([content])
                    embedded.append((row, vector))
                    processed_in_chunk += 1
                    await _clear_permanent_failure_streaks(
                        settings, model_version, [(row.image_id, row.url)]
                    )
                except VisionIndexDeferred:
                    deferred_rest = True
                    break
                except ExternalProviderError as item_exc:
                    if is_permanent_item_error(item_exc):
                        processed_in_chunk += 1
                        stats["permanent_failed"] += 1
                        stats["failed_image_ids"].append(str(row.image_id))
                        if await _record_permanent_failure(
                            settings,
                            model_version,
                            row.image_id,
                            row.url,
                            provider_status(item_exc),
                        ):
                            remembered.append((row.image_id, row.url))
                        logger.warning(
                            "vision.indexing_image_unreachable image=%s product=%s (%s)",
                            row.image_id,
                            row.product_id,
                            str(item_exc)[:120],
                        )
                    else:
                        deferred_rest = True
                        break
            if remembered:
                await _remember_permanent_failures(settings, model_version, remembered)
            if deferred_rest and not embedded:
                stats["deferred"] = len(rows) - cursor - processed_in_chunk
                stats["circuit_open"] = circuit.is_open
                break
            # Persist what isolated successfully, then stop if deferred.
            for row, vector in embedded:
                await _upsert_embedding(session, tenant_id, row, vector, settings, model_version)
                stats["indexed"] += 1
            stats["batches"] += 1
            await session.flush()
            if commit_each_batch:
                await session.commit()
                await _rebind_tenant(session, tenant_id)
            cursor += len(chunk)
            if deferred_rest:
                stats["deferred"] = len(rows) - cursor + (len(chunk) - processed_in_chunk)
                stats["circuit_open"] = circuit.is_open
                break
            continue
        for row, vector in embedded:
            await _upsert_embedding(session, tenant_id, row, vector, settings, model_version)
            stats["indexed"] += 1
        stats["batches"] += 1
        await session.flush()
        if commit_each_batch:
            await session.commit()
            await _rebind_tenant(session, tenant_id)
        cursor += len(chunk)
    if not commit_each_batch:
        await session.flush()
    return stats


async def _rebind_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Re-bind the RLS tenant GUC after a mid-run commit ended its txn."""
    from app.core.db import bind_tenant

    await bind_tenant(session, tenant_id)


async def _upsert_embedding(session, tenant_id, row, vector, settings, model_version) -> None:
    content_kind = "image+text" if row.alt else "image"
    stmt = (
        pg_insert(ProductEmbedding)
        .values(
            tenant_id=tenant_id,
            product_image_id=row.image_id,
            product_id=row.product_id,
            vector=vector,
            model=settings.ai_embedding_vision_model,
            model_version=model_version,
            content_kind=content_kind,
        )
        .on_conflict_do_update(
            index_elements=["product_image_id", "model", "model_version"],
            set_={"vector": vector, "content_kind": content_kind},
        )
    )
    await session.execute(stmt)


async def sweep_unindexed_product_images(
    *,
    batch_size: int | None = None,
    max_duration_seconds: float | None = None,
    _clock=time.monotonic,
    _limiter: VisionTokenBucket | None = None,
    _circuit: VisionIndexCircuit | None = None,
) -> int:
    """Keep catalog embeddings current: paced, fair, partial-success-safe.

    Enumerates every tenant holding sellable images that lack an embedding
    for the CURRENT model, then works ROUND-ROBIN — one small batch per
    tenant per round, rotating the starting tenant each pass — inside a
    bounded time budget, committing per batch. A rate-limited provider
    defers the remainder to the next pass instead of failing every tenant
    and rolling back the batches that already landed. Idempotent by
    construction: only-missing selection plus the UNIQUE upsert.
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.db import SessionLocal, bind_tenant

    settings = get_settings()
    statuses = sorted(sellable_product_statuses())
    if batch_size is None:
        batch_size = int(settings.ai_embedding_vision_index_batch_size)
    batch_size = max(int(batch_size), 1)
    if max_duration_seconds is None:
        max_duration_seconds = float(settings.ai_embedding_vision_index_sweep_max_seconds)
    deadline = _clock() + max(float(max_duration_seconds), 0.0)
    indexed_total = 0

    # The enumeration is CROSS-TENANT by definition, and product_images is a
    # tenant-scoped RLS table: an unbound app-role session sees zero rows.
    # Catalog enumeration therefore rides the ADMIN connection (the same role
    # the migration itself runs under); per-tenant indexing stays on the app
    # role with the GUC bound. The admin role does not carry the app's
    # search_path, so _enumerate_tenants_missing_embeddings pins it
    # (ADMIN_SEARCH_PATH) before the bare-named catalog tables are read.
    admin_engine = create_async_engine(settings.database_url_admin)
    try:
        tenant_ids = await _enumerate_tenants_missing_embeddings(
            admin_engine,
            sellable=statuses,
            model=settings.ai_embedding_vision_model,
            model_version=MODEL_VERSION,
        )
    finally:
        await admin_engine.dispose()

    # Rotate the starting tenant by pass so the first tenant in storage
    # order does not structurally consume the whole budget every time.
    tenant_ids = round_robin_order(tenant_ids, int(time.time() // 300))
    excluded_by_tenant: dict[uuid.UUID, set[str]] = {t: set() for t in tenant_ids}
    active = list(tenant_ids)
    while active and _clock() < deadline:
        progressed = False
        for tenant_id in list(active):
            if _clock() >= deadline:
                break
            try:
                async with SessionLocal() as session:
                    await bind_tenant(session, tenant_id)
                    stats = await index_product_images(
                        session,
                        tenant_id,
                        batch_size=batch_size,
                        only_missing=True,
                        limit=batch_size,
                        exclude_image_ids=excluded_by_tenant[tenant_id],
                        commit_each_batch=True,
                        skip_permanent_failures=True,
                        deadline=deadline,
                        _limiter=_limiter,
                        _circuit=_circuit,
                    )
                    await session.commit()
            except Exception:  # noqa: BLE001 — one tenant must not stop the rest
                logger.warning("vision.indexing_sweep_failed tenant=%s", tenant_id, exc_info=True)
                active.remove(tenant_id)
                continue
            indexed_total += stats["indexed"]
            excluded_by_tenant[tenant_id].update(stats["failed_image_ids"])
            if stats["indexed"] or stats["permanent_failed"]:
                progressed = True
            if stats["circuit_open"] or stats.get("provider_blocked"):
                # Provider is refusing everyone (429 circuit, auth/config);
                # stop the pass cleanly instead of walking every tenant
                # into the same failure and burning the sweep budget.
                logger.warning("vision.indexing_sweep_circuit_open indexed=%s", indexed_total)
                return indexed_total
            if stats["deferred"] or (not stats["indexed"] and not stats["permanent_failed"]):
                # Deferred (rate/token budget) or nothing left this pass:
                # this tenant waits for the next round/pass, others proceed.
                if stats["deferred"] and not stats["indexed"]:
                    active.remove(tenant_id)
                elif not stats["indexed"] and not stats["permanent_failed"]:
                    active.remove(tenant_id)
        if not progressed:
            break
    return indexed_total
