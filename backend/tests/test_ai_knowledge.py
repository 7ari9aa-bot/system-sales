"""Knowledge base + memory tests — pgvector against the real database."""

from __future__ import annotations

import pytest

from app.core.errors import ExternalProviderError, ValidationError
from app.modules.ai import gateway as ai_gateway
from app.modules.ai.knowledge import (
    add_memory,
    ingest_knowledge,
    search_knowledge,
    search_memory,
)
from app.modules.ai.providers import EmbeddingProvider

VECTOR_DIM = 1536


class _NoModelSettings:
    # Chat primary configured, embedding NOT: the embedding alias must not
    # borrow the chat config (that fallback 404'd at the provider).
    ai_provider_primary = "openai"
    ai_model_primary = "chat-test"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_embedding_model = ""
    ai_embedding_base_url = ""


class _ConfiguredSettings:
    ai_embedding_provider = "openai"
    ai_embedding_api_key = "test-key"
    ai_embedding_base_url = "https://api.test/v1"
    ai_embedding_model = "text-embedding-test"


def _patch_fixed_embeddings(monkeypatch, value: float = 0.01) -> None:
    async def fake_embed(
        self,
        *,
        base_url,
        api_key,
        model,
        texts,
        _client=None,
        dimensions=None,
        expected_dimensions=None,
    ):
        return [[value] * VECTOR_DIM for _ in texts]

    monkeypatch.setattr(EmbeddingProvider, "embed", fake_embed)


async def test_ingest_without_embedding_model_stays_pending(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _NoModelSettings())
    item = await ingest_knowledge(
        db, tenant_ctx.tenant_id, title="Shipping policy", content="Ships in 2 days"
    )
    assert item.status == "pending"
    assert item.embedding is None
    assert item.source_type == "text"


async def test_ingest_provider_404_stays_pending(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())

    async def boom(
        self,
        *,
        base_url,
        api_key,
        model,
        texts,
        _client=None,
        dimensions=None,
        expected_dimensions=None,
    ):
        raise ExternalProviderError(
            "embedding failed with HTTP 404",
            details={"status_code": 404, "provider_body": "model not found"},
        )

    monkeypatch.setattr(EmbeddingProvider, "embed", boom)
    item = await ingest_knowledge(
        db, tenant_ctx.tenant_id, title="مواعيد العمل", content="من 9 إلى 10"
    )
    assert item.status == "pending"
    assert item.embedding is None


async def test_ingest_indexes_with_vector_and_search_finds_it(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())
    _patch_fixed_embeddings(monkeypatch)

    item = await ingest_knowledge(
        db,
        tenant_ctx.tenant_id,
        title="Return policy",
        content="Customers have 14 days to return items.",
    )
    assert item.status == "indexed"
    assert item.embedding is not None
    assert len(item.embedding) == VECTOR_DIM

    results = await search_knowledge(db, tenant_ctx.tenant_id, "return window", limit=5)
    assert len(results) == 1
    found, distance = results[0]
    assert found.id == item.id
    assert found.title == "Return policy"
    # Identical vectors -> cosine distance ~0 (always within [0, 2]).
    assert 0.0 <= distance <= 2.0


async def test_search_empty_index_returns_empty_list(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())
    _patch_fixed_embeddings(monkeypatch)
    assert await search_knowledge(db, tenant_ctx.tenant_id, "anything") == []


async def test_knowledge_results_are_tenant_scoped(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())
    _patch_fixed_embeddings(monkeypatch)
    await ingest_knowledge(
        db, tenant_ctx.tenant_id, title="Tenant A doc", content="belongs to tenant A"
    )
    results = await search_knowledge(db, tenant_ctx.tenant_id, "tenant A")
    assert results
    assert {item.tenant_id for item, _d in results} == {tenant_ctx.tenant_id}


async def test_add_memory_and_search_memory(db, tenant_ctx, monkeypatch):
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())
    _patch_fixed_embeddings(monkeypatch, value=0.02)

    memory = await add_memory(
        db,
        tenant_ctx.tenant_id,
        customer_id=None,
        conversation_id=None,
        kind="preference",
        content="Customer prefers blue gadgets",
        embedding=[0.02] * VECTOR_DIM,
    )
    assert memory.kind == "preference"
    assert memory.embedding is not None

    results = await search_memory(db, tenant_ctx.tenant_id, "favorite color", limit=3)
    assert len(results) == 1
    found, distance = results[0]
    assert found.id == memory.id
    assert 0.0 <= distance <= 2.0


async def test_add_memory_requires_kind_and_content(db, tenant_ctx):
    memory = await add_memory(
        db,
        tenant_ctx.tenant_id,
        customer_id=None,
        conversation_id=None,
        kind="fact",
        content="No embedding stored",
        embedding=None,
    )
    assert memory.embedding is None

    # Searching with no embedding model configured raises a validation error.
    with pytest.raises(ValidationError, match="embedding"):
        await search_memory(db, tenant_ctx.tenant_id, "anything")


async def test_backfill_pending_embeddings_indexes_knowledge_and_memory(
    db, tenant_ctx, monkeypatch
):
    from app.modules.ai.knowledge import backfill_pending_embeddings

    # Written while no embedding model exists: both land pending/unindexed.
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _NoModelSettings())
    item = await ingest_knowledge(
        db, tenant_ctx.tenant_id, title="مواعيد العمل", content="من 9 صباحا إلى 10 مساء"
    )
    memory = await add_memory(
        db,
        tenant_ctx.tenant_id,
        customer_id=None,
        conversation_id=None,
        kind="fact",
        content="العميل يفضل المقاس الكبير",
    )
    assert item.status == "pending" and item.embedding is None
    assert memory.embedding is None

    # Backfill with still no model: rows stay pending, nothing raises.
    assert await backfill_pending_embeddings(db, tenant_ctx.tenant_id) == 0
    assert item.status == "pending"

    # Model configured later: the sweep's revisit indexes both rows.
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _ConfiguredSettings())
    _patch_fixed_embeddings(monkeypatch)
    assert await backfill_pending_embeddings(db, tenant_ctx.tenant_id) == 2
    assert item.status == "indexed"
    assert item.embedding is not None and len(item.embedding) == VECTOR_DIM
    assert memory.embedding is not None and len(memory.embedding) == VECTOR_DIM

    # Idempotent: nothing pending left.
    assert await backfill_pending_embeddings(db, tenant_ctx.tenant_id) == 0
