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
import time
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


# Provider statuses where ONE bad text can poison a whole batch (empty /
# oversized / malformed input): isolating rows can save the rest. Auth,
# config, rate-limit and 5xx failures are provider-wide — singles cannot
# fix them and would only multiply spend, so they stay batch failures.
_ISOLATABLE_ITEM_STATUSES = frozenset({400, 413, 422})


def _provider_status(exc: Exception) -> int | None:
    details = getattr(exc, "details", None)
    if isinstance(details, dict) and details.get("status_code"):
        return int(details["status_code"])
    return None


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

    A batch the provider rejects for a per-item reason (400/413/422) is
    retried row by row: one unembeddable text must not poison the other
    rows in the batch on every pass forever. The rejected row stays
    pending (logged by id + status, never its content) and the rest index.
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

    def _apply(row, vector) -> None:
        row.embedding = vector
        if isinstance(row, KnowledgeItem):
            row.status = "indexed"

    try:
        vectors = await _embed(session, tenant_id, [row.content for row in rows])
    except (ValidationError, CircuitOpenError) as exc:
        _embedding_unavailable(exc, where="backfill_pending_embeddings")
        return 0
    except ExternalProviderError as exc:
        if _provider_status(exc) not in _ISOLATABLE_ITEM_STATUSES or len(rows) == 1:
            _embedding_unavailable(exc, where="backfill_pending_embeddings")
            return 0
        # Isolate: retry each row alone so the rejected text costs only
        # itself. A provider-wide failure mid-isolation (429/5xx/auth)
        # stops the walk — the remaining rows stay pending for the next
        # pass instead of each burning a doomed call.
        indexed = 0
        skipped = 0
        for row in rows:
            try:
                single = await _embed(session, tenant_id, [row.content])
            except (ValidationError, CircuitOpenError) as single_exc:
                _embedding_unavailable(single_exc, where="backfill_pending_embeddings")
                break
            except ExternalProviderError as single_exc:
                if _provider_status(single_exc) in _ISOLATABLE_ITEM_STATUSES:
                    skipped += 1
                    logger.warning(
                        "ai.embedding_backfill_row_rejected tenant=%s row=%s "
                        "kind=%s provider_status=%s",
                        tenant_id,
                        row.id,
                        type(row).__name__,
                        _provider_status(single_exc),
                    )
                    continue
                _embedding_unavailable(single_exc, where="backfill_pending_embeddings")
                break
            if len(single) != 1:
                skipped += 1
                logger.warning(
                    "ai.embedding_backfill_row_rejected tenant=%s row=%s "
                    "kind=%s provider_status=%s",
                    tenant_id,
                    row.id,
                    type(row).__name__,
                    "vector_count_mismatch",
                )
                continue
            _apply(row, single[0])
            indexed += 1
        if indexed:
            await session.flush()
            if skipped:
                logger.warning(
                    "ai.embedding_backfill_partial tenant=%s indexed=%s rejected=%s",
                    tenant_id,
                    indexed,
                    skipped,
                )
        elif skipped:
            # Every row rejected singly: provider/config-shaped, not one
            # poison text — surface it like any provider failure.
            _embedding_unavailable(exc, where="backfill_pending_embeddings")
        return indexed
    for row, vector in zip(rows, vectors, strict=True):
        _apply(row, vector)
    await session.flush()
    return len(rows)


# Same pinned path the vision sweep uses on its admin connection
# (vision/indexer.py ADMIN_SEARCH_PATH): the admin role does not carry the
# app search_path, and bare names must resolve exactly as the app's do.
_ADMIN_SEARCH_PATH = "apparel, platform, public, extensions"

#: Hard bounds per sweep pass, independent of tenant count: global
#: sweepers run sequentially in the scheduler and the 5-second auth-email
#: sweepers sit behind this one, so a pass must end on its own clock.
SWEEP_MAX_TENANTS_PER_PASS = 25
SWEEP_PASS_BUDGET_SECONDS = 120.0
#: How long a "nothing is configured anywhere" probe is trusted before
#: re-checking. An unconfigured deployment must not open the admin
#: connection and scan pending rows every 15 minutes forever; a tenant
#: 'embedding' model_configs row added meanwhile starts backfilling
#: within this window (new writes embed immediately either way — only
#: the old pending backlog waits).
_UNCONFIGURED_PROBE_TTL_SECONDS = 1800.0

# In-process sweep state: fair-rotation cursor (last tenant attempted)
# and the negative configured-probe timestamp. Process-local is enough:
# rotation only needs to stop the same tenants always going first, and a
# restart simply re-probes / restarts the rotation.
_sweep_cursor: uuid.UUID | None = None
_unconfigured_probe_at: float | None = None


def _deployment_embedding_configured(settings) -> bool:
    return bool(
        (getattr(settings, "ai_embedding_model", "") or "").strip()
        and (getattr(settings, "ai_embedding_base_url", "") or "").strip()
    )


async def sweep_pending_embeddings(
    *,
    per_tenant_limit: int = 20,
    max_tenants: int = SWEEP_MAX_TENANTS_PER_PASS,
    pass_budget_seconds: float = SWEEP_PASS_BUDGET_SECONDS,
    _clock=time.monotonic,
) -> int:
    """Backfill pending embeddings for tenants that can embed, bounded.

    Configured check FIRST: deployment AI_EMBEDDING_* settings need no
    database at all; without them, one cheap EXISTS probe for any active
    tenant 'embedding' model_configs row decides — and a negative answer
    is cached, so an unconfigured deployment does not open the admin
    connection and scan pending rows every pass. Only then does
    cross-tenant enumeration ride the admin connection (RLS hides pending
    rows from an unbound app session), restricted to tenants with a real
    embedding route, keyset-paginated from a rotating cursor and capped
    per pass so no tenant is structurally first (or starved) and the
    enumeration itself never materialises every tenant. The pass runs
    against a deadline checked before each tenant; per-tenant work runs
    on the app role with the tenant GUC bound and commits per tenant, and
    one tenant's failure leaves its rows pending without stopping the
    rest.
    """
    global _sweep_cursor, _unconfigured_probe_at
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import get_settings
    from app.core.db import SessionLocal, bind_tenant

    settings = get_settings()
    deployment_configured = _deployment_embedding_configured(settings)
    if not deployment_configured and _unconfigured_probe_at is not None:
        if _clock() - _unconfigured_probe_at < _UNCONFIGURED_PROBE_TTL_SECONDS:
            return 0
    max_tenants = max(int(max_tenants), 0)
    if not max_tenants:
        return 0
    deadline = _clock() + max(float(pass_budget_seconds), 0.0)

    pending_sql = text(
        """
        SELECT tenant_id FROM (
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
        ) routed
        WHERE (CAST(:after AS uuid) IS NULL AND :wrap = false)
           OR (:wrap = false AND tenant_id > CAST(:after AS uuid))
           OR (:wrap = true AND tenant_id <= CAST(:after AS uuid))
        ORDER BY tenant_id
        LIMIT :row_limit
        """
    )
    admin_engine = create_async_engine(settings.database_url_admin)
    try:
        async with admin_engine.connect() as conn:
            await conn.execute(
                text("SELECT set_config('search_path', :path, false)"),
                {"path": _ADMIN_SEARCH_PATH},
            )
            if not deployment_configured:
                tenant_route_exists = bool(
                    (
                        await conn.execute(
                            text(
                                "SELECT EXISTS (SELECT 1 FROM model_configs "
                                "WHERE alias = 'embedding' AND is_active)"
                            )
                        )
                    ).scalar()
                )
                if not tenant_route_exists:
                    _unconfigured_probe_at = _clock()
                    return 0
                _unconfigured_probe_at = None
            cursor = _sweep_cursor
            tenant_ids = list(
                (
                    await conn.execute(
                        pending_sql,
                        {
                            "deployment_configured": deployment_configured,
                            "after": str(cursor) if cursor is not None else None,
                            "wrap": False,
                            "row_limit": max_tenants,
                        },
                    )
                )
                .scalars()
                .all()
            )
            if cursor is not None and len(tenant_ids) < max_tenants:
                # Wrap to the head of the rotation so tenants before the
                # cursor are reached in the same pass when room remains.
                tenant_ids += list(
                    (
                        await conn.execute(
                            pending_sql,
                            {
                                "deployment_configured": deployment_configured,
                                "after": str(cursor),
                                "wrap": True,
                                "row_limit": max_tenants - len(tenant_ids),
                            },
                        )
                    )
                    .scalars()
                    .all()
                )
    finally:
        await admin_engine.dispose()

    indexed = 0
    attempted = 0
    for tenant_id in tenant_ids:
        if _clock() >= deadline:
            logger.info(
                "ai.embedding_backfill_sweep_deadline indexed=%s attempted=%s deferred=%s",
                indexed,
                attempted,
                len(tenant_ids) - attempted,
            )
            break
        attempted += 1
        # Advance the rotation past every attempted tenant (success or
        # failure) so a permanently failing tenant cannot pin the cursor
        # and starve everyone behind it; unattempted tenants keep their
        # place at the head of the next pass.
        _sweep_cursor = tenant_id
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
        logger.info("ai.embedding_backfill_sweep indexed=%s tenants=%s", indexed, attempted)
    return indexed
