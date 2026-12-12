"""Effect Ledger service implementation (V12 Wave C §30)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.effects.models import EffectLedger
from app.modules.effects.schemas import compute_effect_idempotency_key


#: Legal lifecycle edges, mirrored in the database by
#: ``public.effect_ledger_transition`` (fe2026121210). The database is
#: the enforcement point — ``sales_app`` holds no UPDATE on
#: ``effect_ledger``, so this table only shapes the error a caller
#: sees before the function is even called. Keep the two in step:
#: EXECUTING from PENDING/EXECUTING/FAILED (submit, re-submit after a
#: proven-not-submitted block, proven-not-applied retry), COMPLETED
#: from EXECUTING/COMPLETED (idempotent re-verify), FAILED from
#: PENDING/EXECUTING/COMPLETED/FAILED (cancel/expire, rejection,
#: native-scheduled cancel, idempotent re-mark), AMBIGUOUS from
#: EXECUTING/AMBIGUOUS. AMBIGUOUS exits only through reconcile, and
#: COMPLETED never returns to EXECUTING.
_ALLOWED_FROM: dict[str, frozenset[str]] = {
    "EXECUTING": frozenset({"PENDING", "EXECUTING", "FAILED"}),
    "COMPLETED": frozenset({"EXECUTING", "COMPLETED"}),
    "FAILED": frozenset({"PENDING", "EXECUTING", "COMPLETED", "FAILED"}),
    "AMBIGUOUS": frozenset({"EXECUTING", "AMBIGUOUS"}),
}

_TRANSITION_SQL = text(
    "SELECT public.effect_ledger_transition("
    ":effect_id, :tenant_id, :to_status, :reconcile, "
    "CAST(:result AS jsonb), :provider_reference, "
    "CAST(:error_details AS jsonb))"
)


class EffectService:
    """Service managing deterministic effect intents, lifecycle, and ambiguous reconciliation."""

    @staticmethod
    async def record_intent(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        operation: str,
        arguments: dict[str, Any] | None = None,
        workflow_id: str | None = None,
        task_id: str | None = None,
        decision_id: uuid.UUID | None = None,
        lease_id: uuid.UUID | None = None,
        provider: str | None = None,
    ) -> EffectLedger:
        """Record intent to perform an effect.

        If idempotency key already exists, return existing.
        """
        if not operation or not operation.strip():
            raise ValidationError("operation must be a non-empty string")

        args = arguments or {}
        idempotency_key = compute_effect_idempotency_key(
            tenant_id=tenant_id,
            operation=operation,
            arguments=args,
            workflow_id=workflow_id,
            task_id=task_id,
        )

        existing = await session.scalar(
            select(EffectLedger).where(
                EffectLedger.tenant_id == tenant_id,
                EffectLedger.idempotency_key == idempotency_key,
            )
        )
        if existing:
            return existing

        now = datetime.now(UTC)
        effect = EffectLedger(
            tenant_id=tenant_id,
            idempotency_key=idempotency_key,
            operation=operation.strip(),
            workflow_id=workflow_id.strip() if workflow_id else None,
            task_id=task_id.strip() if task_id else None,
            decision_id=decision_id,
            lease_id=lease_id,
            status="PENDING",
            provider=provider.strip() if provider else None,
            arguments=args,
            attempts=0,
            created_at=now,
            updated_at=now,
        )
        session.add(effect)
        await session.flush()
        return effect

    @staticmethod
    async def get(
        session: AsyncSession, tenant_id: uuid.UUID, effect_id: uuid.UUID
    ) -> EffectLedger:
        """Retrieve an effect by tenant-scoped ID."""
        effect = await session.scalar(
            select(EffectLedger).where(
                EffectLedger.tenant_id == tenant_id,
                EffectLedger.effect_id == effect_id,
            )
        )
        if not effect:
            raise NotFoundError(f"Effect {effect_id} not found")
        return effect

    @staticmethod
    async def get_by_idempotency_key(
        session: AsyncSession, tenant_id: uuid.UUID, idempotency_key: str
    ) -> EffectLedger | None:
        """Lookup an effect by tenant-scoped idempotency key."""
        return await session.scalar(
            select(EffectLedger).where(
                EffectLedger.tenant_id == tenant_id,
                EffectLedger.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    async def _transition(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        effect_id: uuid.UUID,
        to_status: str,
        *,
        reconcile: bool = False,
        result: dict[str, Any] | None = None,
        provider_reference: str | None = None,
        error_details: dict[str, Any] | None = None,
    ) -> EffectLedger:
        """Move an effect through one lifecycle edge.

        The write goes through ``public.effect_ledger_transition``
        (fe2026121210): ``sales_app`` has no UPDATE on ``effect_ledger``
        — the ledger is frozen INSERT+SELECT — so the SECURITY DEFINER
        function is the only transition writer. It re-checks the bound
        tenant GUC against ``tenant_id``, locks the row, enforces the
        same edge matrix as ``_ALLOWED_FROM``, and derives
        attempts/last_attempt_at/resolved_at itself. The pre-check here
        exists only to keep the caller-facing errors precise; the
        function's verdict is authoritative under races.
        """
        effect = await EffectService.get(session, tenant_id, effect_id)
        if reconcile:
            if effect.status != "AMBIGUOUS":
                raise ConflictError(
                    f"Only AMBIGUOUS effects can be reconciled (current: {effect.status})"
                )
        elif effect.status not in _ALLOWED_FROM[to_status]:
            if to_status == "EXECUTING" and effect.status == "COMPLETED":
                raise ConflictError(f"Effect {effect_id} is already COMPLETED")
            raise ConflictError(
                f"Effect {effect_id} cannot move {effect.status} -> {to_status}"
            )

        outcome = (
            await session.execute(
                _TRANSITION_SQL,
                {
                    "effect_id": effect_id,
                    "tenant_id": tenant_id,
                    "to_status": to_status,
                    "reconcile": reconcile,
                    "result": json.dumps(result) if result is not None else None,
                    "provider_reference": provider_reference,
                    "error_details": (
                        json.dumps(error_details) if error_details is not None else None
                    ),
                },
            )
        ).scalar_one()
        if outcome == "ok":
            await session.refresh(effect)
            return effect
        if outcome == "not_found":
            raise NotFoundError(f"Effect {effect_id} not found")
        if outcome == "tenant_mismatch":
            raise ConflictError(
                f"Effect {effect_id} transition refused: session is not "
                f"bound to tenant {tenant_id}"
            )
        raise ConflictError(
            f"Effect {effect_id} cannot move {effect.status} -> {to_status}"
        )

    @staticmethod
    async def mark_executing(
        session: AsyncSession, tenant_id: uuid.UUID, effect_id: uuid.UUID
    ) -> EffectLedger:
        """Transition effect to EXECUTING and record attempt."""
        return await EffectService._transition(session, tenant_id, effect_id, "EXECUTING")

    @staticmethod
    async def mark_completed(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        effect_id: uuid.UUID,
        *,
        result: dict[str, Any] | None = None,
        provider_reference: str | None = None,
    ) -> EffectLedger:
        """Mark effect as successfully completed."""
        return await EffectService._transition(
            session,
            tenant_id,
            effect_id,
            "COMPLETED",
            result=result,
            provider_reference=provider_reference,
        )

    @staticmethod
    async def mark_failed(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        effect_id: uuid.UUID,
        *,
        error_details: dict[str, Any] | None = None,
    ) -> EffectLedger:
        """Mark effect as terminally failed."""
        return await EffectService._transition(
            session, tenant_id, effect_id, "FAILED", error_details=error_details
        )

    @staticmethod
    async def mark_ambiguous(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        effect_id: uuid.UUID,
        *,
        error_details: dict[str, Any] | None = None,
    ) -> EffectLedger:
        """Mark effect as AMBIGUOUS (e.g. external provider timeout / unknown state)."""
        return await EffectService._transition(
            session, tenant_id, effect_id, "AMBIGUOUS", error_details=error_details
        )

    @staticmethod
    async def reconcile_effect(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        effect_id: uuid.UUID,
        *,
        resolution_status: str,
        provider_reference: str | None = None,
        result: dict[str, Any] | None = None,
        error_details: dict[str, Any] | None = None,
    ) -> EffectLedger:
        """Reconcile an AMBIGUOUS effect to COMPLETED or FAILED."""
        if resolution_status not in ("COMPLETED", "FAILED"):
            raise ValidationError("Resolution status must be COMPLETED or FAILED")
        return await EffectService._transition(
            session,
            tenant_id,
            effect_id,
            resolution_status,
            reconcile=True,
            result=result or None,
            provider_reference=provider_reference or None,
            error_details=error_details or None,
        )
