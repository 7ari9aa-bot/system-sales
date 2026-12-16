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


async def backfill_pending_embeddings(
    session: AsyncSession, tenant_id: uuid.UUID, *, limit: int = 20
) -> int:
    """Embed this tenant's pending knowledge/memory rows, bounded.

    Writes land pending whenever embedding is unconfigured or the provider
    fails (see module docstring); until now nothing ever revisited them, so
    configuring a model later left every earlier policy/knowledge/memory
    permanently unindexed. This is that revisit: oldest pending knowledge
    items (status pending, no vector) and active memories with no vector,
    one provider batch, vectors width-guarded by the gateway. Unavailable
    embedding leaves rows pending and returns 0 — never raises into the
    sweep. Flush only; the caller owns the commit.
    """
    limit = max(int(limit), 0)
    if not limit:
        return 0
    knowledge_rows = list(
        (
            await session.execute(
                select(KnowledgeItem)
                .where(
                    KnowledgeItem.tenant_id == tenant_id,
                    KnowledgeItem.status == "pending",
                    KnowledgeItem.embedding.is_(None),
                )
                .order_by(KnowledgeItem.created_at, KnowledgeItem.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    memory_rows: list[Memory] = []
    remaining = limit - len(knowledge_rows)
    if remaining > 0:
        memory_rows = list(
            (
                await session.execute(
                    select(Memory)
                    .where(
                        Memory.tenant_id == tenant_id,
                        Memory.status == "active",
                        Memory.embedding.is_(None),
                        (Memory.expires_at.is_(None)) | (Memory.expires_at > func.now()),
                    )
                    .order_by(Memory.created_at, Memory.id)
                    .limit(remaining)
                )
            )
            .scalars()
            .all()
        )
    rows = [*knowledge_rows, *memory_rows]
    if not rows:
        return 0
    try:
        vectors = await _embed(session, tenant_id, [row.content for row in rows])
    except (ValidationError, ExternalProviderError, CircuitOpenError) as exc:
        _embedding_unavailable(exc, where="backfill_pending_embeddings")
        return 0
    for row, vector in zip(rows, vectors, strict=True):
        row.embedding = vector
        if isinstance(row, KnowledgeItem):
            row.status = "indexed"
    await session.flush()
    return len(rows)


# Same pinned path the vision sweep uses on its admin connection
# (vision/indexer.py ADMIN_SEARCH_PATH): the admin role does not carry the
# app search_path, and bare names must resolve exactly as the app's do.
_ADMIN_SEARCH_PATH = "apparel, platform, public, extensions"


async def sweep_pending_embeddings(*, per_tenant_limit: int = 20) -> int:
    """Backfill pending embeddings for every tenant that can embed.

    Cross-tenant enumeration rides the admin connection (RLS hides pending
    rows from an unbound app session), restricted to tenants with a real
    embedding route — deployment AI_EMBEDDING_* settings or an active
    tenant 'embedding' model_configs row — so an unconfigured deployment
    does not log a warning per tenant per pass. Per-tenant work runs on the
    app role with the tenant GUC bound and commits per tenant; one tenant's
    provider failure leaves its rows pending and never stops the rest.
    """
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import get_settings
    from app.core.db import SessionLocal, bind_tenant

    settings = get_settings()
    deployment_configured = bool(
        (getattr(settings, "ai_embedding_model", "") or "").strip()
        and (getattr(settings, "ai_embedding_base_url", "") or "").strip()
    )
    admin_engine = create_async_engine(settings.database_url_admin)
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('search_path', :path, false)"),
                {"path": _ADMIN_SEARCH_PATH},
            )
            tenant_ids = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT DISTINCT tenant_id FROM (
                                SELECT tenant_id FROM knowledge_items
                                 WHERE status = 'pending' AND embedding IS NULL
                                UNION ALL
                                SELECT tenant_id FROM memories
                                 WHERE status = 'active' AND embedding IS NULL
                                   AND (expires_at IS NULL OR expires_at > now())
                            ) pending
                            WHERE :deployment_configured
                               OR EXISTS (
                                    SELECT 1 FROM model_configs mc
                                     WHERE mc.tenant_id = pending.tenant_id
                                       AND mc.alias = 'embedding'
                                       AND mc.is_active
                                  )
                            """
                        ),
                        {"deployment_configured": deployment_configured},
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await admin_engine.dispose()

    indexed = 0
    for tenant_id in tenant_ids:
        try:
            async with SessionLocal() as session:
                await bind_tenant(session, tenant_id)
                indexed += await backfill_pending_embeddings(
                    session, tenant_id, limit=per_tenant_limit
                )
                await session.commit()
        except Exception:  # noqa: BLE001 — one tenant must not stop the rest
            logger.warning("ai.embedding_backfill_sweep_failed tenant=%s", tenant_id, exc_info=True)
    if indexed:
        logger.info("ai.embedding_backfill_sweep indexed=%s tenants=%s", indexed, len(tenant_ids))
    return indexed
