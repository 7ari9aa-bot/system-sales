"""Vision indexer pacing: Jina 429 incident regression tests.

Production 2026-12-12: 218k-221k tokens/min against a 100k/min limit,
processed zero. These pin the fix: token-bucket pacing under the limit,
no per-image fan-out on 429, backoff+jitter with Retry-After, circuit
deferral, partial success surviving a later 429, permanent dead images
isolated once and remembered, and tenant round-robin order.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.core.errors import ExternalProviderError
from app.modules.ai.agents.customer.vision.indexer import (
    VisionIndexCircuit,
    VisionIndexDeferred,
    VisionTokenBucket,
    backoff_seconds,
    index_product_images,
    is_permanent_item_error,
    is_transient_provider_error,
    round_robin_order,
)
from app.modules.ai.models import ProductEmbedding
from app.modules.catalog.models import Product, ProductImage


class _FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _bucket(clock: _FakeClock) -> VisionTokenBucket:
    # Production defaults: 80k/min budget, batch of 2 at 16,384 est/image.
    return VisionTokenBucket(
        tokens_per_minute=80_000,
        capacity_tokens=32_768,
        clock=clock,
        sleep=clock.sleep,
    )


@pytest.mark.asyncio
async def test_token_bucket_paces_batches_under_provider_limit() -> None:
    clock = _FakeClock()
    bucket = _bucket(clock)
    # First batch is immediate (one-batch capacity, no minute burst).
    assert await bucket.acquire(32_768) == 0.0
    # Second batch waits for refill: 32768 / (80000/60) = 24.576s.
    waited = await bucket.acquire(32_768)
    assert waited == pytest.approx(24.576, abs=0.01)
    # Sustained estimate never exceeds the 80k/min budget, which leaves
    # 20k/min headroom under the provider's 100k/min key limit.
    assert 32_768 / waited * 60 == pytest.approx(80_000, rel=0.01)


@pytest.mark.asyncio
async def test_token_bucket_defers_past_deadline_instead_of_waiting() -> None:
    clock = _FakeClock()
    bucket = _bucket(clock)
    await bucket.acquire(32_768)
    with pytest.raises(VisionIndexDeferred):
        await bucket.acquire(32_768, deadline=clock.now + 5.0)
    assert clock.sleeps == []  # deferred, never slept past the budget


def test_backoff_is_capped_jittered_and_respects_retry_after() -> None:
    assert backoff_seconds(1, jitter=0.0) == 5.0
    assert backoff_seconds(2, jitter=0.0) == 10.0
    assert backoff_seconds(10, jitter=0.0) == 60.0
    assert backoff_seconds(1, jitter=1.0) == pytest.approx(6.25)
    assert backoff_seconds(1, retry_after_seconds=45.0) == 45.0


def test_error_classification_never_isolates_rate_limits() -> None:
    rate_limited = ExternalProviderError(
        "vision embedding failed with HTTP 429: token rate limit",
        details={"status_code": 429, "retry_after_seconds": 30.0},
    )
    dead_url = ExternalProviderError(
        "vision embedding failed with HTTP 400: Failed to download images: 404",
        details={"status_code": 400},
    )
    bad_key = ExternalProviderError(
        "vision embedding failed with HTTP 401: Invalid API key",
        details={"status_code": 401},
    )
    assert is_transient_provider_error(rate_limited)
    assert not is_permanent_item_error(rate_limited)
    assert is_permanent_item_error(dead_url)
    assert not is_transient_provider_error(dead_url)
    # Auth failure: neither retryable-transient nor per-item isolatable.
    assert not is_transient_provider_error(bad_key)
    assert not is_permanent_item_error(bad_key)


def test_circuit_opens_after_repeated_transient_failures() -> None:
    clock = _FakeClock()
    circuit = VisionIndexCircuit(failure_threshold=3, cooldown_seconds=60.0, clock=clock)
    for _ in range(3):
        circuit.record_failure()
    assert circuit.is_open
    with pytest.raises(VisionIndexDeferred):
        circuit.before_call()
    clock.now += 61.0
    circuit.before_call()  # half-open probe admitted after cooldown
    circuit.record_success()
    assert not circuit.is_open


def test_round_robin_rotates_starting_tenant() -> None:
    tenants = ["a", "b", "c"]
    assert round_robin_order(tenants, 0) == ["a", "b", "c"]
    assert round_robin_order(tenants, 1) == ["b", "c", "a"]
    assert round_robin_order([], 3) == []


async def _seed_images(db, tenant_id, count: int) -> None:
    product = Product(
        tenant_id=tenant_id,
        title="Paced",
        slug=f"paced-{uuid.uuid4().hex[:8]}",
        status="active",
    )
    db.add(product)
    await db.flush()
    for i in range(count):
        db.add(
            ProductImage(
                tenant_id=tenant_id,
                product_id=product.id,
                url=f"https://cdn.test/paced-{i}.png",
            )
        )
    await db.flush()


async def _embedding_count(db, tenant_id) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(ProductEmbedding)
            .where(ProductEmbedding.tenant_id == tenant_id)
        )
    ).scalar_one()


@pytest.mark.asyncio
async def test_429_defers_without_per_image_fanout_and_keeps_partial_success(
    db, tenant_ctx
) -> None:
    """First batch lands, second 429s: no singles, partial success kept."""
    tenant_id = tenant_ctx.tenant_id
    await _seed_images(db, tenant_id, 4)
    clock = _FakeClock()
    calls: list[int] = []

    class _SecondBatchRateLimited:
        async def embed(self, *, contents, **kwargs):
            calls.append(len(contents))
            if len(calls) == 1:
                return [[0.0] * 768 for _ in contents]
            raise ExternalProviderError(
                "vision embedding failed with HTTP 429: token rate limit exceeded",
                details={"status_code": 429, "retry_after_seconds": 30.0},
            )

    stats = await index_product_images(
        db,
        tenant_id,
        batch_size=2,
        _provider=_SecondBatchRateLimited(),
        _limiter=_bucket(clock),
        _circuit=VisionIndexCircuit(clock=clock),
        _sleep=clock.sleep,
        _clock=clock,
        _jitter=lambda: 0.0,
    )
    assert stats["indexed"] == 2
    assert stats["deferred"] == 2
    assert stats["rate_limited"] is True
    assert await _embedding_count(db, tenant_id) == 2
    # Batch attempts only (1 success + bounded retries) — never singles.
    assert calls and all(size == 2 for size in calls)
    assert len(calls) <= 4
    # Retry-After was honoured before retrying.
    assert clock.sleeps and max(clock.sleeps) >= 30.0


@pytest.mark.asyncio
async def test_transient_failure_recovers_within_attempt_budget(db, tenant_ctx) -> None:
    tenant_id = tenant_ctx.tenant_id
    await _seed_images(db, tenant_id, 2)
    clock = _FakeClock()
    attempts = 0

    class _FlakyOnce:
        async def embed(self, *, contents, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ExternalProviderError(
                    "vision embedding failed with HTTP 503: unavailable",
                    details={"status_code": 503},
                )
            return [[0.0] * 768 for _ in contents]

    stats = await index_product_images(
        db,
        tenant_id,
        batch_size=2,
        _provider=_FlakyOnce(),
        _limiter=_bucket(clock),
        _circuit=VisionIndexCircuit(clock=clock),
        _sleep=clock.sleep,
        _clock=clock,
        _jitter=lambda: 0.0,
    )
    assert stats["indexed"] == 2
    assert stats["deferred"] == 0
    assert attempts == 2


def test_unclassified_and_malformed_errors_are_not_transient() -> None:
    # No status and no transport marker: never assumed to be a 429.
    assert not is_transient_provider_error(ExternalProviderError("boom"))
    assert not is_transient_provider_error(
        ExternalProviderError("malformed", details={"transient": False})
    )
    assert is_transient_provider_error(
        ExternalProviderError("transport", details={"transient": True})
    )


def test_retry_after_is_capped() -> None:
    assert backoff_seconds(1, retry_after_seconds=86_400.0, jitter=0.0) == 300.0
    clock = _FakeClock()
    circuit = VisionIndexCircuit(failure_threshold=1, cooldown_seconds=60.0, clock=clock)
    circuit.record_failure(retry_after_seconds=86_400.0)
    assert circuit.is_open
    clock.now += 301.0
    assert not circuit.is_open


@pytest.mark.asyncio
async def test_unconfigured_provider_returns_stats_contract_not_int(monkeypatch) -> None:
    """No credentials + no injected provider: provider_blocked stats dict.

    Regression: the unconfigured gate returned a bare ``0`` (callers index
    ``stats["indexed"]``) and also blocked injected providers, which broke
    every scripted-provider indexer test in CI where no key is configured.
    The session is never touched on this path.
    """
    from types import SimpleNamespace

    from app.modules.ai.agents.customer.vision import indexer

    monkeypatch.setattr(
        indexer,
        "get_settings",
        lambda: SimpleNamespace(
            ai_embedding_vision_base_url="https://vision.test",
            ai_embedding_vision_api_key="",
        ),
    )
    stats = await index_product_images(None, uuid.uuid4())
    assert stats["indexed"] == 0
    assert stats["batches"] == 0
    assert stats["provider_blocked"] is True
    assert stats["failed_image_ids"] == []


async def test_permanent_400_remembered_only_after_streak(monkeypatch):
    """Prod 2026-12-12..16: one unloadable image 400'd every 5-min sweep
    for days (680 errors/7d, processed=0) because 400 was never remembered.
    A 400/422 now benches the image only after 3 consecutive isolated
    failures; 404 still remembers on the first failure."""
    from types import SimpleNamespace

    from app.modules.ai.agents.customer.vision import indexer

    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: None, raising=False)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    settings = SimpleNamespace(
        ai_embedding_vision_base_url="https://api.jina.ai/v1",
        ai_embedding_vision_provider="jina",
        ai_embedding_vision_model="jina-clip-v2",
    )
    image_id = uuid.uuid4()
    url = "https://example.test/dead.png"
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    # A different image starts its own streak; 404 remembers immediately.
    other = uuid.uuid4()
    assert not await indexer._record_permanent_failure(settings, "1", other, url, 422)
    assert await indexer._record_permanent_failure(settings, "1", other, url, 404)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()


def _streak_settings():
    from types import SimpleNamespace

    return SimpleNamespace(
        ai_embedding_vision_base_url="https://api.jina.ai/v1",
        ai_embedding_vision_provider="jina",
        ai_embedding_vision_model="jina-clip-v2",
    )


async def test_streak_success_clears_counter_and_window_never_slides(monkeypatch):
    """Two 400s, a success, one 400 must NOT bench the image (the streak
    was never consecutive), and the local window expiry is fixed at the
    first failure instead of sliding on every failure."""
    from app.modules.ai.agents.customer.vision import indexer

    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: None, raising=False)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    settings = _streak_settings()
    image_id, url = uuid.uuid4(), "https://example.test/flaky.png"
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    (key, (_count, first_expiry)) = next(iter(indexer._PERMANENT_FAILURE_STREAKS_LOCAL.items()))
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert indexer._PERMANENT_FAILURE_STREAKS_LOCAL[key] == (2, first_expiry)  # no slide
    await indexer._clear_permanent_failure_streaks(settings, "1", [(image_id, url)])
    assert indexer._PERMANENT_FAILURE_STREAKS_LOCAL == {}
    # One failure after the success starts a fresh streak at 1.
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert next(iter(indexer._PERMANENT_FAILURE_STREAKS_LOCAL.values()))[0] == 1
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()


async def test_streak_redis_ttl_set_once_and_partial_failure_falls_back(monkeypatch):
    """Redis: EXPIRE only when the window opens (streak==1). INCR landing
    without EXPIRE deletes the would-be-immortal key and the local streak
    takes over instead of double-counting."""
    from app.modules.ai.agents.customer.vision import indexer

    settings = _streak_settings()
    image_id, url = uuid.uuid4(), "https://example.test/dead.png"

    class FakeRedis:
        def __init__(self, fail_expire=False):
            self.store = {}
            self.expire_calls = []
            self.fail_expire = fail_expire

        async def incr(self, key):
            self.store[key] = self.store.get(key, 0) + 1
            return self.store[key]

        async def ttl(self, key):
            return 86_400 if key in self.store else -2

        async def expire(self, key, ttl):
            self.expire_calls.append((key, ttl))
            if self.fail_expire:
                raise RuntimeError("redis down mid-streak")

        async def delete(self, *keys):
            for key in keys:
                self.store.pop(key, None)

    redis = FakeRedis()
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: redis, raising=False)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert len(redis.expire_calls) == 1  # window fixed, never refreshed
    assert await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert redis.store == {}  # streak key cleaned on remember

    broken = FakeRedis(fail_expire=True)
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: broken, raising=False)
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert broken.store == {}  # immortal key deleted
    assert next(iter(indexer._PERMANENT_FAILURE_STREAKS_LOCAL.values()))[0] == 1
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()


def test_local_failure_cache_eviction(monkeypatch):
    """Expired entries go first; beyond the cap the soonest-expiring go."""
    from app.modules.ai.agents.customer.vision import indexer

    monkeypatch.setattr(indexer, "_LOCAL_FAILURE_CACHE_MAX", 3)
    cache = {
        "expired": (1, 10.0),
        "a": (1, 100.0),
        "b": (2, 90.0),
        "c": (1, 110.0),
        "d": (1, 120.0),
    }
    indexer._prune_local_failure_cache(cache, now=50.0)
    assert "expired" not in cache and len(cache) == 3
    # Soonest-expiring (b@90) is the eviction victim among live entries.
    assert set(cache) == {"a", "c", "d"}


async def test_streak_immortal_redis_key_ttl_is_repaired(monkeypatch):
    """INCR landed, EXPIRE and cleanup DELETE both failed earlier: the
    key has no TTL. The next failure must repair the TTL instead of
    counting across an unbounded window forever."""
    from app.modules.ai.agents.customer.vision import indexer

    settings = _streak_settings()
    image_id, url = uuid.uuid4(), "https://example.test/dead.png"
    key = indexer._permanent_failure_key(settings, "1", image_id, url) + ":streak"

    class ImmortalRedis:
        def __init__(self):
            self.store = {key: 1}  # pre-existing counter, no TTL
            self.expire_calls = []

        async def incr(self, k):
            self.store[k] = self.store.get(k, 0) + 1
            return self.store[k]

        async def ttl(self, k):
            return -1 if k in self.store and not self.expire_calls else 86_400

        async def expire(self, k, ttl):
            self.expire_calls.append((k, ttl))

        async def delete(self, *keys):
            for k in keys:
                self.store.pop(k, None)

    redis = ImmortalRedis()
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: redis, raising=False)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    indexer._PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.clear()
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert redis.expire_calls == [(key, indexer._PERMANENT_FAILURE_TTL_SECONDS)]


async def test_streak_clear_failure_orphan_never_counts_after_success(monkeypatch):
    """Two 400s, a success whose Redis delete fails, one more 400 must
    NOT bench the image: the orphaned pre-success counter is deleted or
    ignored, never incremented to the streak threshold."""
    from app.modules.ai.agents.customer.vision import indexer

    settings = _streak_settings()
    image_id, url = uuid.uuid4(), "https://example.test/flaky.png"

    class FlakyDeleteRedis:
        def __init__(self):
            self.store = {}
            self.fail_delete = False

        async def incr(self, k):
            self.store[k] = self.store.get(k, 0) + 1
            return self.store[k]

        async def ttl(self, k):
            return 86_400 if k in self.store else -2

        async def expire(self, k, ttl):
            pass

        async def delete(self, *keys):
            if self.fail_delete:
                raise RuntimeError("redis down on clear")
            for k in keys:
                self.store.pop(k, None)

    redis = FlakyDeleteRedis()
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: redis, raising=False)
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    indexer._PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.clear()
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    redis.fail_delete = True
    await indexer._clear_permanent_failure_streaks(settings, "1", [(image_id, url)])
    # Delete still failing: the post-success failure counts locally from
    # 1, it does not increment the orphaned Redis counter to 3.
    assert not await indexer._record_permanent_failure(settings, "1", image_id, url, 400)
    assert list(redis.store.values()) == [2]  # orphan untouched
    assert next(iter(indexer._PERMANENT_FAILURE_STREAKS_LOCAL.values()))[0] == 1
    indexer._PERMANENT_FAILURE_STREAKS_LOCAL.clear()
    indexer._PERMANENT_FAILURE_STREAK_CLEARED_LOCAL.clear()


async def test_remembered_dead_survives_redis_outage(monkeypatch):
    """Remembering populates the local union even when Redis succeeds,
    so a later Redis outage does not resurrect the dead image."""
    from app.modules.ai.agents.customer.vision import indexer

    settings = _streak_settings()
    image_id, url = uuid.uuid4(), "https://example.test/dead.png"

    class PipeRedis:
        def __init__(self):
            self.store = {}

        def pipeline(self):
            outer = self

            class _Pipe:
                def set(self, k, v, ex=None):
                    outer.store[k] = v

                async def execute(self):
                    return [True]

            return _Pipe()

        async def mget(self, keys):
            return [self.store.get(k) for k in keys]

    redis = PipeRedis()
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: redis, raising=False)
    indexer._PERMANENT_FAILURES_LOCAL.clear()
    await indexer._remember_permanent_failures(settings, "1", [(image_id, url)])
    # Redis now down: the local union still benches the image.
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: None, raising=False)
    known = await indexer._known_permanent_failures(settings, "1", [(image_id, url)])
    assert known == {image_id}
    indexer._PERMANENT_FAILURES_LOCAL.clear()


async def test_index_pages_past_known_dead_head(monkeypatch):
    """More known-dead rows than one fetch window sorting first must not
    starve the tenant: the pass pages past the dead head (bounded) and
    indexes the live images behind it."""
    from types import SimpleNamespace

    from app.modules.ai.agents.customer.vision import indexer

    settings = SimpleNamespace(
        ai_embedding_vision_base_url="https://vision.test",
        ai_embedding_vision_api_key="k",
        ai_embedding_vision_provider="jina",
        ai_embedding_vision_model="jina-clip-v2",
        ai_embedding_vision_dimensions=768,
        ai_embedding_vision_index_batch_size=2,
        ai_embedding_vision_index_estimated_tokens_per_image=16_384,
        ai_embedding_vision_index_tokens_per_minute=80_000,
        ai_embedding_vision_index_max_attempts=3,
        ai_embedding_vision_index_circuit_cooldown_seconds=60.0,
    )
    monkeypatch.setattr(indexer, "get_settings", lambda: settings)
    monkeypatch.setattr(indexer, "sellable_product_statuses", lambda: {"active"})
    monkeypatch.setattr(
        indexer,
        "get_storage",
        lambda: SimpleNamespace(resolve_product_image_url=lambda url, tenant_id: url),
    )
    monkeypatch.setattr("app.core.redis.get_redis_or_none", lambda: None, raising=False)

    rows = [
        SimpleNamespace(
            image_id=uuid.uuid4(),
            url=f"https://cdn.test/{i}.png",
            alt=None,
            product_id=uuid.uuid4(),
        )
        for i in range(25)
    ]
    # limit=2 -> fetch window 20; the first 20 are known-dead.
    import time as _time

    indexer._PERMANENT_FAILURES_LOCAL.clear()
    for row in rows[:20]:
        key = indexer._permanent_failure_key(settings, indexer.MODEL_VERSION, row.image_id, row.url)
        indexer._PERMANENT_FAILURES_LOCAL[key] = _time.monotonic() + 3600

    class _Result:
        def __init__(self, page):
            self._page = page

        def all(self):
            return list(self._page)

    class _Session:
        async def execute(self, stmt, params=None):
            if params and "row_limit" in params:
                start = 0
                if params["after_id"] is not None:
                    start = next(
                        i + 1 for i, r in enumerate(rows) if str(r.image_id) == params["after_id"]
                    )
                return _Result(rows[start : start + params["row_limit"]])
            return _Result([])  # upsert

        async def flush(self):
            pass

    class _Provider:
        async def embed(self, *, contents, **kwargs):
            return [[0.0] * 768 for _ in contents]

    clock = _FakeClock()
    try:
        stats = await index_product_images(
            _Session(),
            uuid.uuid4(),
            batch_size=2,
            only_missing=True,
            limit=2,
            skip_permanent_failures=True,
            _provider=_Provider(),
            _limiter=_bucket(clock),
            _circuit=VisionIndexCircuit(clock=clock),
            _sleep=clock.sleep,
            _clock=clock,
            _jitter=lambda: 0.0,
        )
    finally:
        indexer._PERMANENT_FAILURES_LOCAL.clear()
    assert stats["skipped_permanent"] == 20
    assert stats["indexed"] == 2
