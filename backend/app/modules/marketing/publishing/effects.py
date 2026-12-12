"""Effect-ledger registration for publish submits.

Every platform submit is an external side effect, so it is registered
in the existing Effect Ledger (``app.modules.effects``) with the same
lifecycle the ledger already owns: intent -> executing -> completed /
failed / ambiguous -> reconciled. The publish record is the
merchant-facing state machine; the ledger row is the cross-system
effect audit. One ledger row per publish record (the idempotency key
derives from tenant + record, stable across retries of the record).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.marketing.publishing.contracts import PublishRecord

OPERATION = "marketing.publish"

logger = logging.getLogger(__name__)


class EffectRecorder(Protocol):
    async def record_intent(self, record: PublishRecord) -> uuid.UUID: ...

    async def mark_executing(self, record: PublishRecord) -> None: ...

    async def mark_completed(self, record: PublishRecord) -> None: ...

    async def mark_failed(self, record: PublishRecord, *, reason: str) -> None: ...

    async def mark_ambiguous(self, record: PublishRecord, *, reason: str) -> None: ...

    async def reconcile_completed(self, record: PublishRecord) -> None: ...

    async def reconcile_failed(self, record: PublishRecord, *, reason: str) -> None: ...


def _arguments(record: PublishRecord) -> dict[str, Any]:
    # No caption, no credentials: the ledger proves WHAT effect was
    # intended (which record, which content fingerprint, which
    # account), the publish record holds the content itself.
    return {
        "publish_record_id": str(record.id),
        "platform": record.platform,
        "account_id": record.account_id,
        "content_hash": record.content_hash,
        "approval_hash": record.approval_hash,
        "scheduled_at": record.scheduled_at.isoformat(),
    }


class DbEffectRecorder:
    """Effect Ledger implementation (function-scope import: the one
    deliberate marketing -> effects edge, service contract only)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _service(self):  # noqa: ANN202 - avoids a module-scope cross-module import
        from app.modules.effects.service import EffectService

        return EffectService

    async def record_intent(self, record: PublishRecord) -> uuid.UUID:
        effect = await self._service().record_intent(
            self._session,
            record.tenant_id,
            operation=OPERATION,
            arguments=_arguments(record),
            workflow_id=f"marketing-publish:{record.id}",
            task_id=str(record.task_id) if record.task_id else None,
            provider=record.platform,
        )
        return effect.effect_id

    async def mark_executing(self, record: PublishRecord) -> None:
        if record.effect_id is not None:
            await self._service().mark_executing(self._session, record.tenant_id, record.effect_id)

    async def mark_completed(self, record: PublishRecord) -> None:
        if record.effect_id is not None:
            await self._service().mark_completed(
                self._session,
                record.tenant_id,
                record.effect_id,
                result={"status": record.status.value},
                provider_reference=record.provider_post_id,
            )

    async def mark_failed(self, record: PublishRecord, *, reason: str) -> None:
        if record.effect_id is not None:
            await self._service().mark_failed(
                self._session,
                record.tenant_id,
                record.effect_id,
                error_details={"reason": reason},
            )

    async def _effect_status(self, record: PublishRecord) -> str | None:
        if record.effect_id is None:
            return None
        effect = await self._service().get(
            self._session, record.tenant_id, record.effect_id
        )
        return effect.status

    async def mark_ambiguous(self, record: PublishRecord, *, reason: str) -> None:
        if record.effect_id is None:
            return
        # A probe/operator reconcile may already have completed the
        # effect before read-back verification contradicts the post
        # (caption mismatch / missing provider id). COMPLETED ->
        # AMBIGUOUS is not a legal ledger edge, and the completed
        # audit row must not be rewritten: the publish record carries
        # the renewed ambiguity, the ledger keeps the proven submit.
        # Raising here would strand the record mid-transition and
        # wedge every later probe on the same illegal edge.
        if await self._effect_status(record) == "COMPLETED":
            logger.warning(
                "marketing.publish effect already COMPLETED; keeping ledger "
                "row while record returns to ambiguous record=%s reason=%s",
                record.id,
                reason,
            )
            return
        await self._service().mark_ambiguous(
            self._session,
            record.tenant_id,
            record.effect_id,
            error_details={"reason": reason},
        )

    async def reconcile_completed(self, record: PublishRecord) -> None:
        if record.effect_id is None:
            return
        # Idempotent: a record that bounced PUBLISHED -> AMBIGUOUS on
        # verify read-back (effect already reconciled COMPLETED) is
        # probed again and found again; reconciling a COMPLETED
        # effect is a no-op, not a conflict.
        if await self._effect_status(record) == "COMPLETED":
            return
        await self._service().reconcile_effect(
            self._session,
            record.tenant_id,
            record.effect_id,
            resolution_status="COMPLETED",
            provider_reference=record.provider_post_id,
            result={"status": record.status.value, "reconciled": True},
        )

    async def reconcile_failed(self, record: PublishRecord, *, reason: str) -> None:
        if record.effect_id is not None:
            await self._service().reconcile_effect(
                self._session,
                record.tenant_id,
                record.effect_id,
                resolution_status="FAILED",
                error_details={"reason": reason, "reconciled": True},
            )


@dataclass
class InMemoryEffectRecorder:
    """Same lifecycle, no database. Records every call for tests."""

    calls: list[tuple[str, uuid.UUID, str | None]] = field(default_factory=list)
    _by_record: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    _status: dict[uuid.UUID, str] = field(default_factory=dict)

    async def record_intent(self, record: PublishRecord) -> uuid.UUID:
        effect_id = self._by_record.setdefault(record.id, uuid.uuid4())
        self._status.setdefault(effect_id, "PENDING")
        self.calls.append(("intent", record.id, None))
        return effect_id

    def _move(self, record: PublishRecord, verb: str, status: str, reason: str | None) -> None:
        if record.effect_id is not None:
            self._status[record.effect_id] = status
        self.calls.append((verb, record.id, reason))

    async def mark_executing(self, record: PublishRecord) -> None:
        self._move(record, "executing", "EXECUTING", None)

    async def mark_completed(self, record: PublishRecord) -> None:
        self._move(record, "completed", "COMPLETED", None)

    async def mark_failed(self, record: PublishRecord, *, reason: str) -> None:
        self._move(record, "failed", "FAILED", reason)

    async def mark_ambiguous(self, record: PublishRecord, *, reason: str) -> None:
        # Mirror DbEffectRecorder: COMPLETED never returns to AMBIGUOUS.
        if record.effect_id is not None and self._status.get(record.effect_id) == "COMPLETED":
            self.calls.append(("ambiguous_skipped_completed", record.id, reason))
            return
        self._move(record, "ambiguous", "AMBIGUOUS", reason)

    async def reconcile_completed(self, record: PublishRecord) -> None:
        if record.effect_id is not None and self._status.get(record.effect_id) == "COMPLETED":
            self.calls.append(("reconcile_completed_idempotent", record.id, None))
            return
        self._move(record, "reconcile_completed", "COMPLETED", None)

    async def reconcile_failed(self, record: PublishRecord, *, reason: str) -> None:
        self._move(record, "reconcile_failed", "FAILED", reason)

    def status_of(self, record: PublishRecord) -> str | None:
        return self._status.get(record.effect_id) if record.effect_id else None
