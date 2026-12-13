"""DB-backed approval-request / shadow-comparison / kernel-audit stores
(FIHRIST v2 Phase 6, Team B).

Durable form of the Phase-4 runtime's parked-request, shadow-comparison,
and audit records (dataclasses in ``approval_runtime.py``), over Team A's
``AiApprovalRequest`` / ``AiShadowComparison`` / ``AiKernelAuditEvent``
models in ``kernel/models.py``. Expected columns mirror the dataclasses:

- ``AiApprovalRequest``: ``id`` (request_id), ``tenant_id``,
  ``workspace_id``, ``task_id``, ``plan_id``, ``changes_hash``,
  ``capability``, ``risk`` (``RiskLevel`` name, as ``AiPlan.risk``),
  ``kind`` (``ApprovalKind`` value), ``requested_by_user_id``, ``channel``,
  ``status`` (``ApprovalRequestStatus`` value), ``approval_id``,
  ``decided_by_user_id``, ``decided_at``, ``superseded_by_plan_id``,
  ``executed``, ``expires_at``, ``created_at``, ``updated_at``.
  Assumed constraints: PK ``id``; partial-unique live
  ``(tenant_id, plan_id)`` while status in (pending, approved).
- ``AiShadowComparison``: ``id`` (comparison_id), ``tenant_id``,
  ``plan_id``, ``changes_hash``, ``actual_hash``, ``matched``,
  ``reasons`` (JSON list of reason codes), ``compared_at``, ``executed``,
  ``created_at``, ``updated_at``. Assumed unique
  ``(tenant_id, plan_id, actual_hash)``.
- ``AiKernelAuditEvent``: ``id``, ``tenant_id``, ``event``, ``user_id``,
  ``workspace_id``, ``capability``, ``plan_id``, ``changes_hash``,
  ``request_id``, ``approval_id``, ``reasons`` (JSON list of reason
  codes), ``executed``, ``created_at``, ``updated_at``.

Same session contract as ``db_stores.py``: the caller owns the
transaction (stores flush, never commit/roll back; the only rollback is
the savepoint around an insert that loses a uniqueness race, after which
the winning row is re-read and the idempotency rules applied to it);
every operation binds the tenant GUC first (``bind_tenant``) and then
queries with an explicit ``tenant_id`` filter as an independent guard;
mutations fetch ``FOR UPDATE``; cross-tenant and malformed ids read as
"not found" (``None`` / ``()``), never as a probeable error, while
writes with malformed ids fail closed with ``ApprovalError``.

Prepare-only world: a request/comparison with ``executed=True`` is
refused on write and treated as corrupt on read -- nothing here executes
an effect, and the audit store is append-only (record + list, no update
or delete path) carrying hashes and reason codes, never operand values.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .approval import ApprovalError
from .approval_runtime import (
    ApprovalRequest,
    ApprovalRequestStatus,
    RuntimeAuditRecord,
    ShadowComparison,
)
from .contract import RiskLevel
from .db_stores import _all, _aware, _bind_tenant, _one, _require_len, _require_uuid, _try_uuid
from .models import AiApprovalRequest, AiKernelAuditEvent, AiShadowComparison
from .policy import ApprovalKind

__all__ = [
    "DbApprovalRequestStore",
    "DbKernelAuditStore",
    "DbShadowComparisonStore",
    "KernelAuditEvent",
]

_OPEN_STATUSES = (ApprovalRequestStatus.PENDING.value, ApprovalRequestStatus.APPROVED.value)

# Status machine for a parked request. Rejected/expired/superseded are
# terminal: no outgoing edge, and a same-status replay is accepted only
# with identical content (idempotent), never as an overwrite.
# REAPPROVAL_REQUIRED -> SUPERSEDED is the runtime's re-approval path
# (``supersede_with`` parks the re-prepared plan, then supersedes the
# drifted request); without it the DB store could not serve the runtime.
_TRANSITIONS: dict[ApprovalRequestStatus, frozenset[ApprovalRequestStatus]] = {
    ApprovalRequestStatus.PENDING: frozenset(
        {
            ApprovalRequestStatus.APPROVED,
            ApprovalRequestStatus.REJECTED,
            ApprovalRequestStatus.EXPIRED,
            ApprovalRequestStatus.SUPERSEDED,
            ApprovalRequestStatus.REAPPROVAL_REQUIRED,
        }
    ),
    ApprovalRequestStatus.APPROVED: frozenset(
        {
            ApprovalRequestStatus.EXPIRED,
            ApprovalRequestStatus.SUPERSEDED,
            ApprovalRequestStatus.REAPPROVAL_REQUIRED,
        }
    ),
    ApprovalRequestStatus.REAPPROVAL_REQUIRED: frozenset({ApprovalRequestStatus.SUPERSEDED}),
    ApprovalRequestStatus.REJECTED: frozenset(),
    ApprovalRequestStatus.EXPIRED: frozenset(),
    ApprovalRequestStatus.SUPERSEDED: frozenset(),
}

# The runtime's audit vocabulary (RuntimeAuditRecord). An event outside
# it is refused rather than persisted as free text.
_AUDIT_EVENTS = frozenset(
    {
        "parked",
        "approved",
        "rejected",
        "expired",
        "superseded",
        "reapproval_required",
        "shadow_recorded",
        "shadow_compared",
        "unknown",
        "probe",
        "execution_queued",
        "execution_refused",
        "execution_submitted",
        "execution_confirmed",
        "execution_failed",
        "execution_unknown",
        "execution_probe",
        "draft_reviewed",
        "draft_dismissed",
    }
)


def _require_limit(limit: int, what: str) -> None:
    if not 1 <= limit <= 500:
        raise ApprovalError(f"{what} limit must be within 1..500")


def _require_hash(value: str, field: str) -> None:
    """Hashes bind operands; anything that is not a sha256 hex digest is
    not a hash and must not be persisted where one is expected."""
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(c not in "0123456789abcdef" for c in value)
    ):
        raise ApprovalError(f"{field} must be a sha256 hex digest")


def _require_reason_codes(reasons: tuple[str, ...], field: str = "reasons") -> None:
    """Reason *codes* only (``money_or_price_changed``,
    ``next_probe_delay_seconds:5``): lowercase token characters, no
    spaces, ``=``, or JSON punctuation -- an operand value smuggled into
    a reason (``price=1000``, a customer name) is refused, so comparisons
    and audit rows can never carry operand values."""
    if len(reasons) > 32:
        raise ApprovalError(f"{field} exceeds 32 codes")
    for reason in reasons:
        if (
            not isinstance(reason, str)
            or not reason
            or len(reason) > 128
            or not reason[0].isalpha()
            or any(not (c.islower() or c.isdigit() or c in "_:-.") for c in reason)
        ):
            raise ApprovalError(f"{field} must be reason codes, not operand values: {reason!r}")


def _optional_uuid(value: str | None, field: str) -> uuid.UUID | None:
    if value is None or value == "":
        return None
    return _require_uuid(value, ApprovalError, field)


# --------------------------------------------------------------------------
# Approval request store
# --------------------------------------------------------------------------


def _validate_request(request: ApprovalRequest) -> ApprovalRequest:
    """Fail-closed shape checks; returns the request with aware UTC
    timestamps (the ``_aware`` convention) so equality is stable."""
    _require_uuid(request.request_id, ApprovalError, "request_id")
    _require_uuid(request.tenant_id, ApprovalError, "tenant_id")
    _require_uuid(request.workspace_id, ApprovalError, "workspace_id")
    _require_uuid(request.plan_id, ApprovalError, "plan_id")
    _require_uuid(request.requested_by_user_id, ApprovalError, "requested_by_user_id")
    _optional_uuid(request.approval_id, "approval_id")
    _optional_uuid(request.decided_by_user_id, "decided_by_user_id")
    _optional_uuid(request.superseded_by_plan_id, "superseded_by_plan_id")
    _require_len(request.task_id, 128, "task_id", ApprovalError)
    _require_len(request.capability, 128, "capability", ApprovalError)
    _require_len(request.channel, 32, "channel", ApprovalError)
    if not request.task_id or not request.capability or not request.channel:
        raise ApprovalError("task_id, capability and channel are required")
    _require_hash(request.changes_hash, "changes_hash")
    if request.executed:
        raise ApprovalError("approval request executes nothing: executed must be False")
    if request.risk not in (RiskLevel.L3_INTERNAL_WRITE, RiskLevel.L4_EXTERNAL_OR_MONEY):
        raise ApprovalError(f"risk {request.risk.name} does not take an approval request")
    if request.kind is ApprovalKind.NONE:
        raise ApprovalError("an approval request must carry an approval kind")
    if request.risk is RiskLevel.L4_EXTERNAL_OR_MONEY and request.kind is not ApprovalKind.EXPLICIT:
        raise ApprovalError("l4_requires_explicit_approval")
    created_at = _aware(request.created_at)
    expires_at = _aware(request.expires_at)
    decided_at = _aware(request.decided_at) if request.decided_at is not None else None
    if expires_at <= created_at:
        raise ApprovalError("request expiry must be after creation")
    if decided_at is not None and decided_at < created_at:
        raise ApprovalError("request decision cannot predate the request")
    if request.superseded_by_plan_id and request.superseded_by_plan_id == request.plan_id:
        raise ApprovalError("a request cannot be superseded by its own plan")
    status = request.status
    if status is ApprovalRequestStatus.PENDING:
        if request.approval_id or request.decided_by_user_id or decided_at:
            raise ApprovalError("a pending request carries no decision")
        if request.superseded_by_plan_id:
            raise ApprovalError("a pending request is not superseded")
    elif status in (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REJECTED):
        if not request.approval_id or not request.decided_by_user_id or decided_at is None:
            raise ApprovalError("a decided request must name its approval, decider and time")
        if request.superseded_by_plan_id:
            raise ApprovalError("a decided request is not superseded")
    elif status is ApprovalRequestStatus.SUPERSEDED:
        if not request.superseded_by_plan_id:
            raise ApprovalError("a superseded request must name the superseding plan")
    return replace(request, created_at=created_at, expires_at=expires_at, decided_at=decided_at)


def _request_to_row(request: ApprovalRequest) -> AiApprovalRequest:
    return AiApprovalRequest(
        id=_require_uuid(request.request_id, ApprovalError, "request_id"),
        tenant_id=_require_uuid(request.tenant_id, ApprovalError, "tenant_id"),
        workspace_id=_require_uuid(request.workspace_id, ApprovalError, "workspace_id"),
        task_id=request.task_id,
        plan_id=_require_uuid(request.plan_id, ApprovalError, "plan_id"),
        changes_hash=request.changes_hash,
        capability=request.capability,
        risk=request.risk.name,
        kind=request.kind.value,
        requested_by_user_id=_require_uuid(
            request.requested_by_user_id, ApprovalError, "requested_by_user_id"
        ),
        channel=request.channel,
        status=request.status.value,
        approval_id=_optional_uuid(request.approval_id, "approval_id"),
        decided_by_user_id=_optional_uuid(request.decided_by_user_id, "decided_by_user_id"),
        decided_at=request.decided_at,
        superseded_by_plan_id=_optional_uuid(
            request.superseded_by_plan_id, "superseded_by_plan_id"
        ),
        executed=False,
        expires_at=request.expires_at,
        created_at=request.created_at,
        updated_at=request.created_at,
    )


def _row_to_request(row: AiApprovalRequest) -> ApprovalRequest:
    try:
        risk = RiskLevel[row.risk]
        kind = ApprovalKind(row.kind)
        status = ApprovalRequestStatus(row.status)
    except (KeyError, ValueError) as exc:
        raise ApprovalError(f"stored approval request {row.id} is corrupt: {exc}") from exc
    if row.executed:
        raise ApprovalError(f"stored approval request {row.id} is corrupt: executed")
    return ApprovalRequest(
        request_id=str(row.id),
        tenant_id=str(row.tenant_id),
        workspace_id=str(row.workspace_id),
        task_id=row.task_id,
        plan_id=str(row.plan_id),
        changes_hash=row.changes_hash,
        capability=row.capability,
        risk=risk,
        kind=kind,
        requested_by_user_id=str(row.requested_by_user_id),
        channel=row.channel,
        status=status,
        created_at=_aware(row.created_at),
        expires_at=_aware(row.expires_at),
        approval_id=str(row.approval_id) if row.approval_id else None,
        decided_by_user_id=str(row.decided_by_user_id) if row.decided_by_user_id else None,
        decided_at=_aware(row.decided_at) if row.decided_at is not None else None,
        superseded_by_plan_id=(
            str(row.superseded_by_plan_id) if row.superseded_by_plan_id else None
        ),
        executed=False,
    )


# Fields fixed at park time; a transition put that changes any of them is
# a different request wearing the same id, never an update.
_IMMUTABLE_REQUEST_FIELDS = (
    "tenant_id",
    "workspace_id",
    "task_id",
    "plan_id",
    "changes_hash",
    "capability",
    "risk",
    "kind",
    "requested_by_user_id",
    "channel",
    "created_at",
    "expires_at",
    "executed",
)


class DbApprovalRequestStore:
    """``AiApprovalRequest``-backed store: one live request per plan,
    status only along the guarded edges, content immutable once parked."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch(
        self, tenant_id: uuid.UUID, request_id: uuid.UUID, *, for_update: bool = False
    ) -> AiApprovalRequest | None:
        stmt = select(AiApprovalRequest).where(
            AiApprovalRequest.tenant_id == tenant_id, AiApprovalRequest.id == request_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await _one(self._session, stmt)  # type: ignore[return-value]

    async def _fetch_live_for_plan(
        self, tenant_id: uuid.UUID, plan_id: uuid.UUID, *, for_update: bool = False
    ) -> AiApprovalRequest | None:
        stmt = select(AiApprovalRequest).where(
            AiApprovalRequest.tenant_id == tenant_id,
            AiApprovalRequest.plan_id == plan_id,
            AiApprovalRequest.status.in_(_OPEN_STATUSES),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await _one(self._session, stmt)  # type: ignore[return-value]

    @staticmethod
    def _same_park(existing: ApprovalRequest, request: ApprovalRequest) -> bool:
        """Same parked intent under a different request id (a re-park race):
        everything fixed at park time matches except the id and the park
        instant; the stored request is the request."""
        return all(
            getattr(existing, field) == getattr(request, field)
            for field in _IMMUTABLE_REQUEST_FIELDS
            if field != "created_at"
        )

    async def _apply_existing(
        self, row: AiApprovalRequest, request: ApprovalRequest
    ) -> ApprovalRequest:
        """Transition guard over the locked row. Same status + identical
        content is an idempotent replay; anything else must follow an
        allowed edge with immutable fields intact and decision fields
        only ever added, never cleared or rewritten."""
        existing = _row_to_request(row)
        if existing == request:
            return existing
        for field in _IMMUTABLE_REQUEST_FIELDS:
            if getattr(existing, field) != getattr(request, field):
                raise ApprovalError(f"approval request {field} is immutable once parked (conflict)")
        if request.status not in _TRANSITIONS[existing.status]:
            raise ApprovalError(
                f"approval request is {existing.status.value}; "
                f"transition to {request.status.value} refused"
            )
        # Decision fields are monotonic: once recorded they never clear
        # or change, and they are added only by the transition that
        # creates them (decide adds approval/decider/time; supersede
        # adds the superseding plan; expire/reapproval add nothing).
        for field in ("approval_id", "decided_by_user_id", "decided_at", "superseded_by_plan_id"):
            old, new = getattr(existing, field), getattr(request, field)
            if old is not None and new != old:
                raise ApprovalError(f"approval request {field} cannot be rewritten")
            if old is None and new is not None:
                allowed = (
                    field == "superseded_by_plan_id"
                    and request.status is ApprovalRequestStatus.SUPERSEDED
                ) or (
                    field != "superseded_by_plan_id"
                    and request.status
                    in (ApprovalRequestStatus.APPROVED, ApprovalRequestStatus.REJECTED)
                )
                if not allowed:
                    raise ApprovalError(
                        f"approval request {field} cannot appear on "
                        f"transition to {request.status.value}"
                    )
        row.status = request.status.value
        row.approval_id = _optional_uuid(request.approval_id, "approval_id")
        row.decided_by_user_id = _optional_uuid(request.decided_by_user_id, "decided_by_user_id")
        row.decided_at = request.decided_at
        row.superseded_by_plan_id = _optional_uuid(
            request.superseded_by_plan_id, "superseded_by_plan_id"
        )
        row.updated_at = datetime.now(UTC)
        # Capture before flush: TimestampMixin.updated_at
        # onupdate=func.now() can expire the attribute after flush;
        # reading it back synchronously raises MissingGreenlet in
        # async context.
        result = _row_to_request(row)
        await self._session.flush()
        return result

    async def put(self, request: ApprovalRequest) -> ApprovalRequest:
        request = _validate_request(request)
        tenant_id = _require_uuid(request.tenant_id, ApprovalError, "tenant_id")
        request_id = _require_uuid(request.request_id, ApprovalError, "request_id")
        plan_id = _require_uuid(request.plan_id, ApprovalError, "plan_id")
        await _bind_tenant(self._session, tenant_id, ApprovalError, write=True)
        existing = await self._fetch(tenant_id, request_id, for_update=True)
        if existing is not None:
            return await self._apply_existing(existing, request)
        if request.status is not ApprovalRequestStatus.PENDING:
            # A request is born pending; decided/terminal states are
            # reached by transition over the locked row, never inserted
            # (an inserted approval would bypass the lifecycle entirely).
            raise ApprovalError("a new approval request starts pending")
        live = await self._fetch_live_for_plan(tenant_id, plan_id, for_update=True)
        if live is not None:
            stored = _row_to_request(live)
            if self._same_park(stored, request):
                return stored  # idempotent park: one live request per plan
            raise ApprovalError("plan already has a live approval request with different content")
        row = _request_to_row(request)
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            # Lost a race (same id, same live plan, or a cross-tenant id
            # RLS hid from us). Re-read tenant-scoped and apply the same
            # rules; if nothing of ours is there, fail closed without
            # revealing whose row it was.
            existing = await self._fetch(tenant_id, request_id, for_update=True)
            if existing is not None:
                return await self._apply_existing(existing, request)
            live = await self._fetch_live_for_plan(tenant_id, plan_id, for_update=True)
            if live is not None and self._same_park(_row_to_request(live), request):
                return _row_to_request(live)
            raise ApprovalError("approval request insert conflicted with an existing row") from None
        return _row_to_request(row)

    async def get(self, tenant_id: str, request_id: str) -> ApprovalRequest | None:
        tenant = _try_uuid(tenant_id)
        request = _try_uuid(request_id)
        if tenant is None or request is None:
            return None
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        row = await self._fetch(tenant, request)
        return _row_to_request(row) if row is not None else None

    async def for_plan(self, tenant_id: str, plan_id: str) -> ApprovalRequest | None:
        """The plan's current request: the most recently parked one (a
        terminal request stays history; a re-park after it is current)."""
        tenant = _try_uuid(tenant_id)
        plan = _try_uuid(plan_id)
        if tenant is None or plan is None:
            return None
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        stmt = (
            select(AiApprovalRequest)
            .where(AiApprovalRequest.tenant_id == tenant, AiApprovalRequest.plan_id == plan)
            .order_by(AiApprovalRequest.created_at.desc(), AiApprovalRequest.id.desc())
            .limit(1)
        )
        row = await _one(self._session, stmt)
        return _row_to_request(row) if row is not None else None  # type: ignore[arg-type]

    async def list_open(self, tenant_id: str, *, limit: int = 100) -> tuple[ApprovalRequest, ...]:
        """Bounded open (pending/approved) listing, soonest expiry first;
        the bound and order are in SQL, not applied after loading."""
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        _require_limit(limit, "list_open")
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        stmt = (
            select(AiApprovalRequest)
            .where(
                AiApprovalRequest.tenant_id == tenant,
                AiApprovalRequest.status.in_(_OPEN_STATUSES),
            )
            .order_by(AiApprovalRequest.expires_at, AiApprovalRequest.id)
            .limit(limit)
        )
        return tuple(_row_to_request(row) for row in await _all(self._session, stmt))

    async def list_due(
        self, tenant_id: str, now: datetime, limit: int = 100
    ) -> tuple[ApprovalRequest, ...]:
        """Open requests whose window has passed (``expires_at <= now``),
        soonest first, bounded in SQL -- the expiry sweep's work list.
        Listing moves nothing; expiring is a ``put`` transition."""
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        _require_limit(limit, "list_due")
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        stmt = (
            select(AiApprovalRequest)
            .where(
                AiApprovalRequest.tenant_id == tenant,
                AiApprovalRequest.status.in_(_OPEN_STATUSES),
                AiApprovalRequest.expires_at <= _aware(now),
            )
            .order_by(AiApprovalRequest.expires_at, AiApprovalRequest.id)
            .limit(limit)
        )
        return tuple(_row_to_request(row) for row in await _all(self._session, stmt))


# --------------------------------------------------------------------------
# Shadow comparison store
# --------------------------------------------------------------------------


def _validate_comparison(comparison: ShadowComparison) -> ShadowComparison:
    _require_uuid(comparison.comparison_id, ApprovalError, "comparison_id")
    _require_uuid(comparison.tenant_id, ApprovalError, "tenant_id")
    _require_uuid(comparison.plan_id, ApprovalError, "plan_id")
    _require_hash(comparison.changes_hash, "changes_hash")
    _require_hash(comparison.actual_hash, "actual_hash")
    if comparison.executed:
        raise ApprovalError("shadow comparison executes nothing: executed must be False")
    _require_reason_codes(comparison.reasons)
    if comparison.matched != (not comparison.reasons):
        raise ApprovalError("matched is true exactly when there are no diff reasons")
    # Canonical reason order (the runtime records sorted unique codes), so
    # an idempotent replay compares equal regardless of caller ordering.
    return replace(
        comparison,
        reasons=tuple(sorted(set(comparison.reasons))),
        compared_at=_aware(comparison.compared_at),
    )


def _comparison_to_row(comparison: ShadowComparison) -> AiShadowComparison:
    return AiShadowComparison(
        id=_require_uuid(comparison.comparison_id, ApprovalError, "comparison_id"),
        tenant_id=_require_uuid(comparison.tenant_id, ApprovalError, "tenant_id"),
        plan_id=_require_uuid(comparison.plan_id, ApprovalError, "plan_id"),
        changes_hash=comparison.changes_hash,
        actual_hash=comparison.actual_hash,
        matched=comparison.matched,
        reasons=list(comparison.reasons),
        compared_at=comparison.compared_at,
        executed=False,
        created_at=comparison.compared_at,
    )


def _row_to_comparison(row: AiShadowComparison) -> ShadowComparison:
    if row.executed:
        raise ApprovalError(f"stored shadow comparison {row.id} is corrupt: executed")
    return ShadowComparison(
        comparison_id=str(row.id),
        tenant_id=str(row.tenant_id),
        plan_id=str(row.plan_id),
        changes_hash=row.changes_hash,
        actual_hash=row.actual_hash,
        matched=row.matched,
        reasons=tuple(row.reasons),
        compared_at=_aware(row.compared_at),
        executed=False,
    )


class DbShadowComparisonStore:
    """``AiShadowComparison``-backed store. Comparisons are immutable
    evidence, idempotent on the unique ``(tenant, plan, actual_hash)``:
    re-comparing the same human action records once, and a different
    verdict under the same key conflicts instead of overwriting."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _fetch_by_id(
        self, tenant_id: uuid.UUID, comparison_id: uuid.UUID
    ) -> AiShadowComparison | None:
        stmt = select(AiShadowComparison).where(
            AiShadowComparison.tenant_id == tenant_id, AiShadowComparison.id == comparison_id
        )
        return await _one(self._session, stmt)  # type: ignore[return-value]

    async def _fetch_by_actual(
        self, tenant_id: uuid.UUID, plan_id: uuid.UUID, actual_hash: str
    ) -> AiShadowComparison | None:
        stmt = select(AiShadowComparison).where(
            AiShadowComparison.tenant_id == tenant_id,
            AiShadowComparison.plan_id == plan_id,
            AiShadowComparison.actual_hash == actual_hash,
        )
        return await _one(self._session, stmt)  # type: ignore[return-value]

    @staticmethod
    def _existing_or_conflict(
        existing: AiShadowComparison, comparison: ShadowComparison, *, exact_identity: bool
    ) -> ShadowComparison:
        stored = _row_to_comparison(existing)
        comparable = comparison
        if not exact_identity:
            # Unique-key replay from a racing compare: a fresh id and
            # instant, the same verdict. Identity/time are not content.
            comparable = replace(
                comparison,
                comparison_id=stored.comparison_id,
                compared_at=stored.compared_at,
            )
        if stored != comparable:
            raise ApprovalError("shadow comparison already stored with different content")
        return stored

    async def put(self, comparison: ShadowComparison) -> ShadowComparison:
        comparison = _validate_comparison(comparison)
        tenant_id = _require_uuid(comparison.tenant_id, ApprovalError, "tenant_id")
        comparison_id = _require_uuid(comparison.comparison_id, ApprovalError, "comparison_id")
        plan_id = _require_uuid(comparison.plan_id, ApprovalError, "plan_id")
        await _bind_tenant(self._session, tenant_id, ApprovalError, write=True)
        existing = await self._fetch_by_id(tenant_id, comparison_id)
        if existing is not None:
            return self._existing_or_conflict(existing, comparison, exact_identity=True)
        by_actual = await self._fetch_by_actual(tenant_id, plan_id, comparison.actual_hash)
        if by_actual is not None:
            return self._existing_or_conflict(by_actual, comparison, exact_identity=False)
        row = _comparison_to_row(comparison)
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            existing = await self._fetch_by_id(tenant_id, comparison_id)
            if existing is not None:
                return self._existing_or_conflict(existing, comparison, exact_identity=True)
            by_actual = await self._fetch_by_actual(tenant_id, plan_id, comparison.actual_hash)
            if by_actual is not None:
                return self._existing_or_conflict(by_actual, comparison, exact_identity=False)
            raise ApprovalError(
                "shadow comparison insert conflicted with an existing row"
            ) from None
        return _row_to_comparison(row)

    async def get_by_actual(
        self, tenant_id: str, plan_id: str, actual_hash: str
    ) -> ShadowComparison | None:
        tenant = _try_uuid(tenant_id)
        plan = _try_uuid(plan_id)
        if tenant is None or plan is None:
            return None
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        row = await self._fetch_by_actual(tenant, plan, actual_hash)
        return _row_to_comparison(row) if row is not None else None

    async def list_for_plan(
        self, tenant_id: str, plan_id: str, *, limit: int = 100
    ) -> tuple[ShadowComparison, ...]:
        tenant = _try_uuid(tenant_id)
        plan = _try_uuid(plan_id)
        if tenant is None or plan is None:
            return ()
        _require_limit(limit, "list_for_plan")
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        stmt = (
            select(AiShadowComparison)
            .where(AiShadowComparison.tenant_id == tenant, AiShadowComparison.plan_id == plan)
            .order_by(AiShadowComparison.compared_at, AiShadowComparison.id)
            .limit(limit)
        )
        return tuple(_row_to_comparison(row) for row in await _all(self._session, stmt))


# --------------------------------------------------------------------------
# Kernel audit store (append-only)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class KernelAuditEvent(RuntimeAuditRecord):
    """A persisted audit record: the runtime record plus its row id and
    the instant it was recorded."""

    event_id: str = ""
    created_at: datetime | None = None


def _validate_audit(record: RuntimeAuditRecord) -> RuntimeAuditRecord:
    _require_uuid(record.tenant_id, ApprovalError, "tenant_id")
    if record.event not in _AUDIT_EVENTS:
        raise ApprovalError(f"unknown kernel audit event: {record.event!r}")
    _require_len(record.capability, 128, "capability", ApprovalError)
    if any(not (c.islower() or c.isdigit() or c in "_.:-") for c in record.capability):
        raise ApprovalError("capability must be a capability name, not operand values")
    _optional_uuid(record.user_id, "user_id")
    _optional_uuid(record.workspace_id, "workspace_id")
    _optional_uuid(record.plan_id, "plan_id")
    _optional_uuid(record.request_id, "request_id")
    _optional_uuid(record.approval_id, "approval_id")
    if record.changes_hash is not None:
        _require_hash(record.changes_hash, "changes_hash")
    _require_reason_codes(record.reasons)
    return record


def _row_to_audit(row: AiKernelAuditEvent) -> KernelAuditEvent:
    return KernelAuditEvent(
        event=row.event,
        tenant_id=str(row.tenant_id),
        user_id=str(row.user_id) if row.user_id else None,
        workspace_id=str(row.workspace_id) if row.workspace_id else None,
        capability=row.capability,
        plan_id=str(row.plan_id) if row.plan_id else None,
        changes_hash=row.changes_hash,
        request_id=str(row.request_id) if row.request_id else None,
        approval_id=str(row.approval_id) if row.approval_id else None,
        reasons=tuple(row.reasons),
        executed=row.executed,
        event_id=str(row.id),
        created_at=_aware(row.created_at),
    )


class DbKernelAuditStore:
    """``AiKernelAuditEvent``-backed audit store. Append-only by
    construction: ``record`` inserts, ``list`` reads; there is no update
    or delete path. Rows carry hashes and reason codes only -- operand
    values are refused at the boundary (see ``_require_reason_codes``)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self, record: RuntimeAuditRecord, *, event_id: str | None = None
    ) -> KernelAuditEvent:
        """Append one event. ``event_id`` is an optional caller-supplied
        idempotency key: replaying the same event under the same id
        returns the stored row; different content under it conflicts."""
        record = _validate_audit(record)
        tenant_id = _require_uuid(record.tenant_id, ApprovalError, "tenant_id")
        row_id = _require_uuid(event_id, ApprovalError, "event_id") if event_id else uuid.uuid4()
        await _bind_tenant(self._session, tenant_id, ApprovalError, write=True)
        if event_id:
            existing = await self._fetch(tenant_id, row_id)
            if existing is not None:
                return self._existing_or_conflict(existing, record)
        now = datetime.now(UTC)
        row = AiKernelAuditEvent(
            id=row_id,
            tenant_id=tenant_id,
            event=record.event,
            user_id=_optional_uuid(record.user_id, "user_id"),
            workspace_id=_optional_uuid(record.workspace_id, "workspace_id"),
            capability=record.capability,
            plan_id=_optional_uuid(record.plan_id, "plan_id"),
            changes_hash=record.changes_hash,
            request_id=_optional_uuid(record.request_id, "request_id"),
            approval_id=_optional_uuid(record.approval_id, "approval_id"),
            reasons=list(record.reasons),
            executed=record.executed,
            created_at=now,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            if event_id:
                existing = await self._fetch(tenant_id, row_id)
                if existing is not None:
                    return self._existing_or_conflict(existing, record)
            raise ApprovalError("kernel audit insert conflicted with an existing row") from None
        return _row_to_audit(row)

    async def _fetch(self, tenant_id: uuid.UUID, event_id: uuid.UUID) -> AiKernelAuditEvent | None:
        stmt = select(AiKernelAuditEvent).where(
            AiKernelAuditEvent.tenant_id == tenant_id, AiKernelAuditEvent.id == event_id
        )
        return await _one(self._session, stmt)  # type: ignore[return-value]

    @staticmethod
    def _existing_or_conflict(
        existing: AiKernelAuditEvent, record: RuntimeAuditRecord
    ) -> KernelAuditEvent:
        stored = _row_to_audit(existing)
        normalized = replace(
            record,
            user_id=record.user_id or None,
            workspace_id=record.workspace_id or None,
            plan_id=record.plan_id or None,
            request_id=record.request_id or None,
            approval_id=record.approval_id or None,
        )
        comparable = KernelAuditEvent(
            **{
                field: getattr(normalized, field)
                for field in (
                    "event",
                    "tenant_id",
                    "user_id",
                    "workspace_id",
                    "capability",
                    "plan_id",
                    "changes_hash",
                    "request_id",
                    "approval_id",
                    "reasons",
                    "executed",
                )
            },
            event_id=stored.event_id,
            created_at=stored.created_at,
        )
        if stored != comparable:
            raise ApprovalError("kernel audit event_id already stored with different content")
        return stored

    async def list(
        self,
        tenant_id: str,
        *,
        limit: int = 100,
        plan_id: str | None = None,
        request_id: str | None = None,
    ) -> tuple[KernelAuditEvent, ...]:
        """Bounded chronological listing for one tenant, optionally
        narrowed to one plan/request. Malformed ids read as empty."""
        tenant = _try_uuid(tenant_id)
        if tenant is None:
            return ()
        plan = _try_uuid(plan_id) if plan_id is not None else None
        request = _try_uuid(request_id) if request_id is not None else None
        if (plan_id is not None and plan is None) or (request_id is not None and request is None):
            return ()
        _require_limit(limit, "list")
        await _bind_tenant(self._session, tenant, ApprovalError, write=False)
        stmt = select(AiKernelAuditEvent).where(AiKernelAuditEvent.tenant_id == tenant)
        if plan is not None:
            stmt = stmt.where(AiKernelAuditEvent.plan_id == plan)
        if request is not None:
            stmt = stmt.where(AiKernelAuditEvent.request_id == request)
        stmt = stmt.order_by(AiKernelAuditEvent.created_at, AiKernelAuditEvent.id).limit(limit)
        return tuple(_row_to_audit(row) for row in await _all(self._session, stmt))
