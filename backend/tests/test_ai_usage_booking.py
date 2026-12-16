"""Every model call lands in ai_usage, not just the runner's chat calls.

The monthly cap (§42) and ``/ai/usage/summary`` both read ``ai_usage``. The runner books its own
chat calls when a run finalises, but model calls made outside a run — embeddings, vision
embeddings, reranks, the chat-title call, the image-kind classification — went through the
gateway's budget reservation and were then settled without ever landing in ``ai_usage``. That
spend was invisible to the cap and to the owner: a tenant could burn embedding/vision money
past its limit while the usage card showed only chat. These tests pin the booking at each
call site, including the failed-call case, which books ZERO (refund-to-zero, the chat rule —
a provider that never billed the attempt must not be charged to the cap).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.errors import ExternalProviderError
from app.modules.ai import gateway as ai_gateway
from app.modules.ai import usage as ai_usage
from app.modules.ai.budget import estimate_cost
from app.modules.ai.chat import titles as titles_module
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import AIUsage, ModelConfig


class _StubSettings:
    ai_provider_primary = "openai"
    ai_api_key_primary = "test-key"
    ai_base_url_primary = "https://api.test/v1"
    ai_model_primary = "gpt-test"


# ── the booking helper itself ─────────────────────────────────────────────────────────────


async def test_book_usage_best_effort_forwards_to_record_usage(monkeypatch):
    seen: dict = {}

    async def fake_record(session, tenant_id, **kwargs):
        seen.update({"session": session, "tenant_id": tenant_id, **kwargs})

    monkeypatch.setattr(ai_usage, "record_usage", fake_record)
    tenant_id = uuid.uuid4()
    session = object()
    await ai_usage.book_usage_best_effort(
        session,
        tenant_id,
        agent_id=ai_usage.PLATFORM_BUCKET,
        tokens_in=10,
        tokens_out=4,
        cost=Decimal("0.000013"),
    )
    assert seen == {
        "session": session,
        "tenant_id": tenant_id,
        "agent_id": ai_usage.PLATFORM_BUCKET,
        "tokens_in": 10,
        "tokens_out": 4,
        "cost": Decimal("0.000013"),
    }


async def test_book_usage_best_effort_never_raises(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("the ledger is down")

    monkeypatch.setattr(ai_usage, "record_usage", boom)
    # bookkeeping must never cost the caller its answer
    await ai_usage.book_usage_best_effort(
        object(), uuid.uuid4(), agent_id=ai_usage.PLATFORM_BUCKET, tokens_in=1
    )


# ── the chat-title call ──────────────────────────────────────────────────────────────────


async def test_model_title_books_its_call(monkeypatch):
    seen: dict = {}

    class _StubGateway:
        async def chat(self, *args, **kwargs):
            result = SimpleNamespace(content="مبيعات الشهر", tokens_in=120, tokens_out=6)
            seen["agent_id"] = kwargs.get("agent_id")
            return result

    async def fake_book(session, tenant_id, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(ai_gateway, "AIGateway", _StubGateway)
    monkeypatch.setattr(ai_usage, "book_usage_best_effort", fake_book)
    agent = SimpleNamespace(id=uuid.uuid4(), model="fast")
    title = await titles_module.model_title(object(), uuid.uuid4(), agent, "كام مبيعات الشهر؟")
    assert title == "مبيعات الشهر"
    assert seen["agent_id"] == agent.id
    assert seen["tokens_in"] == 120
    assert seen["tokens_out"] == 6
    assert seen["cost"] == estimate_cost(120, 6)


# ── the embedding paths (DB-backed: the gateway resolves config and reserves budget) ──────


def _embedding_config(tenant_id):
    return ModelConfig(
        tenant_id=tenant_id,
        alias="embedding",
        provider="openai",
        model="emb-test",
        config={"base_url": "https://api.test/v1", "api_key": "k"},
    )


async def _usage_rows(db, tenant_id):
    return (await db.execute(select(AIUsage).where(AIUsage.tenant_id == tenant_id))).scalars().all()


async def test_embed_books_its_spend_into_ai_usage(db, tenant_ctx, monkeypatch):
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    # the sandbox resolves api.test to CGNAT space, which the S6 egress guard refuses; the
    # guard is covered by its own tests — stub it here so this test measures the booking
    monkeypatch.setattr("app.modules.ai.providers.assert_provider_base_url", lambda url: url)
    db.add(_embedding_config(tenant_id))
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 1536}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        vectors = await AIGateway().embed(db, tenant_id, texts=["any text"], _client=client)
    assert vectors == [[0.1] * 1536]

    rows = await _usage_rows(db, tenant_id)
    assert len(rows) == 1
    row = rows[0]
    assert row.agent_id is None  # the platform bucket: genuinely agent-less spend
    assert row.tokens_in == len("any text") // 4
    assert row.tokens_out == 0
    assert row.cost == estimate_cost(len("any text") // 4, 0)
    assert row.model_calls == 1


async def test_embed_books_its_spend_even_when_the_provider_fails(db, tenant_ctx, monkeypatch):
    """Refund-to-zero (review COST M2): a failed attempt books NO tokens and NO cost —
    the chat rule. The attempt itself is still recorded (model_calls=1), so the
    ledger shows the call happened without charging the shop for unbilled spend."""
    tenant_id = tenant_ctx.tenant_id
    monkeypatch.setattr(ai_gateway, "get_settings", lambda: _StubSettings())
    monkeypatch.setattr("app.modules.ai.providers.assert_provider_base_url", lambda url: url)
    db.add(_embedding_config(tenant_id))
    await db.flush()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError):
            await AIGateway().embed(db, tenant_id, texts=["any text"], _client=client)

    rows = await _usage_rows(db, tenant_id)
    assert len(rows) == 1
    assert rows[0].tokens_in == 0
    assert rows[0].tokens_out == 0
    assert rows[0].cost == 0
    assert rows[0].model_calls == 1
