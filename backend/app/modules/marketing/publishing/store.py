"""Publish record persistence boundary.

Same shape as the kernel execution store: a protocol, a DB
implementation (``marketing_publish_records`` + events, RLS), and an
in-memory implementation with identical semantics for tests. Both
honour:

- one record per (tenant, idempotency_key);
- tenant-scoped reads (a record of another tenant reads as absent);
- optimistic concurrency: ``save`` only lands when the stored version
  still equals the version the caller read, and bumps it. This is
  what makes the SCHEDULED -> GATE_PENDING -> PUBLISHING claim
  single-winner across workers, so the adapter is called once;
- append-only events sequenced per record.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing.publishing.contracts import (
    FactSnapshot,
    IdempotencyConflictError,
    PublishEvent,
    PublishRecord,
)
from app.modules.marketing.publishing.models import (
    MarketingPublishEvent,
    MarketingPublishRecord,
)
from app.modules.marketing.publishing.states import PublishStatus


class ConcurrentUpdateError(Exception):
    """The record changed under us; the other writer owns the claim."""


class PublishStore(Protocol):
    async def create(self, record: PublishRecord) -> PublishRecord: ...

    async def get(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> PublishRecord | None: ...

    async def get_by_idempotency_key(
        self, tenant_id: uuid.UUID, idempotency_key: str
    ) -> PublishRecord | None: ...

    async def find_by_provider_post(
        self, tenant_id: uuid.UUID, platform: str, provider_post_id: str
    ) -> PublishRecord | None: ...

    async def save(self, record: PublishRecord, *, expected_version: int) -> PublishRecord: ...

    async def append_event(
        self,
        record: PublishRecord,
        event_type: str,
        *,
        from_status: PublishStatus | None,
        to_status: PublishStatus | None,
        payload: dict[str, Any] | None = None,
    ) -> PublishEvent: ...

    async def list_events(
        self, tenant_id: uuid.UUID, record_id: uuid.UUID
    ) -> list[PublishEvent]: ...

    async def list_due(
        self, tenant_id: uuid.UUID, *, now: datetime, limit: int
    ) -> list[PublishRecord]: ...


ACTIVE_STATUSES: frozenset[PublishStatus] = frozenset(
    {
        PublishStatus.SCHEDULED,
        PublishStatus.GATE_PENDING,
        PublishStatus.BLOCKED,
        PublishStatus.PUBLISHING,
        PublishStatus.PUBLISHED,
        PublishStatus.AMBIGUOUS,
    }
)


def _dedupe(existing: PublishRecord, candidate: PublishRecord) -> PublishRecord:
    if existing.request_fingerprint != candidate.request_fingerprint:
        raise IdempotencyConflictError(
            "idempotency key already bound to a different publish intent"
        )
    return existing


class InMemoryPublishStore:
    """Identical semantics, no database. Tests + shadow drills."""

    def __init__(self) -> None:
        self._records: dict[uuid.UUID, PublishRecord] = {}
        self._events: dict[uuid.UUID, list[PublishEvent]] = {}

    async def create(self, record: PublishRecord) -> PublishRecord:
        existing = await self.get_by_idempotency_key(record.tenant_id, record.idempotency_key)
        if existing is not None:
            return _dedupe(existing, record)
        for other in self._records.values():
            if (
                other.tenant_id == record.tenant_id
                and other.platform == record.platform
                and other.account_id == record.account_id
                and other.content_hash == record.content_hash
                and other.scheduled_at == record.scheduled_at
                and other.status in ACTIVE_STATUSES
            ):
                raise IdempotencyConflictError(
                    "an active publish already exists for this content, account and time"
                )
        self._records[record.id] = replace(record)
        return replace(record)

    async def get(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> PublishRecord | None:
        record = self._records.get(record_id)
        if record is None or record.tenant_id != tenant_id:
            return None
        return replace(record)

    async def get_by_idempotency_key(
        self, tenant_id: uuid.UUID, idempotency_key: str
    ) -> PublishRecord | None:
        for record in self._records.values():
            if record.tenant_id == tenant_id and record.idempotency_key == idempotency_key:
                return replace(record)
        return None

    async def find_by_provider_post(
        self, tenant_id: uuid.UUID, platform: str, provider_post_id: str
    ) -> PublishRecord | None:
        for record in self._records.values():
            if (
                record.tenant_id == tenant_id
                and record.platform == platform
                and record.provider_post_id == provider_post_id
            ):
                return replace(record)
        return None

    async def save(self, record: PublishRecord, *, expected_version: int) -> PublishRecord:
        stored = self._records.get(record.id)
        if stored is None or stored.tenant_id != record.tenant_id:
            raise ConcurrentUpdateError("publish record not found for tenant")
        if stored.version != expected_version:
            raise ConcurrentUpdateError(
                f"publish record version {stored.version} != expected {expected_version}"
            )
        saved = replace(record, version=expected_version + 1)
        self._records[record.id] = saved
        return replace(saved)

    async def append_event(
        self,
        record: PublishRecord,
        event_type: str,
        *,
        from_status: PublishStatus | None,
        to_status: PublishStatus | None,
        payload: dict[str, Any] | None = None,
    ) -> PublishEvent:
        events = self._events.setdefault(record.id, [])
        event = PublishEvent(
            record_id=record.id,
            tenant_id=record.tenant_id,
            seq=len(events) + 1,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            payload=dict(payload or {}),
        )
        events.append(event)
        return event

    async def list_events(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> list[PublishEvent]:
        if await self.get(tenant_id, record_id) is None:
            return []
        return list(self._events.get(record_id, []))

    async def list_due(
        self, tenant_id: uuid.UUID, *, now: datetime, limit: int
    ) -> list[PublishRecord]:
        due = [
            replace(r)
            for r in self._records.values()
            if r.tenant_id == tenant_id and r.next_action_at is not None and r.next_action_at <= now
        ]
        due.sort(key=lambda r: (r.next_action_at, str(r.id)))  # type: ignore[arg-type]
        return due[:limit]


def _to_domain(row: MarketingPublishRecord) -> PublishRecord:
    return PublishRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        platform=row.platform,
        account_id=row.account_id,
        idempotency_key=row.idempotency_key,
        request_fingerprint=row.request_fingerprint,
        content_hash=row.content_hash,
        caption=row.caption,
        media_format=getattr(row, "media_format", None) or "feed",
        media_urls=tuple(row.media_urls or ()),
        link=row.link,
        approved_facts=FactSnapshot.from_dict(row.approved_facts or {}),
        approval_hash=row.approval_hash,
        scheduled_at=row.scheduled_at,
        expires_at=row.expires_at,
        status=PublishStatus(row.status),
        approved_by=row.approved_by,
        approved_at=row.approved_at,
        task_id=row.task_id,
        effect_id=row.effect_id,
        provider_post_id=row.provider_post_id,
        provider_permalink=row.provider_permalink,
        provider_scheduled_at=row.provider_scheduled_at,
        submitted_at=row.submitted_at,
        published_at=row.published_at,
        verified_at=row.verified_at,
        live_verified_at=row.live_verified_at,
        attempts=row.attempts,
        probe_attempts=row.probe_attempts,
        escalated=row.escalated,
        blocked_reasons=tuple(row.blocked_reasons or ()),
        failure_reason=row.failure_reason,
        failure_proven_not_applied=row.failure_proven_not_applied,
        last_checked_at=row.last_checked_at,
        next_action_at=row.next_action_at,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _row_values(record: PublishRecord) -> dict[str, Any]:
    return {
        "platform": record.platform,
        "account_id": record.account_id,
        "idempotency_key": record.idempotency_key,
        "request_fingerprint": record.request_fingerprint,
        "content_hash": record.content_hash,
        "caption": record.caption,
        "media_format": record.media_format,
        "media_urls": list(record.media_urls),
        "link": record.link,
        "approved_facts": record.approved_facts.to_dict(),
        "approval_hash": record.approval_hash,
        "approved_by": record.approved_by,
        "approved_at": record.approved_at,
        "task_id": record.task_id,
        "effect_id": record.effect_id,
        "scheduled_at": record.scheduled_at,
        "expires_at": record.expires_at,
        "status": record.status.value,
        "provider_post_id": record.provider_post_id,
        "provider_permalink": record.provider_permalink,
        "provider_scheduled_at": record.provider_scheduled_at,
        "submitted_at": record.submitted_at,
        "published_at": record.published_at,
        "verified_at": record.verified_at,
        "live_verified_at": record.live_verified_at,
        "attempts": record.attempts,
        "probe_attempts": record.probe_attempts,
        "escalated": record.escalated,
        "blocked_reasons": list(record.blocked_reasons),
        "failure_reason": record.failure_reason,
        "failure_proven_not_applied": record.failure_proven_not_applied,
        "last_checked_at": record.last_checked_at,
        "next_action_at": record.next_action_at,
    }


class DbPublishStore:
    """Postgres implementation. Flush-only; the caller owns commits.

    The gate's ``checkpoint`` callback is where the worker commits —
    critically after the PUBLISHING claim and before the adapter call,
    so a crash cannot roll the claim back into a duplicate publish.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, record: PublishRecord) -> PublishRecord:
        existing = await self.get_by_idempotency_key(record.tenant_id, record.idempotency_key)
        if existing is not None:
            return _dedupe(existing, record)
        row = MarketingPublishRecord(
            id=record.id,
            tenant_id=record.tenant_id,
            version=record.version,
            **_row_values(record),
        )
        try:
            # Savepoint: a racing insert must not poison the caller's
            # transaction, and a racing SAME idempotency key is the
            # idempotent replay it claims to be — return the winner
            # (fingerprint-checked), never a spurious conflict.
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError as exc:
            if getattr(exc.orig, "pgcode", None) != "23505":
                raise  # an FK or other integrity fault is not this race
            existing = await self.get_by_idempotency_key(record.tenant_id, record.idempotency_key)
            if existing is not None:
                return _dedupe(existing, record)
            # Partial unique index: a second ACTIVE record for the
            # same content/account/time under a different key.
            raise IdempotencyConflictError(
                "an active publish already exists for this content, account and time"
            ) from exc
        return _to_domain(row)

    async def get(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> PublishRecord | None:
        row = await self._session.scalar(
            select(MarketingPublishRecord).where(
                MarketingPublishRecord.tenant_id == tenant_id,
                MarketingPublishRecord.id == record_id,
            )
        )
        return _to_domain(row) if row is not None else None

    async def get_by_idempotency_key(
        self, tenant_id: uuid.UUID, idempotency_key: str
    ) -> PublishRecord | None:
        row = await self._session.scalar(
            select(MarketingPublishRecord).where(
                MarketingPublishRecord.tenant_id == tenant_id,
                MarketingPublishRecord.idempotency_key == idempotency_key,
            )
        )
        return _to_domain(row) if row is not None else None

    async def find_by_provider_post(
        self, tenant_id: uuid.UUID, platform: str, provider_post_id: str
    ) -> PublishRecord | None:
        row = await self._session.scalar(
            select(MarketingPublishRecord).where(
                MarketingPublishRecord.tenant_id == tenant_id,
                MarketingPublishRecord.platform == platform,
                MarketingPublishRecord.provider_post_id == provider_post_id,
            )
        )
        return _to_domain(row) if row is not None else None

    async def save(self, record: PublishRecord, *, expected_version: int) -> PublishRecord:
        result = await self._session.execute(
            update(MarketingPublishRecord)
            .where(
                MarketingPublishRecord.tenant_id == record.tenant_id,
                MarketingPublishRecord.id == record.id,
                MarketingPublishRecord.version == expected_version,
            )
            .values(version=expected_version + 1, **_row_values(record))
            .returning(MarketingPublishRecord)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ConcurrentUpdateError(
                f"publish record {record.id} changed under us (version != {expected_version})"
            )
        await self._session.flush()
        return _to_domain(row)

    async def append_event(
        self,
        record: PublishRecord,
        event_type: str,
        *,
        from_status: PublishStatus | None,
        to_status: PublishStatus | None,
        payload: dict[str, Any] | None = None,
    ) -> PublishEvent:
        # seq derives from the record version at emission (every
        # transition bumps version first), keeping events totally
        # ordered per record like assistant_task_events.
        row = MarketingPublishEvent(
            tenant_id=record.tenant_id,
            record_id=record.id,
            seq=record.version,
            event_type=event_type,
            from_status=from_status.value if from_status else None,
            to_status=to_status.value if to_status else None,
            payload=dict(payload or {}),
        )
        self._session.add(row)
        await self._session.flush()
        return PublishEvent(
            record_id=record.id,
            tenant_id=record.tenant_id,
            seq=row.seq,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            payload=dict(payload or {}),
            created_at=row.created_at,
        )

    async def list_events(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> list[PublishEvent]:
        rows = (
            await self._session.scalars(
                select(MarketingPublishEvent)
                .where(
                    MarketingPublishEvent.tenant_id == tenant_id,
                    MarketingPublishEvent.record_id == record_id,
                )
                .order_by(MarketingPublishEvent.seq)
            )
        ).all()
        return [
            PublishEvent(
                record_id=row.record_id,
                tenant_id=row.tenant_id,
                seq=row.seq,
                event_type=row.event_type,
                from_status=PublishStatus(row.from_status) if row.from_status else None,
                to_status=PublishStatus(row.to_status) if row.to_status else None,
                payload=dict(row.payload or {}),
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def list_due(
        self, tenant_id: uuid.UUID, *, now: datetime, limit: int
    ) -> list[PublishRecord]:
        rows = (
            await self._session.scalars(
                select(MarketingPublishRecord)
                .where(
                    MarketingPublishRecord.tenant_id == tenant_id,
                    MarketingPublishRecord.next_action_at.is_not(None),
                    MarketingPublishRecord.next_action_at <= now,
                )
                .order_by(MarketingPublishRecord.next_action_at, MarketingPublishRecord.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        return [_to_domain(row) for row in rows]
