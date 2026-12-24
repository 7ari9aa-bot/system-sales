"""Knowledge base + customer memories with pgvector embeddings.

Ingest stores the row first (status pending), then tries to embed it through
the gateway's ``embedding`` alias. When no embedding model is configured —
or the provider itself fails — the item simply stays pending with no vector:
a merchant write must not fail because AI is not wired up or the provider
is having a bad day (2026-12-13: a provider 404 failed a shop-hours save).
Search embeds the query and ranks by cosine distance.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import CircuitOpenError, ExternalProviderError, NotFoundError, ValidationError
from app.modules.ai.budget import AIBudgetExhaustedError
from app.modules.ai.gateway import AIGateway
from app.modules.ai.models import KnowledgeItem, Memory
from app.modules.conversations import models as _conversations_models  # noqa: F401
from app.modules.customers import models as _customers_models  # noqa: F401

# Registering the conversations/customers tables in the shared metadata makes
# Memory's FKs (customers.id, conversations.id) resolvable in processes that
# only use the AI module.

logger = logging.getLogger(__name__)

#: Relevance floor for semantic retrieval (team2 customer P2-10): top-k by
#: cosine distance with NO floor injected irrelevant snippets/memories into
#: every turn. The default is deliberately CONSERVATIVE — cosine distance
#: 1.0 is orthogonality, so only negative-similarity rows (mathematically
#: unrelated) are dropped. A tighter floor must be tuned on labelled
#: query/snippet pairs with real embedding distances; the golden set
#: carries none and paid live evals are not approved, so no tighter
#: number is invented here. Callers that have tuned data pass
#: ``max_distance`` explicitly; distances are logged on every retrieval
#: so that tuning data accumulates from production instead of guesses.
DEFAULT_MAX_COSINE_DISTANCE = 1.0


def apply_relevance_floor(hits, *, max_distance=DEFAULT_MAX_COSINE_DISTANCE):
    """Drop ``(item, distance)`` hits past the floor; ``None`` disables it.

    Empty is a valid retrieval result: no snippet beats an irrelevant one
    riding the prompt and tempting an ungrounded reply.
    """
    if max_distance is None:
        return list(hits)
    return [(item, distance) for item, distance in hits if distance <= max_distance]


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
    except (
        ValidationError,
        ExternalProviderError,
        CircuitOpenError,
        AIBudgetExhaustedError,
    ) as exc:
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
    except (
        ValidationError,
        ExternalProviderError,
        CircuitOpenError,
        AIBudgetExhaustedError,
    ) as exc:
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
    max_distance: float | None = DEFAULT_MAX_COSINE_DISTANCE,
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
    hits = [(row[0], float(row[1])) for row in rows]
    kept = apply_relevance_floor(hits, max_distance=max_distance)
    logger.info(
        "ai.retrieval kind=knowledge hits=%s kept=%s distances=%s floor=%s",
        len(hits),
        len(kept),
        [round(d, 3) for _i, d in hits],
        max_distance,
    )
    return kept


async def retrieve_relevant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    query: str,
    customer_id: uuid.UUID | None = None,
    limit: int = 5,
    max_distance: float | None = DEFAULT_MAX_COSINE_DISTANCE,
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
        session,
        tenant_id,
        query,
        limit=limit,
        visibility="customer_facing",
        max_distance=max_distance,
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

    A memory is a child row like any other: it goes through the
    customer lock, so one written while the customer merges lands on
    the survivor (and on the survivor conversation, following the fold
    pointer), and an archived or other-tenant customer/conversation id
    is refused instead of attaching a claim to a tombstone. A
    conversation named beside a different customer is refused — recall
    must never surface one person's thread in another's context.
    """
    if customer_id is not None or conversation_id is not None:
        from app.modules.customers.service import CustomerService

        conversation = None
        if conversation_id is not None:
            conversation = (
                await session.execute(
                    select(_conversations_models.Conversation).where(
                        _conversations_models.Conversation.tenant_id == tenant_id,
                        _conversations_models.Conversation.id == conversation_id,
                    )
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise NotFoundError("المحادثة غير موجودة")
        lock_target = customer_id or (conversation.customer_id if conversation else None)
        if lock_target is not None:
            locked = await CustomerService.lock_live_customer(session, tenant_id, lock_target)
            if customer_id is not None:
                customer_id = locked.id
            if conversation is not None:
                # Re-read after the lock: a fold that committed while we
                # waited has moved the history and left its pointer.
                await session.refresh(conversation)
                seen: set[uuid.UUID] = set()
                while conversation.merged_into_conversation_id is not None:
                    if conversation.id in seen:
                        raise ValidationError("المحادثة تشير إلى نفسها عبر الدمج؛ راجع المحادثتين")
                    seen.add(conversation.id)
                    conversation = (
                        await session.execute(
                            select(_conversations_models.Conversation)
                            .where(
                                _conversations_models.Conversation.tenant_id == tenant_id,
                                _conversations_models.Conversation.id
                                == conversation.merged_into_conversation_id,
                            )
                            .execution_options(populate_existing=True)
                        )
                    ).scalar_one_or_none()
                    if conversation is None:
                        raise NotFoundError("المحادثة غير موجودة")
                if conversation.customer_id != locked.id:
                    raise ValidationError("المحادثة لا تخص هذا العميل")
                conversation_id = conversation.id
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
    max_distance: float | None = DEFAULT_MAX_COSINE_DISTANCE,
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
    hits = [(row[0], float(row[1])) for row in rows]
    kept = apply_relevance_floor(hits, max_distance=max_distance)
    logger.info(
        "ai.retrieval kind=memory hits=%s kept=%s distances=%s floor=%s",
        len(hits),
        len(kept),
        [round(d, 3) for _i, d in hits],
        max_distance,
    )
    return kept


# Provider statuses where ONE bad text can poison a whole batch (empty /
# oversized / malformed input): isolating rows can save the rest. Auth,
# config, rate-limit and 5xx failures are provider-wide — singles cannot
# fix them and would only multiply spend, so they stay batch failures.
_ISOLATABLE_ITEM_STATUSES = frozenset({400, 413, 422})

# A row the provider rejects ON ITS OWN (isolated single, 400/413/422) is
# remembered in-process and excluded from selection for a TTL. Without
# this, `limit` poison rows at the head of the oldest-first queue are
# re-sent (batch + every single) on every 15-minute pass forever, burn
# provider quota, fire the all-rejected ops alert each pass, and — since
# selection is oldest-first — permanently starve every newer row and
# every memory behind them. The TTL re-probes after a provider/config
# fix; new writes embed immediately either way, only the rejected
# backlog waits. (An edit to a remembered row re-embeds at write time
# when the provider is up; only a provider-down edit waits out the TTL
# in the backlog.) Process-local and capped like the vision indexer's
# dead-image memory; a restart simply re-probes once.
_REJECTED_ROW_TTL_SECONDS = 6 * 3600.0
_REJECTED_ROWS_LOCAL_MAX = 4096
_REJECTED_ROWS_LOCAL: dict[str, float] = {}


def _rejected_row_key(tenant_id: uuid.UUID, row_id) -> str:
    return f"{tenant_id}:{row_id}"


def _prune_rejected_rows(now: float) -> None:
    for key in [k for k, expiry in _REJECTED_ROWS_LOCAL.items() if expiry <= now]:
        del _REJECTED_ROWS_LOCAL[key]
    overflow = len(_REJECTED_ROWS_LOCAL) - _REJECTED_ROWS_LOCAL_MAX
    if overflow > 0:
        for key, _expiry in sorted(_REJECTED_ROWS_LOCAL.items(), key=lambda item: item[1])[
            :overflow
        ]:
            del _REJECTED_ROWS_LOCAL[key]


def _remember_rejected_row(tenant_id: uuid.UUID, row_id) -> None:
    now = time.monotonic()
    _REJECTED_ROWS_LOCAL[_rejected_row_key(tenant_id, row_id)] = now + _REJECTED_ROW_TTL_SECONDS
    _prune_rejected_rows(now)


def _rejected_row_ids(tenant_id: uuid.UUID) -> list[uuid.UUID]:
    now = time.monotonic()
    _prune_rejected_rows(now)
    prefix = f"{tenant_id}:"
    ids: list[uuid.UUID] = []
    for key in _REJECTED_ROWS_LOCAL:
        if key.startswith(prefix):
            try:
                ids.append(uuid.UUID(key[len(prefix) :]))
            except ValueError:
                continue
    return ids


def _provider_status(exc: Exception) -> int | None:
    details = getattr(exc, "details", None)
    if isinstance(details, dict) and details.get("status_code"):
        return int(details["status_code"])
    return None


async def backfill_pending_embeddings(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    limit: int = 20,
    deadline: float | None = None,
    _clock=time.monotonic,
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
    pending (logged by id + status, never its content), is remembered
    and excluded from selection for a TTL (see _REJECTED_ROWS_LOCAL),
    and the rest index. Knowledge and memory rows interleave in the
    batch so a knowledge backlog cannot starve memories indefinitely.

    ``deadline`` (monotonic) is HARD: it is checked before every
    provider call and each call waits only the time remaining. The
    provider transport timeout is 120s, so a deadline checked only
    between tenants let one tenant's isolation walk (batch + singles)
    block the sequential scheduler — and the 5-second auth-email
    sweepers behind it — for many minutes past the pass budget.
    """
    limit = max(int(limit), 0)
    if not limit:
        return 0
    rejected_ids = _rejected_row_ids(tenant_id)
    knowledge_stmt = select(KnowledgeItem).where(
        KnowledgeItem.tenant_id == tenant_id,
        KnowledgeItem.status == "pending",
        KnowledgeItem.embedding.is_(None),
    )
    memory_stmt = select(Memory).where(
        Memory.tenant_id == tenant_id,
        Memory.status == "active",
        Memory.embedding.is_(None),
        (Memory.expires_at.is_(None)) | (Memory.expires_at > func.now()),
    )
    if rejected_ids:
        knowledge_stmt = knowledge_stmt.where(KnowledgeItem.id.notin_(rejected_ids))
        memory_stmt = memory_stmt.where(Memory.id.notin_(rejected_ids))
    knowledge_rows = list(
        (
            await session.execute(
                knowledge_stmt.order_by(KnowledgeItem.created_at, KnowledgeItem.id).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    memory_rows = list(
        (await session.execute(memory_stmt.order_by(Memory.created_at, Memory.id).limit(limit)))
        .scalars()
        .all()
    )
    # Interleave oldest-first within each kind: neither backlog can
    # structurally starve the other when it alone exceeds the limit.
    rows: list = []
    for index in range(max(len(knowledge_rows), len(memory_rows))):
        if index < len(knowledge_rows):
            rows.append(knowledge_rows[index])
        if index < len(memory_rows):
            rows.append(memory_rows[index])
    rows = rows[:limit]
    if not rows:
        return 0

    def _apply(row, vector) -> None:
        row.embedding = vector
        if isinstance(row, KnowledgeItem):
            row.status = "indexed"
        _REJECTED_ROWS_LOCAL.pop(_rejected_row_key(tenant_id, row.id), None)

    async def _embed_bounded(texts: list[str]):
        if deadline is None:
            return await _embed(session, tenant_id, texts)
        remaining = deadline - _clock()
        if remaining <= 0:
            raise TimeoutError("embedding backfill deadline reached")
        return await asyncio.wait_for(_embed(session, tenant_id, texts), timeout=remaining)

    try:
        vectors = await _embed_bounded([row.content for row in rows])
    except TimeoutError:
        logger.info(
            "ai.embedding_backfill_deadline tenant=%s indexed=0 deferred=%s",
            tenant_id,
            len(rows),
        )
        return 0
    except (ValidationError, CircuitOpenError) as exc:
        _embedding_unavailable(exc, where="backfill_pending_embeddings")
        return 0
    except ExternalProviderError as exc:
        if _provider_status(exc) not in _ISOLATABLE_ITEM_STATUSES or len(rows) == 1:
            if len(rows) == 1 and _provider_status(exc) in _ISOLATABLE_ITEM_STATUSES:
                # The only pending row is itself unembeddable: remember
                # it, or it burns a provider call + ops alert every pass.
                _remember_rejected_row(tenant_id, rows[0].id)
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
                single = await _embed_bounded([row.content])
            except TimeoutError:
                logger.info(
                    "ai.embedding_backfill_deadline tenant=%s indexed=%s deferred=%s",
                    tenant_id,
                    indexed,
                    len(rows) - indexed - skipped,
                )
                break
            except (ValidationError, CircuitOpenError) as single_exc:
                _embedding_unavailable(single_exc, where="backfill_pending_embeddings")
                break
            except ExternalProviderError as single_exc:
                if _provider_status(single_exc) in _ISOLATABLE_ITEM_STATUSES:
                    skipped += 1
                    _remember_rejected_row(tenant_id, row.id)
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
                _remember_rejected_row(tenant_id, row.id)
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
            # Flush per row: a deadline/provider stop later in the walk
            # must not leave earlier successes unflushed in the session.
            await session.flush()
        if indexed:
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

# In-process sweep state: fair-rotation cursor (last tenant attempted),
# the negative configured-probe timestamp, and the admin-phase failure
# backoff. Process-local is enough: rotation only needs to stop the same
# tenants always going first, and a restart simply re-probes / restarts
# the rotation.
_sweep_cursor: uuid.UUID | None = None
_unconfigured_probe_at: float | None = None
# The scheduler retries a RAISING global sweeper within 60s, not after
# its 15-minute interval. An admin-connection/enumeration failure must
# therefore be caught here and backed off to the interval, or a broken
# admin URL / database blip becomes an exception + connection attempt
# every minute indefinitely.
_sweep_retry_after_at: float | None = None
_SWEEP_FAILURE_BACKOFF_SECONDS = 900.0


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
    against a HARD deadline: enumeration and every provider call wait
    only the time remaining, checked before each tenant as well; per-tenant work runs
    on the app role with the tenant GUC bound and commits per tenant, and
    one tenant's failure leaves its rows pending without stopping the
    rest.
    """
    global _sweep_cursor, _unconfigured_probe_at, _sweep_retry_after_at
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import get_settings
    from app.core.db import SessionLocal, bind_tenant

    if _sweep_retry_after_at is not None and _clock() < _sweep_retry_after_at:
        return 0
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

    async def _enumerate_tenants() -> list | None:
        # None = nothing configured anywhere (probe negative, cached);
        # a list (possibly empty) = routed tenants with pending rows.
        global _unconfigured_probe_at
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
                        return None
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
                return tenant_ids
        finally:
            await admin_engine.dispose()

    try:
        # The enumeration itself rides the pass deadline: a slow admin
        # scan must not eat the budget and then still start tenants, or
        # block the sequential sweepers behind it without bound.
        tenant_ids = await asyncio.wait_for(
            _enumerate_tenants(), timeout=max(deadline - _clock(), 0.0)
        )
    except TimeoutError:
        logger.warning("ai.embedding_backfill_sweep_enumeration_deadline")
        return 0
    except Exception:  # noqa: BLE001 — back off to the interval, see above
        _sweep_retry_after_at = _clock() + _SWEEP_FAILURE_BACKOFF_SECONDS
        logger.warning("ai.embedding_backfill_sweep_enumeration_failed", exc_info=True)
        return 0
    _sweep_retry_after_at = None
    if tenant_ids is None:
        return 0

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
                    session, tenant_id, limit=per_tenant_limit, deadline=deadline, _clock=_clock
                )
                await session.commit()
        except Exception:  # noqa: BLE001 — one tenant must not stop the rest
            logger.warning("ai.embedding_backfill_sweep_failed tenant=%s", tenant_id, exc_info=True)
    if indexed:
        logger.info("ai.embedding_backfill_sweep indexed=%s tenants=%s", indexed, attempted)
    return indexed
