"""Execution Record + UNKNOWN handling (Phase 2).

One record per intended effect, keyed by the kernel idempotency key:
PREPARED -> APPROVED -> SUBMITTED -> CONFIRMED | FAILED | UNKNOWN.

A timeout is UNKNOWN, never FAILED: the effect may have landed. While
UNKNOWN, nobody retries the effect -- the kernel runs the capability's probe
(``unknown.resolve``), the task layer schedules attempts, and only a
conclusive not-found probe marks the record FAILED/not-applied, which is the
only state from which a fresh attempt may be prepared. The model never
retries an effect and never guesses the outcome.

Shadow records are PREPARED with ``shadow=True`` and can never be submitted:
shadow produces real plans and executes nothing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from .contract import ProbeSpec
from .plan import Plan
from .unknown import ProbeOutcome, ResolutionState, resolve


class ExecutionStatus(Enum):
    PREPARED = "prepared"
    APPROVED = "approved"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"  # verified in the source system
    FAILED = "failed"  # proven not applied (or rejected before submit)
    UNKNOWN = "unknown"  # submitted, outcome unproven; probe, never retry


_ALLOWED: dict[ExecutionStatus, frozenset[ExecutionStatus]] = {
    ExecutionStatus.PREPARED: frozenset({ExecutionStatus.APPROVED, ExecutionStatus.FAILED}),
    ExecutionStatus.APPROVED: frozenset({ExecutionStatus.SUBMITTED, ExecutionStatus.FAILED}),
    ExecutionStatus.SUBMITTED: frozenset(
        {ExecutionStatus.CONFIRMED, ExecutionStatus.FAILED, ExecutionStatus.UNKNOWN}
    ),
    ExecutionStatus.UNKNOWN: frozenset({ExecutionStatus.CONFIRMED, ExecutionStatus.FAILED}),
    ExecutionStatus.CONFIRMED: frozenset(),
    ExecutionStatus.FAILED: frozenset(),
}


class ExecutionError(ValueError):
    """Illegal transition or duplicate effect; nothing was changed."""


@dataclass(frozen=True)
class ExecutionRecord:
    record_id: str
    tenant_id: str
    task_id: str
    plan_id: str
    changes_hash: str
    capability: str
    idempotency_key: str
    status: ExecutionStatus = ExecutionStatus.PREPARED
    shadow: bool = False
    approval_id: str | None = None
    probe_attempts: int = 0
    escalated: bool = False
    verified_not_applied: bool = False
    failure_reason: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def retry_allowed(self) -> bool:
        """A fresh attempt may be prepared only after verification proved the
        effect did not land. UNKNOWN/FAILED-without-proof never retries."""
        return self.status is ExecutionStatus.FAILED and self.verified_not_applied

    def _move(self, status: ExecutionStatus, now: datetime, **changes: object) -> ExecutionRecord:
        if status not in _ALLOWED[self.status]:
            raise ExecutionError(f"execution {self.status.value} -> {status.value} not allowed")
        return replace(self, status=status, updated_at=now, **changes)  # type: ignore[arg-type]


class ExecutionStore(Protocol):
    """Persistence boundary for execution records. The DB implementation
    (ai_execution_records, RLS) and the in-memory implementation must both
    honour: one record per (tenant, idempotency_key), tenant-scoped reads,
    shadow records can never be submitted. Only the surface shadow prepare
    needs is declared here; transition methods live on the implementations.
    """

    def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord: ...
    def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None: ...


@dataclass
class InMemoryExecutionStore:
    _records: dict[str, ExecutionRecord] = field(default_factory=dict)
    _by_key: dict[tuple[str, str], str] = field(default_factory=dict)

    def create(
        self, plan: Plan, *, shadow: bool = False, idempotency_key: str | None = None
    ) -> ExecutionRecord:
        # Phase 8: the live record carries its own key ("<plan key>:exec")
        # so it never collides with the shadow record on the plan key.
        effective_key = idempotency_key or plan.idempotency_key
        if not effective_key or len(effective_key) > 128:
            raise ExecutionError("idempotency_key must be 1..128 chars")
        key = (plan.tenant_id, effective_key)
        existing_id = self._by_key.get(key)
        if existing_id is not None:
            existing = self._records[existing_id]
            if existing.plan_id != plan.plan_id:
                raise ExecutionError("idempotency key already bound to a different plan")
            if (
                existing.task_id != plan.task_id
                or existing.changes_hash != plan.changes_hash
                or existing.capability != plan.capability
            ):
                raise ExecutionError("idempotency key already bound to different plan content")
            if existing.shadow != shadow:
                raise ExecutionError("idempotency key already bound to a shadow/non-shadow record")
            return existing  # same intent, same record: no duplicate effect
        record = ExecutionRecord(
            record_id=str(uuid.uuid4()),
            tenant_id=plan.tenant_id,
            task_id=plan.task_id,
            plan_id=plan.plan_id,
            changes_hash=plan.changes_hash,
            capability=plan.capability,
            idempotency_key=effective_key,
            shadow=shadow,
        )
        self._records[record.record_id] = record
        self._by_key[key] = record.record_id
        return record

    def get(self, tenant_id: str, record_id: str) -> ExecutionRecord | None:
        record = self._records.get(record_id)
        if record is None or record.tenant_id != tenant_id:
            return None
        return record

    def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> ExecutionRecord | None:
        record_id = self._by_key.get((tenant_id, idempotency_key))
        return self.get(tenant_id, record_id) if record_id is not None else None

    def list_unknown(self, tenant_id: str, *, limit: int = 100) -> tuple[ExecutionRecord, ...]:
        if not 1 <= limit <= 500:
            raise ExecutionError("list_unknown limit must be within 1..500")
        unknown = [
            r
            for r in self._records.values()
            if r.tenant_id == tenant_id and r.status is ExecutionStatus.UNKNOWN
        ]
        unknown.sort(key=lambda r: (r.updated_at, r.record_id))
        return tuple(unknown[:limit])

    def _save(self, record: ExecutionRecord) -> ExecutionRecord:
        self._records[record.record_id] = record
        return record

    def _require(self, tenant_id: str, record_id: str) -> ExecutionRecord:
        record = self.get(tenant_id, record_id)
        if record is None:
            raise ExecutionError("execution record not found for tenant")
        return record

    def mark_approved(
        self, tenant_id: str, record_id: str, approval_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        record = self._require(tenant_id, record_id)
        return self._save(
            record._move(
                ExecutionStatus.APPROVED, now or datetime.now(UTC), approval_id=approval_id
            )
        )

    def mark_submitted(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        record = self._require(tenant_id, record_id)
        if record.shadow:
            raise ExecutionError("shadow record executes nothing: submit is forbidden")
        return self._save(record._move(ExecutionStatus.SUBMITTED, now or datetime.now(UTC)))

    def mark_confirmed(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """Only after read-back verification. UNKNOWN resolves only via probe."""
        record = self._require(tenant_id, record_id)
        if record.status is ExecutionStatus.UNKNOWN:
            raise ExecutionError("UNKNOWN resolves only via a conclusive probe")
        return self._save(record._move(ExecutionStatus.CONFIRMED, now or datetime.now(UTC)))

    def mark_failed_before_submit(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        record = self._require(tenant_id, record_id)
        if record.status in (ExecutionStatus.SUBMITTED, ExecutionStatus.UNKNOWN):
            raise ExecutionError("submitted effect cannot be declared failed without a probe")
        return self._save(
            record._move(
                ExecutionStatus.FAILED,
                now or datetime.now(UTC),
                failure_reason=reason,
                verified_not_applied=True,  # never submitted => proven not applied
            )
        )

    def mark_failed_not_applied(
        self, tenant_id: str, record_id: str, reason: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """SUBMITTED -> FAILED only when the executor *proves* the effect
        did not land (e.g. domain OCC rejection before writing). This is
        not a timeout path: unproven outcomes are UNKNOWN + probe."""
        record = self._require(tenant_id, record_id)
        if record.status is not ExecutionStatus.SUBMITTED:
            raise ExecutionError("proven-not-applied applies only to SUBMITTED records")
        return self._save(
            record._move(
                ExecutionStatus.FAILED,
                now or datetime.now(UTC),
                failure_reason=reason,
                verified_not_applied=True,
            )
        )

    def mark_timeout_unknown(
        self, tenant_id: str, record_id: str, *, now: datetime | None = None
    ) -> ExecutionRecord:
        """Timeout after submit = UNKNOWN. Verify before any retry, always."""
        record = self._require(tenant_id, record_id)
        return self._save(record._move(ExecutionStatus.UNKNOWN, now or datetime.now(UTC)))

    def apply_probe(
        self,
        tenant_id: str,
        record_id: str,
        probe: ProbeSpec,
        outcome: ProbeOutcome,
        *,
        elapsed_seconds: int,
        now: datetime | None = None,
    ) -> ExecutionRecord:
        """Kernel-owned UNKNOWN resolution; capability defines the probe."""
        if elapsed_seconds < 0:
            raise ExecutionError("probe elapsed_seconds cannot be negative")
        record = self._require(tenant_id, record_id)
        if record.status is not ExecutionStatus.UNKNOWN:
            raise ExecutionError("probe applies only to UNKNOWN records")
        now = now or datetime.now(UTC)
        attempts = record.probe_attempts + 1
        resolution = resolve(probe, outcome, attempt=attempts, elapsed_seconds=elapsed_seconds)
        if resolution.state is ResolutionState.RESOLVED_APPLIED:
            return self._save(record._move(ExecutionStatus.CONFIRMED, now, probe_attempts=attempts))
        if resolution.state is ResolutionState.RESOLVED_NOT_APPLIED:
            return self._save(
                record._move(
                    ExecutionStatus.FAILED,
                    now,
                    probe_attempts=attempts,
                    verified_not_applied=True,
                    failure_reason="probe_conclusive_not_found",
                )
            )
        # Still UNKNOWN (maybe escalated): status does not move, retry stays
        # forbidden, merchant hears only "verifying".
        return self._save(
            replace(
                record,
                probe_attempts=attempts,
                escalated=record.escalated or resolution.escalate_ops,
                updated_at=now,
            )
        )
