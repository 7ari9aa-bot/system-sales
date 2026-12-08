"""AIGateway tests — primary-provider fallback, model_calls recording, budget."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.errors import (
    ExternalProviderError,
    RateLimitExceededError,
    ValidationError,
)
from app.modules.ai import budget as ai_budget
from app.modules.ai import gateway as ai_gateway
from app.modules.ai.gateway import AIGateway, reserve_budget, resolve_model_config
from app.modules.ai.models import AIBudgetReservation, AIUsage, ModelCall, ModelConfig
from app.modules.customers import (
    models as _customers_models,  # noqa: F401  (notifications.customer_id FK target)
)


class _StubSettings:
    ai_provider_primary = "openai"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_model_primary = "gpt-test"


class _EmptySettings:
    ai_provider_primary = ""


def _ok_chat_response(content: str = "pong") -> dict:
    return {
        "model": "gpt-test",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }


async def test_chat_falls_back_to_primary_settings_and_writes_model_call(
    db, tenant_ctx, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )

    assert result.content == "pong"
    assert result.tokens_in == 9
    assert result.tokens_out == 4
    assert captured["url"] == "https://api.test/v1/chat/completions"
    assert captured["auth"] == "Bearer test-key"

    rows = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.alias == "fast"
    assert row.provider == "openai"
    assert row.model == "gpt-test"
    assert row.status == "ok"
    assert row.tokens_in == 9
    assert row.tokens_out == 4
    assert row.latency_ms is not None


async def test_chat_prefers_tenant_model_config_row(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    db.add(
        ModelConfig(
            tenant_id=tenant_id,
            alias="fast",
            provider="openai",
            model="cfg-model",
            config={"base_url": "https://cfg.test/v1", "api_key": "cfg-key"},
        )
    )
    await db.flush()

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )

    assert captured["url"] == "https://cfg.test/v1/chat/completions"
    assert captured["auth"] == "Bearer cfg-key"
    row = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .one()
    )
    assert row.model == "cfg-model"


async def test_chat_without_any_model_config_raises(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _EmptySettings())
    with pytest.raises(ValidationError, match="fast"):
        await AIGateway().chat(
            db,
            tenant_ctx.tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
        )
    rows = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_ctx.tenant_id)))
        .scalars()
        .all()
    )
    # The gateway audits EVERY invocation, including one that never reached a
    # provider — the finally block records the failed resolution with
    # status="error" so spend and failures stay observable.
    assert len(rows) == 1
    assert rows[0].status == "error"
    assert rows[0].model == "unknown"


async def test_unknown_alias_raises_validation_error(db, tenant_ctx):
    with pytest.raises(ValidationError, match="alias"):
        await resolve_model_config(db, tenant_ctx.tenant_id, "turbo")


async def test_monthly_budget_cap_blocks_chat(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    # Patch the CAP SOURCE, not the old MONTHLY_BUDGET_CAP constant: the default
    # cap is now the `ai_monthly_budget_cap_default` setting (review N-06), so
    # patching the constant no longer changes what `_resolve_cap` returns.
    # ``gateway._default_cap`` is only an alias bound at import time; ``_resolve_cap`` reads the
    # one in ``budget``, so that is the one to patch or the real 50.0 default stays in force.
    monkeypatch.setattr(ai_budget, "_default_cap", lambda: Decimal("1.0"))
    db.add(
        AIUsage(
            tenant_id=tenant_id,
            period_date=date.today(),
            agent_id=None,
            tokens_in=100,
            tokens_out=100,
            cost=5.0,
        )
    )
    await db.flush()

    with pytest.raises(RateLimitExceededError, match="monthly AI budget exceeded"):
        await AIGateway().chat(
            db,
            tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
        )
    # The budget gate fires before any provider call — nothing recorded.
    rows = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .all()
    )
    assert rows == []


async def test_provider_error_is_recorded_and_raised(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "kaput"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError):
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )

    row = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .one()
    )
    assert row.status == "error"
    assert row.tokens_in == 0 and row.tokens_out == 0


async def test_api_key_never_reaches_logs_or_model_call_rows(db, tenant_ctx, monkeypatch, caplog):
    """Routing verdict pin, credential half: `resolve_model_config` is
    deterministic (tenant row, then deployment settings — the tests above
    prove the order), and the credential it resolves is WRITE-ONLY: it rides
    the Authorization header to the provider and appears in no log record and
    in no `model_calls` column. A key that leaks into a log line or a row is
    readable by everyone who can read logs."""
    import logging

    tenant_id = tenant_ctx.tenant_id
    secret = "sk-super-secret-gateway-key-9f8e7d"

    class _KeyedSettings:
        """The deployment stub, with a distinctive key the assertions can hunt for."""

        ai_provider_primary = "openai"
        ai_api_key_primary = secret
        ai_base_url_primary = "https://api.test/v1"
        ai_model_primary = "gpt-test"

    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _KeyedSettings())

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=_ok_chat_response())

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await AIGateway().chat(
                db,
                tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )

    # The key DID reach the provider (that is its one job) ...
    assert captured["auth"] == f"Bearer {secret}"
    # ... and appears nowhere else: not in any log record ...
    leaked_logs = [
        record.getMessage() for record in caplog.records if secret in record.getMessage()
    ]
    assert leaked_logs == []
    # ... and not in any recorded column of the ModelCall row.
    row = (
        (await db.execute(select(ModelCall).where(ModelCall.tenant_id == tenant_id)))
        .scalars()
        .one()
    )
    assert secret not in str(row.__dict__)


# ------------------------------------------------- deployment model name ----


class _ProviderWithoutModel:
    """A deployment that named its provider but never named its model."""

    ai_provider_primary = "openai"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_model_primary = ""


def test_settings_declares_the_primary_model_name() -> None:
    """``AI_MODEL_PRIMARY`` must be a real setting, not a getattr wish.

    ``resolve_model_config`` read it through ``getattr(settings, ..., "")``, so
    the field's absence degraded the model name to the PROVIDER name — a tenant
    with no ``model_configs`` row asked an OpenAI-compatible endpoint for
    ``model="openai"`` and got a 400 nobody could attribute to configuration.
    ``extra="ignore"`` then swallowed ``AI_MODEL_PRIMARY`` from the environment,
    so adding it to ``.env`` changed nothing. Every test double in this file
    declared the attribute, which is exactly why no test caught it.
    """
    from app.core.config import Settings

    assert "ai_model_primary" in Settings.model_fields


async def test_primary_without_model_name_fails_loudly(db, tenant_ctx, monkeypatch):
    """No model name must never resolve to the provider string."""
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ProviderWithoutModel())
    with pytest.raises(ValidationError, match="AI_MODEL_PRIMARY"):
        await resolve_model_config(db, tenant_ctx.tenant_id, "fast")


# ------------------------------ the reservation lock is bounded, not a hang --
#
# The lock is transaction-scoped, so it is held across the provider HTTP call.
# A blocking acquire made every other AI call for the tenant wait as long as
# that call took — with no lock_timeout, forever if the call stalled. The
# bounded expiry must turn contention into a retryable 429 instead.


def _engine(url: str):
    return create_async_engine(url, connect_args={"statement_cache_size": 0})


async def test_a_second_reservation_waits_bounded_then_requeues(
    db, tenant_ctx, db_url, monkeypatch
):
    tenant_id = tenant_ctx.tenant_id
    holder_engine = _engine(db_url)
    try:
        async with holder_engine.connect() as holder_conn:
            holder_tx = await holder_conn.begin()
            await holder_conn.execute(
                text("SELECT pg_try_advisory_xact_lock(:k)"),
                {"k": ai_gateway._tenant_budget_lock_id(tenant_id)},
            )
            monkeypatch.setattr(ai_budget, "BUDGET_LOCK_WAIT_SECONDS", 0.15)  # read by budget
            started = time.monotonic()
            with pytest.raises(RateLimitExceededError, match="budget lock"):
                await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.01"))
            assert time.monotonic() - started < 5.0
            await holder_tx.rollback()

        # With the holder gone, the reservation goes through normally.
        reservation_id = await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.01"))
        assert reservation_id is not None
    finally:
        await holder_engine.dispose()


async def test_reserve_budget_sweeps_reservations_no_run_will_ever_settle(
    db, tenant_ctx, monkeypatch
):
    """A crash between reserve and settle used to leave an `active` row that
    no settle would ever reach: it over-counted the tenant's held budget until
    its TTL passed and then sat in the table as a lie. The reserve path now
    marks those expired before reading the spend."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_budget, "_default_cap", lambda: Decimal("50.0"))
    zombie = AIBudgetReservation(
        tenant_id=tenant_id,
        amount=Decimal("5.00"),
        status="active",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    db.add(zombie)
    await db.flush()

    reservation_id = await reserve_budget(db, tenant_id, estimated_cost=Decimal("0.01"))

    assert reservation_id is not None and reservation_id != zombie.id
    await db.refresh(zombie)
    assert zombie.status == "expired"
    live = (
        (
            await db.execute(
                select(AIBudgetReservation).where(AIBudgetReservation.id == reservation_id)
            )
        )
        .scalars()
        .one()
    )
    assert live.status == "active"


async def test_chat_reads_a_secret_ref_without_a_request_context(
    db, tenant_ctx, app_sessions_on_test_connection
):
    """THE Oct-18 P0: the worker path binds the tenant to the SESSION only,
    while the secret store resolves its scope from the CONTEXT variable —
    which only the HTTP request path sets. Every real social message failed
    with "no tenant in context" before the first model call. The gateway now
    binds the tenant_id it already holds for the lookup; this test runs the
    chat with the context deliberately UNSET, the way the worker arrives."""
    import base64

    from app.core.secrets import DatabaseSecretStore, EnvelopeSecretStore
    from app.core.tenancy import reset_current_tenant, set_current_tenant, try_current_tenant

    tenant_id = tenant_ctx.tenant_id
    # WRITE the secret the way production wrote it: under the admin context.
    set_current_tenant(tenant_id)
    key_b64 = base64.b64encode(b"worker-scope-test-key-32-bytes!!").decode("ascii")
    store = DatabaseSecretStore(envelope=EnvelopeSecretStore(key_b64))
    secret_ref = f"ai/openai/{uuid.uuid4()}"
    await store.put(secret_ref, "worker-scope-key")
    reset_current_tenant()

    # The test env selects EnvSecretStore by default; production selects the
    # Database one (is_secure_environment). Pin the Database store for this
    # test — that is the selection the failing path runs under.
    from app.core.secrets import get_secret_store, set_secret_store

    previous_store = get_secret_store()
    set_secret_store(store)
    try:
        # The worker's arrival state: session-bound, context-UNSET.
        assert try_current_tenant() is None

        db.add(
            ModelConfig(
                tenant_id=tenant_id,
                alias="fast",
                provider="openai",
                model="cfg-model",
                config={"base_url": "https://cfg.test/v1", "api_key": ""},
                secret_ref=secret_ref,
            )
        )
        await db.flush()

        monkey = pytest.MonkeyPatch()
        monkey.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json=_ok_chat_response())

        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await AIGateway().chat(
                    db,
                    tenant_id,
                    alias="fast",
                    messages=[{"role": "user", "content": "hi"}],
                    _client=client,
                )
        finally:
            monkey.undo()
            set_secret_store(previous_store)

        assert result.content == "pong"
        # The key crossed from the encrypted row to the provider header —
        # through a tenant context the WORKER never sets and the gateway
        # no longer requires.
        assert captured["auth"] == "Bearer worker-scope-key"
    finally:
        reset_current_tenant()


def test_the_worker_binds_the_tenant_context_before_the_ai_phase():
    """Structural half of the same fix: the worker's AI phase sets the tenant
    context BEFORE maybe_auto_reply and resets it after — the background
    equivalent of what identity/deps does for every HTTP request."""
    import inspect

    from app.workers.message_worker import MessageWorker

    source = inspect.getsource(MessageWorker._on_received)
    guard = source.index("set_current_tenant(tenant_id)")
    call = source.index("maybe_auto_reply(")
    assert guard < call, "the AI phase runs without the tenant context bound"
    assert "reset_current_tenant()" in source


async def test_a_rate_limited_gateway_is_waited_out_not_turned_into_a_lost_answer(
    db, tenant_ctx, monkeypatch
):
    """The gateway answers a rate-limited key with 409, and that refusal must not cost the turn.

    Measured on production: a second question inside the same minute came back 409 with
    ``x-ratelimit-limit-requests: 5`` and ``tokens_in: 0`` — the tools had already run and the
    owner got a failed bubble. Retrying only 429/502/503 never fired on the status the gateway
    actually sends.
    """
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(
                409,
                json={"error": {"message": "rate limited"}},
                headers={"x-ratelimit-limit-requests": "5", "x-ratelimit-reset": "1"},
            )
        return httpx.Response(200, json=_ok_chat_response("بعتذر، ثانية واحدة"))

    slept: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("app.modules.ai.providers.asyncio.sleep", _fake_sleep)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIGateway().chat(
            db,
            tenant_ctx.tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "كام مبيعات الشهر؟"}],
            _client=client,
        )

    assert result.content == "بعتذر، ثانية واحدة"
    assert len(calls) == 2, "the rate-limited call must be retried, not surfaced"
    assert slept == [1.0], "the wait must honour the gateway's own reset header"


async def test_a_long_rate_limit_reset_is_refused_instead_of_parking_the_owner(
    db, tenant_ctx, monkeypatch
):
    """A 90-second reset would leave the owner watching a spinner for nothing: fail fast.

    The cap is 60s by policy (the learned-window change raised it from 15s):
    a reset inside the cap is waited out, a reset beyond it is refused.
    """
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(
            409,
            json={"error": {"message": "rate limited"}},
            headers={"x-ratelimit-reset": "90"},
        )

    slept: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("app.modules.ai.providers.asyncio.sleep", _fake_sleep)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError):
            await AIGateway().chat(
                db,
                tenant_ctx.tenant_id,
                alias="fast",
                messages=[{"role": "user", "content": "كام مبيعات الشهر؟"}],
                _client=client,
            )

    assert len(calls) == 1 and slept == [], "a reset beyond the cap must not be waited out"


async def test_the_budget_hold_and_the_trace_start_pay_one_wait_not_two(
    db, tenant_ctx, monkeypatch
):
    """The hold and the trace start are independent writes on different connections.

    Serialising them makes the owner wait for a round trip that produces no answer, and
    that wait is charged before EVERY model call. They must overlap.
    """
    from app.modules.ai.chat import trace as chat_trace

    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())

    in_flight = {"now": 0, "peak": 0}

    async def _tracked(delay: float, value):
        in_flight["now"] += 1
        in_flight["peak"] = max(in_flight["peak"], in_flight["now"])
        try:
            await asyncio.sleep(delay)
        finally:
            in_flight["now"] -= 1
        return value

    async def _hold(*_a, **_k):
        return await _tracked(0.15, uuid.uuid4())

    async def _start(*_a, **_k):
        return await _tracked(0.15, 1)

    async def _settle(*_a, **_k):
        return None

    monkeypatch.setattr(ai_gateway, "reserve_budget", _hold)
    monkeypatch.setattr(chat_trace, "start", _start)
    monkeypatch.setattr(ai_gateway, "settle_reservation", _settle)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_chat_response())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        started = time.perf_counter()
        await AIGateway().chat(
            db,
            tenant_ctx.tenant_id,
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )
        elapsed = time.perf_counter() - started

    assert in_flight["peak"] == 2, "the hold and the trace start ran one after the other"
    assert elapsed < 0.28, f"two 150ms waits cost {elapsed:.2f}s"
