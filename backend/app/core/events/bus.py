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

DLQ_SUFFIX = ".dlq"

logger = logging.getLogger(__name__)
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
        # Review-3 F9: a DLQ stream is never MAXLEN-trimmed. Trimming deletes
        # the oldest dead letters silently — exactly the evidence an operator
        # needs after an incident. DLQ depth is metered; growth there is an
        # alert, not something to hide by dropping entries.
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

    async def heartbeat(self, name: str) -> None:
        """Stamp a pool's liveness key (Review-2 HIGH-2).

        The value is the epoch second of the beat; /platform/health reads it
        back and degrades when a pool's beat is missing or stale, so a wedged
        handler (which stops the loop that beats) is visible instead of the
        surface reading healthy. TTL is a backstop only — staleness is judged
        from the timestamp, not from key existence.
        """
        from app.core.metrics import WORKER_HEARTBEAT_PREFIX

        await self._client.set(f"{WORKER_HEARTBEAT_PREFIX}{name}", str(time.time()), ex=600)

    async def ensure_group(self, stream: str, group: str) -> None:
        """Create the consumer group at the tail if it does not exist yet.

        Called by the worker entrypoint BEFORE the outbox relay starts
        publishing (Review-2 MED-2): with groups created at ``$``, the relay
        must not publish into a stream whose group does not exist yet, or
        those entries would sit before the group's start and never deliver.
        """
        await self._ensure_group(stream, group)

    async def _ensure_group(self, stream: str, group: str, *, replay: bool = False) -> None:
        # Review-2 MED-2: a NEW group starts at the tail ("$"), never at
        # "0". Creating a group at "0" on an existing stream replays up to
        # maxlen (100k) historical entries, and inbox dedupe is per consumer
        # name — a new consumer has no markers, so old email/push/message
        # effects would re-fire. Full-history replay stays available only as
        # an explicit opt-in for a deliberate backfill.
        try:
            await self._client.xgroup_create(
                stream, group, id="0" if replay else "$", mkstream=True
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def _decode_entry(
        self, stream_name: str, entry_id: str, fields: dict[str, Any]
    ) -> Event | None:
        """Decode one stream entry; None means malformed (caller dead-letters).

        A non-JSON payload/meta used to raise inside the consume generator:
        the pool loop crashed, slept, reconnected — and the poison entry sat
        in the PEL forever, re-crashing every reclaim batch it headed and
        blocking the stranded entries behind it. Malformed is a permanent
        failure of that one entry, never of the pool.
        """
        try:
            payload = json.loads(fields.get("payload", "{}"))
            meta = json.loads(fields.get("meta", "{}"))
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(payload, dict) or not isinstance(meta, dict):
            return None
        return Event(
            id=fields.get("transport_id", fields.get("id", entry_id)),
            stream=stream_name,
            payload=payload,
            meta=meta,
            entry_id=entry_id,
        )

    async def _dead_letter_malformed(
        self, stream: str, group: str, entry_id: str, fields: dict[str, Any]
    ) -> None:
        """Move a malformed entry to <stream>.dlq (raw fields kept) and ack it."""
        logger.error(
            "bus.malformed_entry stream=%s group=%s entry=%s — dead-lettering",
            stream,
            group,
            entry_id,
        )
        raw = {str(k): str(v) for k, v in fields.items()}
        reason = "malformed entry: payload/meta is not a JSON object"
        try:
            meta = json.loads(raw.get("meta", "{}"))
        except json.JSONDecodeError:
            meta = None
        if isinstance(meta, dict):
            meta["dlq_reason"] = reason
            meta["source_stream"] = stream
            raw["meta"] = json.dumps(meta)
        else:
            raw["dlq_reason"] = reason
        # No MAXLEN on the DLQ (Review-3 F9, same rule as publish()).
        await self._client.xadd(stream + DLQ_SUFFIX, raw)
        await self._client.xack(stream, group, entry_id)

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
                    event = self._decode_entry(stream_name, entry_id, fields)
                    if event is None:
                        await self._dead_letter_malformed(stream_name, group, entry_id, fields)
                        continue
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
            # Entries trimmed out of the stream while still pending: gone
            # from Redis (outbox replay is the recovery). Never silent —
            # this is the Review-3 F9 loss signal.
            logger.error(
                "bus.reclaim_deleted_entries stream=%s group=%s count=%d",
                stream,
                group,
                len(_deleted),
            )
        events: list[Event] = []
        for entry_id, fields in entries or []:
            event = self._decode_entry(stream, entry_id, fields)
            if event is None:
                await self._dead_letter_malformed(stream, group, entry_id, fields)
                continue
            events.append(event)
        return events

    async def send_to_dlq(self, stream: str, event: Event, reason: str) -> None:
        """Dead-letter the event with its failure history attached."""
        meta = dict(event.meta)
        meta["dlq_reason"] = reason
        meta["source_stream"] = stream
        await self.publish(stream + DLQ_SUFFIX, event.payload, meta)
