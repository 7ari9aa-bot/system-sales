"""Brand Marketing catalog-event worker: bursts in, one initiative out.

Consumes ``marketing.events`` — the relay's fan-out of catalog/pricing/
inventory/offers events plus this consumer's own ``marketing.catalog_batch.*``
flush triggers (staged directly on the stream, ``not_before``-paced). All
batching logic lives in
:mod:`app.modules.marketing.catalog_event_consumer`; this pool is the thin
stream shell, same shape as the settings/automation consumers.

Behind ``marketing_catalog_events_enabled`` (default off): with the flag off
every event is acked-and-skipped, so deploying this pool changes nothing
until HAMED turns the flag on. Dedup is layered — the StreamWorker inbox
claim first, the batch_events unique constraint underneath it.
"""

from __future__ import annotations

import logging

from app.core import db as _db
from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import ValidationError
from app.core.events.bus import Event
from app.core.events.outbox import MARKETING_STREAM
from app.core.events.schemas import deserialize_event
from app.modules.marketing.catalog_event_consumer import (
    CATALOG_EVENT_TYPES,
    flush_catalog_batch,
    ingest_catalog_event,
)
from app.workers.base import StreamWorker, defer_unless_tenant_allows

logger = logging.getLogger(__name__)


class MarketingCatalogWorker(StreamWorker):
    stream = MARKETING_STREAM
    group = "marketing-catalog-consumers"
    name = "marketing-catalog-consumer"

    async def handle(self, event: Event) -> None:
        if not get_settings().marketing_catalog_events_enabled:
            return  # flag off: ack-and-skip, the path stays inert
        try:
            envelope = deserialize_event(event)
        except (ValidationError, KeyError, TypeError, ValueError):
            logger.warning("marketing_catalog.event_without_envelope id=%s", event.id)
            return
        if envelope.type not in CATALOG_EVENT_TYPES and (
            envelope.type != "marketing.catalog_batch.flush"
        ):
            return  # e.g. our own .ready signal — downstream's to consume
        tenant_id = envelope.tenant_id
        # Access through the module (not a module-level import) so tests can
        # monkeypatch app.core.db.get_sessionmaker, like settings_consumer.
        session_factory = _db.get_sessionmaker()
        async with session_factory() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                await defer_unless_tenant_allows(session, tenant_id, "allows_automation")
                if envelope.type == "marketing.catalog_batch.flush":
                    outcome = await flush_catalog_batch(
                        session, tenant_id, envelope.aggregate_id
                    )
                else:
                    outcome = await ingest_catalog_event(session, envelope)
                logger.info(
                    "marketing_catalog.handled type=%s tenant=%s outcome=%s",
                    envelope.type,
                    tenant_id,
                    outcome,
                )
