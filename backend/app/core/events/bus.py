"""Event bus: interface + Redis Streams implementation.

The bus is a TRANSPORT, not a source of truth. Events are first committed to
Postgres via the outbox table inside the business transaction; the relay then
forwards them here. Losing Redis means losing in-flight triggers only — we
replay from the outbox, never from Redis.

The EventBus protocol exists so the broker can later become Kafka/Redpanda
without touching the Domain.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

logger = logging.getLogger(__name__)

DLQ_SUFFIX = ".dlq"
ATTEMPTS_META_KEY = "attempts"


@dataclass
class Event:
    id: str
    stream: str
    payload: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    entry_id: str | None = None  # Redis Streams entry id, set on consume


class EventBus(Protocol):
    async def publish(
        self, stream: str, payload: dict[str, Any], meta: dict[str, Any] | None = None
    ) -> str: ...

    def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        block_ms: int | None = None,
    ) -> AsyncIterator[Event]: ...

    async def ack(self, stream: str, group: str, event: Event) -> None: ...


class RedisStreamsBus:
    def __init__(self, client: aioredis.Redis, maxlen: int = 100_000) -> None:
        self._client = client
        self._maxlen = maxlen

    async def publish(
        self, stream: str, payload: dict[str, Any], meta: dict[str, Any] | None = None
    ) -> str:
        # F9: a DLQ stream is never trimmed. MAXLEN trimming deletes the
        # oldest dead letters silently — exactly the evidence an operator
        # needs after an incident — and can delete PEL entries a consumer
        # still owes an ack for. DLQ depth is already metered; growth there
        # is an alert, not something to hide by dropping entries.
        trim = None if stream.endswith(DLQ_SUFFIX) else self._maxlen
        entry_id = await self._client.xadd(
            stream,
            {
                # The transport id is NOT an event id: it is a fresh uuid per
                # XADD, minted only so a stream entry has a stable handle.
                # It used to be called "id", which made every audit re-find
                # the C4 dedupe bug (dedupe keys on a per-publish random id).
                # The stable dedupe key is meta["outbox_id"]; readers take
                # this field only as the last-resort Event.id fallback.
                "transport_id": str(uuid.uuid4()),
                "ts": str(time.time()),
                "payload": json.dumps(payload, default=str),
                "meta": json.dumps(meta or {}, default=str),
            },
            maxlen=trim,
            approximate=True,
        )
        return entry_id

    async def _ensure_group(self, stream: str, group: str) -> None:
        try:
            await self._client.xgroup_create(stream, group, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        block_ms: int | None = None,
    ) -> AsyncIterator[Event]:
        from app.core.config import get_settings

        block_ms = block_ms if block_ms is not None else get_settings().consumer_block_ms
        await self._ensure_group(stream, group)
        while True:
            resp = await self._client.xreadgroup(
                group,
                consumer,
                {stream: ">"},
                count=10,
                block=block_ms,
            )
            for stream_name, entries in resp or []:
                for entry_id, fields in entries:
                    event = await self._decode_or_quarantine(stream_name, group, entry_id, fields)
                    if event is not None:
                        yield event

    async def ack(self, stream: str, group: str, event: Event) -> None:
        if event.entry_id is not None:
            await self._client.xack(stream, group, event.entry_id)

    async def reclaim_stale(
        self,
        stream: str,
        group: str,
        consumer: str,
        *,
        min_idle_ms: int = 60_000,
        count: int = 20,
    ) -> list[Event]:
        """XAUTOCLAIM: take over entries a crashed worker left in the PEL.

        XREADGROUP ">" only ever returns NEW entries, so an entry read by a
        worker that died before acking was stranded forever. Claiming moves
        idle entries to OUR PEL and returns them for processing; idempotent
        consumers make the possible double-processing safe.
        """
        await self._ensure_group(stream, group)
        try:
            _cursor, entries, _deleted = await self._client.xautoclaim(
                stream, group, consumer, min_idle_time=min_idle_ms, count=count
            )
        except ResponseError as exc:
            # XAUTOCLAIM needs Redis >= 6.2; degrade to "nothing to reclaim".
            if "unknown command" in str(exc).lower():
                return []
            raise
        if _deleted:
            # Entries trimmed out of the stream while still pending: their
            # events are gone from Redis (the outbox replay path is the
            # recovery). Never silent — this is the F9 loss signal.
            logger.error(
                "bus.reclaim_deleted_entries stream=%s group=%s count=%d",
                stream,
                group,
                len(_deleted),
            )
        events: list[Event] = []
        for entry_id, fields in entries or []:
            event = await self._decode_or_quarantine(stream, group, entry_id, fields)
            if event is not None:
                events.append(event)
        return events

    async def _decode_or_quarantine(
        self, stream: str, group: str, entry_id: str, fields: dict[str, Any]
    ) -> Event | None:
        """Decode one stream entry; quarantine (DLQ + ack) if undecodable.

        F5: a poison entry (corrupt JSON, non-object payload/meta) used to
        raise out of consume/reclaim forever — the entry sat in the PEL,
        every reclaim batch died on it, and entries after it were never
        reclaimed. Consumers must quarantine what they cannot decode, the
        way Slack/Stripe consumers do, and keep the loop moving. The raw
        fields ride to the DLQ so nothing is silently dropped. If the DLQ
        publish itself fails we do NOT ack: the PEL reclaim retries the
        quarantine later instead of losing the entry.
        """
        try:
            payload = json.loads(fields.get("payload", "{}"))
            meta = json.loads(fields.get("meta", "{}"))
            if not isinstance(payload, dict) or not isinstance(meta, dict):
                raise ValueError("payload/meta must be JSON objects")
        except (ValueError, TypeError) as exc:
            logger.error("bus.poison_entry stream=%s entry=%s err=%s", stream, entry_id, exc)
            try:
                await self.publish(
                    stream + DLQ_SUFFIX,
                    {
                        "raw_payload": str(fields.get("payload", ""))[:4000],
                        "raw_meta": str(fields.get("meta", ""))[:4000],
                    },
                    {
                        "dlq_reason": f"undecodable stream entry: {exc}",
                        "source_stream": stream,
                        "source_entry_id": entry_id,
                    },
                )
                await self._client.xack(stream, group, entry_id)
            except Exception:  # noqa: BLE001 — leave in PEL for reclaim retry
                logger.exception(
                    "bus.poison_quarantine_failed stream=%s entry=%s", stream, entry_id
                )
            return None
        return Event(
            # Entries written by a pre-rename relay still carry "id"; the
            # fallback keeps a mixed-version deploy reading them instead of
            # dropping to the entry id.
            id=fields.get("transport_id", fields.get("id", entry_id)),
            stream=stream,
            payload=payload,
            meta=meta,
            entry_id=entry_id,
        )

    async def send_to_dlq(self, stream: str, event: Event, reason: str) -> None:
        """Dead-letter the event with its failure history attached."""
        meta = dict(event.meta)
        meta["dlq_reason"] = reason
        meta["source_stream"] = stream
        await self.publish(stream + DLQ_SUFFIX, event.payload, meta)
