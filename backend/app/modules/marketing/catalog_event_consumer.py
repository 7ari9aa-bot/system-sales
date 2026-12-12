"""Marketing catalog-event consumer: dedup + debounce + batching.

Catalog mutations stage outbox events in their own transaction; the relay
fans them to ``marketing.events``; this service is what the worker calls per
event. The contract it keeps:

- **One initiative per burst, not per event.** Events collect into the
  tenant/workspace's single ``collecting`` batch. The batch flushes after
  ``marketing_catalog_batch_quiet_seconds`` with no new event (debounce), and
  never collects longer than ``marketing_catalog_batch_max_seconds`` — so a
  200-product import is one ``marketing.catalog_batch.ready``, and a shop
  that edits products all day still gets initiatives, just windowed.
- **Dedup is durable, not best-effort.** ``(tenant_id, outbox_event_id)`` is
  unique in ``marketing_catalog_batch_events``; a redelivery (relay reclaim,
  inbox fail-open) inserts nothing and changes nothing.
- **The flush trigger is durable too.** Opening a window stages a
  ``marketing.catalog_batch.flush`` outbox event with ``not_before`` at the
  flush instant (the campaign worker's pacing pattern) — no in-process
  timer, so a worker restart loses nothing. If more events pushed the
  window out, the flush handler re-stages itself at the new instant; if the
  flush event is ever lost entirely, the next catalog event finalizes the
  overdue window inline before opening a new one (self-healing, no
  scheduler dependency).
- **Flag-gated.** Behind ``marketing_catalog_events_enabled`` (default
  off): with the flag off the worker acks-and-skips and producers stage
  nothing, so the whole path is inert until HAMED turns it on.

Services never commit: every function runs in the caller's transaction.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.events.schemas import EventEnvelope
from app.core.events.writer import add_outbox_event
from app.modules.marketing.catalog_event_models import (
    ZERO_WORKSPACE_KEY,
    MarketingCatalogBatch,
    MarketingCatalogBatchEvent,
)

logger = logging.getLogger(__name__)

#: The event types this consumer batches (the relay's marketing fan-out set).
CATALOG_EVENT_TYPES = frozenset(
    {
        "catalog.product.created",
        "catalog.product.updated",
        "catalog.product.media_added",
        "pricing.price_changed",
        "inventory.stock_changed",
        "offers.started",
        "offers.ended",
    }
)

#: Ids carried in the ready summary. A bigger burst is counted exactly and
#: flagged truncated — the batch_events rows remain the full evidence.
_SUMMARY_ID_CAP = 1000


def _json_safe(value: object) -> object:
    """Envelope payloads restore Decimal/UUID/datetime types; JSONB cannot
    store them. Money becomes its exact string form, never a float."""
    from decimal import Decimal

    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(item) for item in value]
    return value


def _windows() -> tuple[timedelta, timedelta]:
    settings = get_settings()
    quiet = timedelta(seconds=max(1, settings.marketing_catalog_batch_quiet_seconds))
    max_seconds = max(quiet.total_seconds(), settings.marketing_catalog_batch_max_seconds)
    maximum = timedelta(seconds=max_seconds)
    return quiet, maximum


def _aware(value: datetime) -> datetime:
    """DB round-trips may drop tzinfo (sqlite); stored instants are UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _flush_instant(batch: MarketingCatalogBatch) -> datetime:
    quiet, maximum = _windows()
    return min(_aware(batch.last_event_at) + quiet, _aware(batch.window_started_at) + maximum)


async def _collecting_batch(
    session: AsyncSession, tenant_id: uuid.UUID, workspace_key: str
) -> MarketingCatalogBatch | None:
    query = select(MarketingCatalogBatch).where(
        MarketingCatalogBatch.tenant_id == tenant_id,
        MarketingCatalogBatch.workspace_key == workspace_key,
        MarketingCatalogBatch.status == "collecting",
    )
    # Row lock serializes concurrent events into the same window on Postgres;
    # sqlite (unit tests) has no row locks and runs single-writer anyway.
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def _stage_flush(session: AsyncSession, batch: MarketingCatalogBatch) -> None:
    """Stage the durable flush trigger at the batch's flush instant."""
    staged = await add_outbox_event(
        session,
        aggregate_type="marketing",
        aggregate_id=batch.id,
        event_type="marketing.catalog_batch.flush",
        tenant_id=batch.tenant_id,
        workspace_id=batch.workspace_id,
        producer="marketing-catalog-consumer",
        payload={"batch_id": str(batch.id)},
    )
    staged.not_before = batch.flush_after
    await session.flush()


async def _open_batch(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None,
    workspace_key: str,
    now: datetime,
) -> MarketingCatalogBatch:
    batch = MarketingCatalogBatch(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        workspace_key=workspace_key,
        status="collecting",
        window_started_at=now,
        last_event_at=now,
        flush_after=now,
        event_count=0,
    )
    batch.flush_after = _flush_instant(batch)
    try:
        async with session.begin_nested():
            session.add(batch)
            await session.flush()
    except IntegrityError:
        # Lost the race to open the window: the partial unique index kept
        # exactly one collecting batch — join the winner's window instead.
        winner = await _collecting_batch(session, tenant_id, workspace_key)
        if winner is None:  # pragma: no cover - winner flushed between checks
            raise
        return winner
    await _stage_flush(session, batch)
    return batch


def _summarize(events: list[MarketingCatalogBatchEvent]) -> dict:
    counts: dict[str, int] = {}
    product_ids: list[str] = []
    variant_ids: list[str] = []
    offer_ids: list[str] = []
    seen: set[tuple[str, str]] = set()

    def collect(bucket: list[str], kind: str, value: object) -> None:
        if not value:
            return
        key = (kind, str(value))
        if key in seen:
            return
        seen.add(key)
        if len(bucket) < _SUMMARY_ID_CAP:
            bucket.append(str(value))

    for event in events:
        counts[event.event_type] = counts.get(event.event_type, 0) + 1
        payload = event.payload or {}
        collect(product_ids, "product", payload.get("product_id"))
        collect(variant_ids, "variant", payload.get("variant_id"))
        collect(offer_ids, "offer", payload.get("discount_rule_id"))
    return {
        "event_count": len(events),
        "counts_by_type": counts,
        "product_ids": product_ids,
        "variant_ids": variant_ids,
        "offer_ids": offer_ids,
        "ids_truncated": (
            len([k for k in seen if k[0] == "product"]) > len(product_ids)
            or len([k for k in seen if k[0] == "variant"]) > len(variant_ids)
            or len([k for k in seen if k[0] == "offer"]) > len(offer_ids)
        ),
    }


async def finalize_batch(
    session: AsyncSession, batch: MarketingCatalogBatch, *, now: datetime
) -> dict:
    """Close a collecting batch: summary from evidence + one ready event."""
    events = list(
        (
            await session.execute(
                select(MarketingCatalogBatchEvent)
                .where(
                    MarketingCatalogBatchEvent.tenant_id == batch.tenant_id,
                    MarketingCatalogBatchEvent.batch_id == batch.id,
                )
                .order_by(MarketingCatalogBatchEvent.occurred_at)
            )
        )
        .scalars()
        .all()
    )
    summary = _summarize(events)
    # Deeper batching: coalesce the burst into opportunities, gate
    # them on readiness, apply the weekly cap, and drop approvals
    # whose claimed facts this burst just changed. All recorded in
    # the summary so the ready event carries the full picture.
    from app.modules.marketing.opportunities import (
        apply_readiness,
        classify_batch,
        invalidation_signals,
        invalidate_affected_approvals,
        plan_weekly_selection,
    )

    settings = get_settings()
    opportunities = classify_batch(
        [
            {
                "event_type": event.event_type,
                "payload": event.payload or {},
                "occurred_at": event.occurred_at,
            }
            for event in events
        ],
        low_stock_threshold=settings.marketing_opportunity_low_stock_threshold,
    )
    product_ids = []
    for opp in opportunities:
        if opp.product_id and opp.status != "suppressed":
            try:
                product_ids.append(uuid.UUID(opp.product_id))
            except ValueError:
                continue
    readiness: dict = {}
    if product_ids:
        from app.modules.marketing.media_service import MarketingMediaService

        try:
            readiness = await MarketingMediaService.readiness_for_products(
                session, batch.tenant_id, product_ids
            )
        except Exception:  # noqa: BLE001 - readiness unknown = blocked, honestly
            logger.exception("marketing_catalog_batch.readiness_failed batch=%s", batch.id)
            readiness = {}
    opportunities = apply_readiness(opportunities, readiness)
    # Weekly cap against this tenant's batches flushed in the last
    # 7 days (their summaries record what was selected).
    week_ago = now - timedelta(days=7)
    prior = list(
        (
            await session.execute(
                select(MarketingCatalogBatch.summary).where(
                    MarketingCatalogBatch.tenant_id == batch.tenant_id,
                    MarketingCatalogBatch.status == "ready",
                    MarketingCatalogBatch.ready_at >= week_ago,
                    MarketingCatalogBatch.id != batch.id,
                )
            )
        )
        .scalars()
        .all()
    )
    seen_keys = frozenset(
        (opp.get("kind"), opp.get("product_id") or opp.get("offer_id") or "")
        for prior_summary in prior
        for opp in (prior_summary or {}).get("opportunities_selected") or []
    )
    selected, inventory = plan_weekly_selection(
        opportunities,
        already_selected_this_week=len(seen_keys),
        weekly_cap=settings.marketing_opportunity_weekly_cap,
        seen_keys=seen_keys,
    )
    signals = invalidation_signals(opportunities)
    invalidated = await invalidate_affected_approvals(
        session, tenant_id=batch.tenant_id, signals=signals, now=now
    )
    summary["opportunities_selected"] = [opp.to_dict() for opp in selected]
    summary["opportunities_inventory"] = [opp.to_dict() for opp in inventory]
    summary["approvals_invalidated"] = invalidated
    batch.status = "ready"
    batch.ready_at = now
    batch.event_count = len(events)
    batch.summary = summary
    await session.flush()
    await add_outbox_event(
        session,
        aggregate_type="marketing",
        aggregate_id=batch.id,
        event_type="marketing.catalog_batch.ready",
        tenant_id=batch.tenant_id,
        workspace_id=batch.workspace_id,
        producer="marketing-catalog-consumer",
        payload={
            "batch_id": str(batch.id),
            "window_started_at": batch.window_started_at.isoformat(),
            "last_event_at": batch.last_event_at.isoformat(),
            **summary,
        },
    )
    logger.info(
        "marketing_catalog_batch.ready tenant=%s batch=%s events=%s",
        batch.tenant_id,
        batch.id,
        len(events),
    )
    return summary


async def ingest_catalog_event(
    session: AsyncSession, envelope: EventEnvelope, *, now: datetime | None = None
) -> str:
    """Fold one catalog event into its batch. Returns a word:

    ``batched``   — recorded in the collecting window;
    ``duplicate`` — this outbox event was already recorded (dedup);
    ``ignored``   — not a catalog event type.
    """
    if envelope.type not in CATALOG_EVENT_TYPES:
        return "ignored"
    now = now or datetime.now(UTC)
    tenant_id = envelope.tenant_id
    workspace_id = envelope.workspace_id
    workspace_key = str(workspace_id) if workspace_id else ZERO_WORKSPACE_KEY
    raw_outbox_id = str(envelope.meta.get("outbox_id") or envelope.id)
    try:
        outbox_event_id = uuid.UUID(raw_outbox_id)
    except ValueError:
        logger.warning("marketing_catalog_event.without_stable_id type=%s", envelope.type)
        return "ignored"

    # Dedup first: a redelivery must not extend the window or double-count,
    # even if its original batch already flushed.
    seen = (
        await session.execute(
            select(MarketingCatalogBatchEvent.id).where(
                MarketingCatalogBatchEvent.tenant_id == tenant_id,
                MarketingCatalogBatchEvent.outbox_event_id == outbox_event_id,
            )
        )
    ).scalar_one_or_none()
    if seen is not None:
        return "duplicate"

    batch = await _collecting_batch(session, tenant_id, workspace_key)
    if batch is not None and _aware(batch.flush_after) <= now:
        # Overdue window whose flush trigger never landed (lost/DLQ'd):
        # finalize it here rather than stretching one initiative forever.
        await finalize_batch(session, batch, now=now)
        batch = None
    if batch is None:
        batch = await _open_batch(session, tenant_id, workspace_id, workspace_key, now)

    try:
        async with session.begin_nested():
            session.add(
                MarketingCatalogBatchEvent(
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    batch_id=batch.id,
                    outbox_event_id=outbox_event_id,
                    event_type=envelope.type,
                    aggregate_id=envelope.aggregate_id,
                    occurred_at=envelope.occurred_at,
                    payload=_json_safe(dict(envelope.payload or {})),  # type: ignore[arg-type]
                )
            )
            await session.flush()
    except IntegrityError:
        # Concurrent redelivery won the insert — the unique constraint is
        # the dedup, this event is already counted exactly once.
        return "duplicate"

    batch.event_count = (batch.event_count or 0) + 1
    if now > _aware(batch.last_event_at):
        batch.last_event_at = now
    batch.flush_after = _flush_instant(batch)
    await session.flush()
    return "batched"


async def flush_catalog_batch(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> str:
    """Handle one flush trigger. Returns a word:

    ``ready``     — window was due; batch finalized, ready event staged;
    ``deferred``  — window pushed out by newer events; flush re-staged;
    ``gone``      — batch unknown or already ready (stale trigger, no-op).
    """
    now = now or datetime.now(UTC)
    query = select(MarketingCatalogBatch).where(
        MarketingCatalogBatch.tenant_id == tenant_id,
        MarketingCatalogBatch.id == batch_id,
    )
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        query = query.with_for_update()
    batch = (await session.execute(query)).scalar_one_or_none()
    if batch is None or batch.status != "collecting":
        return "gone"
    if _aware(batch.flush_after) > now:
        await _stage_flush(session, batch)
        return "deferred"
    await finalize_batch(session, batch, now=now)
    return "ready"
