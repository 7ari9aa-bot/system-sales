"""Embedding failure must never fail a merchant write (2026-12-13 incident).

A shop-hours save (PUT /ai/store-policies/hours) 502'd because the
``embedding`` alias fell back to the chat primary config, the provider
answered 404 for a chat model name on /embeddings, and ``embed_text`` only
swallowed ValidationError. These tests pin the root-cause fix, DB-free:

- ``embedding``/``omni`` never resolve from the chat primary settings;
  embedding has its own AI_EMBEDDING_* config, omni needs a model_configs row.
- Provider failure (404, breaker open) on embed/ingest/policy-save stores
  the write pending with NO vector — an edit never keeps the old vector —
  logs a warning and fires the ops alert.
- Provider errors carry a short redacted body excerpt in ``details``
  (internal), never secrets, never in the merchant-facing message.
"""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.core import ops_alerts
from app.core.errors import CircuitOpenError, ExternalProviderError, ValidationError
from app.modules.ai import gateway as ai_gateway
from app.modules.ai import knowledge, policies
from app.modules.ai.providers import AIProvider, EmbeddingProvider, _safe_provider_body


class _ChatOnlySettings:
    """Chat primary fully configured; no embedding config at all."""

    ai_provider_primary = "openai"
    ai_model_primary = "chat-test"
    ai_api_key_primary = "chat-key"
    ai_base_url_primary = "https://chat.test/v1"
    ai_embedding_provider = ""
    ai_embedding_model = ""
    ai_embedding_api_key = ""
    ai_embedding_base_url = ""
    ai_embedding_dimensions = 0


class _EmbeddingSettings(_ChatOnlySettings):
    ai_embedding_provider = "openai"
    ai_embedding_model = "text-embedding-test"
    ai_embedding_api_key = "embed-key"
    ai_embedding_base_url = "https://embed.test/v1"
    ai_embedding_dimensions = 1536


class _NoRowSession:
    """Session stub: model_configs lookup finds no tenant row."""

    async def execute(self, _stmt):
        return SimpleNamespace(scalar_one_or_none=lambda: None)


def _use_settings(monkeypatch, settings) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: settings)
    ai_gateway.forget_model_config(tenant_id)
    return tenant_id


# --- gateway resolution -----------------------------------------------------


async def test_embedding_alias_never_falls_back_to_chat_config(monkeypatch):
    tenant_id = _use_settings(monkeypatch, _ChatOnlySettings())
    with pytest.raises(ValidationError, match="AI_EMBEDDING_MODEL"):
        await ai_gateway.resolve_model_config(_NoRowSession(), tenant_id, "embedding")


async def test_omni_alias_never_falls_back_to_chat_config(monkeypatch):
    tenant_id = _use_settings(monkeypatch, _ChatOnlySettings())
    with pytest.raises(ValidationError, match="omni"):
        await ai_gateway.resolve_model_config(_NoRowSession(), tenant_id, "omni")


async def test_embedding_alias_resolves_from_its_own_config(monkeypatch):
    tenant_id = _use_settings(monkeypatch, _EmbeddingSettings())
    config = await ai_gateway.resolve_model_config(_NoRowSession(), tenant_id, "embedding")
    assert config["model"] == "text-embedding-test"
    assert config["base_url"] == "https://embed.test/v1"
    assert config["api_key"] == "embed-key"
    assert config["extra"] == {"dimensions": 1536}


async def test_partial_embedding_config_names_the_missing_knob(monkeypatch):
    settings = _EmbeddingSettings()
    settings.ai_embedding_base_url = ""
    tenant_id = _use_settings(monkeypatch, settings)
    with pytest.raises(ValidationError, match="AI_EMBEDDING_BASE_URL"):
        await ai_gateway.resolve_model_config(_NoRowSession(), tenant_id, "embedding")


async def test_chat_aliases_still_use_the_primary_config(monkeypatch):
    tenant_id = _use_settings(monkeypatch, _ChatOnlySettings())
    config = await ai_gateway.resolve_model_config(_NoRowSession(), tenant_id, "fast")
    assert config["model"] == "chat-test"


# --- writes survive provider failure ----------------------------------------


def _provider_404() -> ExternalProviderError:
    return ExternalProviderError(
        "embedding failed with HTTP 404",
        details={"status_code": 404, "provider_body": "model chat-test not found"},
    )


def _capture_alerts(monkeypatch) -> list[tuple]:
    alerts: list[tuple] = []
    monkeypatch.setattr(
        ops_alerts, "fire_and_forget", lambda *args, **kw: alerts.append((args, kw))
    )
    return alerts


async def test_embed_text_provider_404_returns_none_and_alerts(monkeypatch, caplog):
    alerts = _capture_alerts(monkeypatch)

    async def boom(session, tenant_id, texts):
        raise _provider_404()

    monkeypatch.setattr(knowledge, "_embed", boom)
    with caplog.at_level(logging.WARNING, logger="app.modules.ai.knowledge"):
        assert await knowledge.embed_text(None, uuid.uuid4(), "مواعيد العمل") is None
    assert "ai.embedding_unavailable" in caplog.text
    assert "404" in caplog.text
    assert len(alerts) == 1
    assert "404" in alerts[0][1]["detail"]


async def test_embed_text_not_configured_returns_none_without_alert(monkeypatch):
    alerts = _capture_alerts(monkeypatch)

    async def boom(session, tenant_id, texts):
        raise ValidationError("no embedding model configured")

    monkeypatch.setattr(knowledge, "_embed", boom)
    assert await knowledge.embed_text(None, uuid.uuid4(), "نص") is None
    assert alerts == []


async def test_embed_text_breaker_open_returns_none(monkeypatch):
    _capture_alerts(monkeypatch)

    async def boom(session, tenant_id, texts):
        raise CircuitOpenError("circuit breaker is open")

    monkeypatch.setattr(knowledge, "_embed", boom)
    assert await knowledge.embed_text(None, uuid.uuid4(), "نص") is None


class _FakeSession:
    def __init__(self):
        self.added = []

    def add(self, item):
        self.added.append(item)

    async def flush(self):
        pass


async def test_ingest_provider_404_stays_pending_without_vector(monkeypatch):
    alerts = _capture_alerts(monkeypatch)

    async def boom(session, tenant_id, texts):
        raise _provider_404()

    monkeypatch.setattr(knowledge, "_embed", boom)
    item = await knowledge.ingest_knowledge(
        _FakeSession(), uuid.uuid4(), title="مواعيد العمل", content="من 9 إلى 10"
    )
    assert item.status == "pending"
    assert item.embedding is None
    assert item.content == "من 9 إلى 10"
    assert len(alerts) == 1


async def test_policy_save_provider_404_publishes_pending(monkeypatch):
    _capture_alerts(monkeypatch)

    async def boom(session, tenant_id, texts):
        raise _provider_404()

    async def no_row(session, tenant_id, key):
        return None

    monkeypatch.setattr(knowledge, "_embed", boom)
    monkeypatch.setattr(policies, "_find", no_row)
    saved = await policies.save_policy(_FakeSession(), uuid.uuid4(), "hours", "من 9 إلى 10")
    assert saved == {
        "key": "hours",
        "title": "مواعيد العمل",
        "content": "من 9 إلى 10",
        "published": True,
    }


async def test_policy_edit_provider_failure_drops_the_old_vector(monkeypatch):
    """An indexed policy edited while the provider is down must not keep
    answering semantic search from its old wording."""
    _capture_alerts(monkeypatch)
    existing = SimpleNamespace(
        content="النص القديم",
        title="مواعيد العمل",
        visibility="customer_facing",
        embedding=[0.01] * 1536,
        status="indexed",
    )

    async def boom(session, tenant_id, texts):
        raise _provider_404()

    async def find(session, tenant_id, key):
        return existing

    monkeypatch.setattr(knowledge, "_embed", boom)
    monkeypatch.setattr(policies, "_find", find)
    saved = await policies.save_policy(_FakeSession(), uuid.uuid4(), "hours", "النص الجديد")
    assert saved["published"] is True
    assert existing.content == "النص الجديد"
    assert existing.embedding is None
    assert existing.status == "pending"


# --- provider body excerpt ---------------------------------------------------
# Public IP literal as base_url: MockTransport intercepts every request, and
# a hostname would make the egress guard depend on the sandbox's DNS.


def test_safe_provider_body_extracts_message_and_redacts_secrets():
    body = (
        '{"error": {"message": "model x not found for key sk-secret123 '
        'Authorization: Bearer abcdefgh12345678 token=zzz999", "code": "model_not_found"}}'
    )
    excerpt = _safe_provider_body(body, api_key="sk-secret123")
    assert "model x not found" in excerpt
    assert "sk-secret123" not in excerpt
    assert "abcdefgh12345678" not in excerpt
    assert "zzz999" not in excerpt


def test_safe_provider_body_clips_and_collapses_whitespace():
    excerpt = _safe_provider_body("word\n" * 500)
    assert len(excerpt) <= 300
    assert "\n" not in excerpt
    assert _safe_provider_body("") == ""


async def test_embedding_404_error_carries_safe_body_in_details_only():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"message": "model chat-test does not exist (key sk-test-123456)"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError) as exc_info:
            await EmbeddingProvider().embed(
                base_url="https://8.8.8.8/v1",
                api_key="sk-test-123456",
                model="chat-test",
                texts=["hi"],
                _client=client,
            )
    exc = exc_info.value
    assert exc.details["status_code"] == 404
    assert "does not exist" in exc.details["provider_body"]
    assert "sk-test-123456" not in exc.details["provider_body"]
    # The merchant-facing message stays generic: status only, no body.
    assert exc.message == "embedding failed with HTTP 404"


async def test_chat_404_error_carries_safe_body_in_details_only():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "unknown model"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError) as exc_info:
            await AIProvider().chat(
                base_url="https://8.8.8.8/v1",
                api_key="k",
                model="nope",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )
    exc = exc_info.value
    assert exc.details["provider_body"] == "unknown model"
    assert exc.message == "chat completion failed with HTTP 404"


# --- 1536 width guard --------------------------------------------------------


async def test_embed_wrong_width_vectors_are_refused():
    """A model emitting non-1536 vectors must not reach Vector(1536)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 1024}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError, match="1536-dim"):
            await EmbeddingProvider().embed(
                base_url="https://8.8.8.8/v1",
                api_key="k",
                model="embed-test",
                texts=["hi"],
                expected_dimensions=1536,
                _client=client,
            )


# --- backfill batch isolation + sweep bounds ---------------------------------


class _BackfillSession:
    """Serves pending rows: first execute = knowledge, second = memories."""

    def __init__(self, knowledge_rows, memory_rows=()):
        self._batches = [list(knowledge_rows), list(memory_rows)]
        self.flushed = False

    async def execute(self, _stmt):
        rows = self._batches.pop(0) if self._batches else []
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(rows)))

    async def flush(self):
        self.flushed = True


def _pending_row(content):
    from app.modules.ai.models import KnowledgeItem

    return KnowledgeItem(
        id=uuid.uuid4(), tenant_id=uuid.uuid4(), title="t", content=content, status="pending"
    )


async def test_backfill_isolates_one_rejected_text(monkeypatch, caplog):
    """One provider-rejected text must not poison the batch forever: the
    batch 400s, singles retry, the bad row stays pending, the rest index."""
    rows = [_pending_row("good-1"), _pending_row("poison"), _pending_row("good-2")]

    async def embed(session, tenant_id, texts):
        if len(texts) > 1 or texts == ["poison"]:
            raise ExternalProviderError(
                "embedding failed with HTTP 400", details={"status_code": 400}
            )
        return [[0.01] * 1536 for _ in texts]

    monkeypatch.setattr(knowledge, "_embed", embed)
    session = _BackfillSession(rows)
    with caplog.at_level(logging.WARNING, logger="app.modules.ai.knowledge"):
        indexed = await knowledge.backfill_pending_embeddings(session, uuid.uuid4())
    assert indexed == 2
    assert [row.status for row in rows] == ["indexed", "pending", "indexed"]
    assert rows[1].embedding is None
    assert "ai.embedding_backfill_row_rejected" in caplog.text
    assert "poison" not in caplog.text  # row id + status only, never content


async def test_backfill_provider_wide_failure_does_not_isolate(monkeypatch):
    """429/auth/config failures are not per-item: no single retries."""
    alerts = _capture_alerts(monkeypatch)
    rows = [_pending_row("a"), _pending_row("b")]
    calls = []

    async def embed(session, tenant_id, texts):
        calls.append(list(texts))
        raise ExternalProviderError(
            "embedding failed with HTTP 429", details={"status_code": 429}
        )

    monkeypatch.setattr(knowledge, "_embed", embed)
    assert await knowledge.backfill_pending_embeddings(_BackfillSession(rows), uuid.uuid4()) == 0
    assert calls == [["a", "b"]]  # one batch attempt, zero singles
    assert len(alerts) == 1


async def test_backfill_all_rejected_surfaces_provider_failure(monkeypatch):
    alerts = _capture_alerts(monkeypatch)
    rows = [_pending_row("a"), _pending_row("b")]

    async def embed(session, tenant_id, texts):
        raise ExternalProviderError(
            "embedding failed with HTTP 400", details={"status_code": 400}
        )

    monkeypatch.setattr(knowledge, "_embed", embed)
    assert await knowledge.backfill_pending_embeddings(_BackfillSession(rows), uuid.uuid4()) == 0
    assert all(row.status == "pending" for row in rows)
    assert len(alerts) == 1


def test_deployment_embedding_configured_check():
    assert knowledge._deployment_embedding_configured(_EmbeddingSettings())
    assert not knowledge._deployment_embedding_configured(_ChatOnlySettings())
    partial = _EmbeddingSettings()
    partial.ai_embedding_model = "  "
    assert not knowledge._deployment_embedding_configured(partial)


async def test_sweep_unconfigured_probe_is_cached(monkeypatch):
    """No deployment config + a fresh negative probe = return 0 without
    opening the admin connection at all."""
    import time as _time

    monkeypatch.setattr(knowledge, "_unconfigured_probe_at", _time.monotonic())
    monkeypatch.setattr(
        "app.core.config.get_settings", lambda: _ChatOnlySettings(), raising=False
    )
    # database_url_admin does not exist on the stub: reaching the admin
    # engine would raise AttributeError, so a clean 0 proves no touch.
    assert await knowledge.sweep_pending_embeddings() == 0


async def test_backfill_interleaves_knowledge_and_memory(monkeypatch):
    """A knowledge backlog larger than the limit must not starve
    memories forever: the batch interleaves oldest-first per kind."""
    from app.modules.ai.models import Memory

    knowledge_rows = [_pending_row("k1"), _pending_row("k2")]
    memory_rows = [
        Memory(
            id=uuid.uuid4(), tenant_id=uuid.uuid4(), kind="fact", content="m1", status="active"
        ),
        Memory(
            id=uuid.uuid4(), tenant_id=uuid.uuid4(), kind="fact", content="m2", status="active"
        ),
    ]
    seen = []

    async def embed(session, tenant_id, texts):
        seen.append(list(texts))
        return [[0.01] * 1536 for _ in texts]

    monkeypatch.setattr(knowledge, "_embed", embed)
    session = _BackfillSession(knowledge_rows, memory_rows)
    assert await knowledge.backfill_pending_embeddings(session, uuid.uuid4(), limit=3) == 3
    assert seen == [["k1", "m1", "k2"]]


async def test_backfill_rejected_row_is_remembered_and_excluded(monkeypatch):
    """Poison rows at the head of the oldest-first queue are remembered
    after an isolated rejection, so later passes select past them
    instead of re-sending batch+singles and alerting every pass."""
    alerts = _capture_alerts(monkeypatch)
    tenant_id = uuid.uuid4()
    rows = [_pending_row("poison"), _pending_row("good")]

    async def embed(session, tid, texts):
        if len(texts) > 1 or texts == ["poison"]:
            raise ExternalProviderError(
                "embedding failed with HTTP 400", details={"status_code": 400}
            )
        return [[0.01] * 1536 for _ in texts]

    monkeypatch.setattr(knowledge, "_embed", embed)
    try:
        assert await knowledge.backfill_pending_embeddings(_BackfillSession(rows), tenant_id) == 1
        assert knowledge._rejected_row_ids(tenant_id) == [rows[0].id]
        # A lone poison row is remembered too (no per-pass call+alert).
        lone = [_pending_row("poison")]
        assert (
            await knowledge.backfill_pending_embeddings(_BackfillSession(lone), tenant_id) == 0
        )
        assert set(knowledge._rejected_row_ids(tenant_id)) == {rows[0].id, lone[0].id}
        assert len(alerts) == 1  # lone poison alerts once, then is remembered
    finally:
        knowledge._REJECTED_ROWS_LOCAL.clear()


async def test_backfill_deadline_is_hard(monkeypatch):
    """The pass deadline bounds each provider call itself (transport
    timeout is 120s): a hung batch returns at the deadline, rows stay
    pending, and the sequential scheduler is not blocked past budget."""
    import asyncio
    import time as _time

    rows = [_pending_row("slow")]

    async def embed(session, tenant_id, texts):
        await asyncio.sleep(30)
        return [[0.01] * 1536 for _ in texts]

    monkeypatch.setattr(knowledge, "_embed", embed)
    started = _time.monotonic()
    indexed = await knowledge.backfill_pending_embeddings(
        _BackfillSession(rows), uuid.uuid4(), deadline=_time.monotonic() + 0.05
    )
    assert indexed == 0
    assert _time.monotonic() - started < 5
    assert rows[0].status == "pending"


async def test_sweep_admin_failure_backs_off_to_interval(monkeypatch):
    """The scheduler retries a raising sweeper in 60s; an admin-phase
    failure must be caught and backed off, not raise every minute."""
    settings = _EmbeddingSettings()
    settings.database_url_admin = "postgresql+asyncpg://invalid.invalid/db"
    monkeypatch.setattr(knowledge, "_sweep_retry_after_at", None)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)

    def boom(url):
        raise RuntimeError("admin connection refused")

    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", boom)
    assert await knowledge.sweep_pending_embeddings() == 0
    assert knowledge._sweep_retry_after_at is not None

    def must_not_be_called(url):  # backoff: no second admin attempt
        raise AssertionError("admin engine touched during backoff")

    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", must_not_be_called)
    assert await knowledge.sweep_pending_embeddings() == 0


async def test_gateway_dimensions_refused_before_budget_reservation(monkeypatch):
    """Wrong configured dimensions refuse before reserve/egress/provider:
    no reservation or error ModelCall booked per tenant per pass."""
    settings = _EmbeddingSettings()
    settings.ai_embedding_dimensions = 1024
    tenant_id = _use_settings(monkeypatch, settings)

    async def must_not_reserve(*args, **kwargs):
        raise AssertionError("budget reserved for a refused dimensions config")

    monkeypatch.setattr(ai_gateway, "reserve_budget", must_not_reserve)
    with pytest.raises(ValidationError, match="dimensions=1024"):
        await ai_gateway.AIGateway().embed(_NoRowSession(), tenant_id, texts=["hi"])


async def test_embed_empty_texts_never_calls_provider():
    """An empty batch returns [] instead of POSTing empty input and
    failing the width guard on the empty vector set."""
    vectors = await EmbeddingProvider().embed(
        base_url="https://8.8.8.8/v1",
        api_key="k",
        model="embed-test",
        texts=[],
        expected_dimensions=1536,
    )
    assert vectors == []
