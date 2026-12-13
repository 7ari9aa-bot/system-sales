"""Knowledge base + customer memories with pgvector embeddings.

Ingest stores the row first (status pending), then tries to embed it through
the gateway's ``embedding`` alias. When no embedding model is configured —
or the provider itself fails — the item simply stays pending with no vector:
a merchant write must not fail because AI is not wired up or the provider
is having a bad day (2026-12-13: a provider 404 failed a shop-hours save).
Search embeds the query and ranks by cosine distance.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CircuitOpenError, ExternalProviderError, ValidationError
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import KnowledgeItem, Memory
from app.modules.conversations import models as _conversations_models  # noqa: F401
from app.modules.customers import models as _customers_models  # noqa: F401

# Registering the conversations/customers tables in the shared metadata makes
# Memory's FKs (customers.id, conversations.id) resolvable in processes that
# only use the AI module.

logger = logging.getLogger(__name__)


async def _embed(
    session: AsyncSession, tenant_id: uuid.UUID, texts: list[str]
) -> list[list[float]]:
    gateway = AIGateway()
    return await gateway.embed(session, tenant_id, texts=texts)


def _embedding_unavailable(exc: Exception, *, where: str) -> None:
    """Name why a write is staying pending; alert ops on provider failures.

    Not-configured (ValidationError) is a deployment state the readiness
    report already signposts at boot, so it is a warning line only. A
    provider failure (ExternalProviderError) is an incident in progress —
    writes keep landing pending and nobody would know — so it also fires
    the standard ops alert (flood-guarded, persisted, redacted there).
    The detail carries the status and the provider's own redacted excerpt,
    never the merchant's text.
    """
    if isinstance(exc, (ExternalProviderError, CircuitOpenError)):
        # CircuitOpenError is the same incident one step later: the breaker
        # opened because the provider kept failing, so the write still lands
        # pending instead of surfacing a 503 to the merchant.
        status = exc.details.get("status_code")
        body = exc.details.get("provider_body") or str(exc)
        logger.warning(
            "ai.embedding_unavailable where=%s provider_status=%s body=%s",
            where,
            status,
            body,
        )
        from app.core.ops_alerts import fire_and_forget

        fire_and_forget(
            "embedding provider failed; writes saved pending/unindexed",
            where,
            detail=f"provider HTTP {status}: {body}".strip(),
        )
    else:
        logger.warning("ai.embedding_unavailable where=%s reason=%s", where, exc)


async def embed_text(session: AsyncSession, tenant_id: uuid.UUID, text: str) -> list[float] | None:
    """Embed one text, or None when embedding is unavailable.

    Governance writes (staff memories, §158) and store policies store a
    vector so recall can find the row, but the write must not fail when AI
    is not wired up or the provider errors — same rule as
    ``ingest_knowledge``. Callers store None + status pending, so an edited
    text never keeps a stale vector from its previous wording.
    """
    try:
        vectors = await _embed(session, tenant_id, [text])
    except (ValidationError, ExternalProviderError, CircuitOpenError) as exc:
        _embedding_unavailable(exc, where="embed_text")
        return None
    return vectors[0]


async def ingest_knowledge(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    title: str,
    content: str,
    source_type: str = "text",
    source_ref: str | None = None,
) -> KnowledgeItem:
    """Store a knowledge item; embed+index when an embedding model exists."""
    item = KnowledgeItem(
        tenant_id=tenant_id,
        title=title,
        source_type=source_type,
        source_ref=source_ref,
        content=content,
        status="pending",
    )
    session.add(item)
    await session.flush()

    try:
        vectors = await _embed(session, tenant_id, [content])
    except (ValidationError, ExternalProviderError, CircuitOpenError) as exc:
        # No embedding model configured, or the provider failed — the row
        # is already stored; keep it pending/unindexed for a later backfill
        # instead of failing the merchant's write.
        _embedding_unavailable(exc, where="ingest_knowledge")
        return item
    item.embedding = vectors[0]
    item.status = "indexed"
    await session.flush()
    return item


async def search_knowledge(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: str,
    *,
    limit: int = 5,
    visibility: str | None = "customer_facing",
) -> list[tuple[KnowledgeItem, float]]:
    """Semantic search over the tenant's indexed knowledge items.

    §157: retrieval is tenant- AND visibility-scoped — the AI customer
    context only sees customer_facing items by default; staff surfaces
    pass visibility=None for everything.
    """
    vectors = await _embed(session, tenant_id, [query])
    distance = KnowledgeItem.embedding.cosine_distance(vectors[0])
    stmt = (
        select(KnowledgeItem, distance)
        .where(
            KnowledgeItem.tenant_id == tenant_id,
            KnowledgeItem.embedding.is_not(None),
            KnowledgeItem.status == "indexed",
        )
        .order_by(distance)
        .limit(limit)
    )
    if visibility is not None:
        stmt = stmt.where(KnowledgeItem.visibility == visibility)
    rows = (await session.execute(stmt)).all()
    return [(row[0], float(row[1])) for row in rows]


async def retrieve_relevant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    query: str,
    customer_id: uuid.UUID | None = None,
    limit: int = 5,
) -> list[str]:
    """Auto-reply retrieval (§39): wraps search_knowledge and returns snippets.

    §157: the auto-reply path speaks to the CUSTOMER, so retrieval is pinned
    to customer_facing visibility — staff surfaces call search_knowledge
    directly with visibility=None instead. Knowledge items are tenant-scoped
    (never per-customer), so ``customer_id`` is accepted for call-site
    context/signature stability and deliberately not used as a filter.
    """
    del customer_id  # tenant-scoped knowledge; see docstring (§157)
    results = await search_knowledge(
        session, tenant_id, query, limit=limit, visibility="customer_facing"
    )
    return [item.content for item, _distance in results]


async def add_memory(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    customer_id: uuid.UUID | None,
    conversation_id: uuid.UUID | None,
    kind: str,
    content: str,
    embedding: list[float] | None = None,
    source: str = "customer_stated",
    confidence: float = 0.5,
    verified_at: datetime | None = None,
    actor_id: uuid.UUID | None = None,
    expires_at: datetime | None = None,
) -> Memory:
    """Persist a customer/conversation memory with governed provenance (§158).

    ``source`` distinguishes customer-stated facts from AI-inferred summaries:
     - customer_stated: the customer explicitly said this
     - agent_inferred: the AI deduced/summarized this from the conversation
     - system_verified: a system process confirmed this (e.g., order delivered)
     - staff_entered: a human staff member recorded this

    ``confidence`` (0.0–1.0) reflects how trustworthy the memory is.
    ``verified_at`` is set when the memory is confirmed by a system event.
    ``actor_id`` records who wrote the claim (§158: staff-entered memories
    must be attributable). ``expires_at`` enforces retention (§38): recall
    stops surfacing the row once the deadline passes.
    """
    memory = Memory(
        tenant_id=tenant_id,
        customer_id=customer_id,
        conversation_id=conversation_id,
        kind=kind,
        content=content,
        embedding=embedding,
        source=source,
        confidence=confidence,
        verified_at=verified_at,
        actor_id=actor_id,
        expires_at=expires_at,
    )
    session.add(memory)
    await session.flush()
    return memory


async def search_memory(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: str,
    *,
    customer_id: uuid.UUID | None = None,
    limit: int = 5,
) -> list[tuple[Memory, float]]:
    """Semantic search over memories, optionally scoped to one customer.

    §158 governance filters: invalidated rows never come back (staff took
    them out of service), and expired rows never come back (§38 retention —
    a memory past ``expires_at`` is dead even though the row is still stored
    for audit). NULL status/expires stay recallable, so pre-governance rows
    keep working unchanged.
    """
    vectors = await _embed(session, tenant_id, [query])
    distance = Memory.embedding.cosine_distance(vectors[0])
    stmt = (
        select(Memory, distance)
        .where(
            Memory.tenant_id == tenant_id,
            Memory.embedding.is_not(None),
            Memory.status == "active",
            (Memory.expires_at.is_(None)) | (Memory.expires_at > func.now()),
        )
        .order_by(distance)
        .limit(limit)
    )
    if customer_id is not None:
        stmt = stmt.where(Memory.customer_id == customer_id)
    rows = (await session.execute(stmt)).all()
    return [(row[0], float(row[1])) for row in rows]
