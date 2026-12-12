"""Plan-approval expiry sweep (FIHRIST v2 Phase 7, Team A).

Expires overdue kernel plan-approval requests (pending past the plan
window, approved-but-unused past the approval window) and releases
their assistant tasks from WAITING_APPROVAL to EXPIRED, per tenant, in
the scheduler's per-tenant transaction (tenant GUC already bound by
the scheduler, same contract as ``expire_approvals`` for the legacy
queue).

Registered ONLY behind the flag: ``register_plan_approval_expiry_worker``
is called by the scheduler module at import, and unless BOTH
``AI_V2_DECIDE_SURFACE=shadow`` and ``AI_V2_APPROVAL_RUNTIME=shadow``
it registers nothing -- no handler, no recurring job row, zero
behaviour change (the shipped default). Flags are process-cached, so
enabling is an env change + worker restart, like every v2 flag. As a
second lock the handler itself no-ops when the flags are off, so a
scheduled row that outlives a flag flip expires nothing.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

logger = logging.getLogger(__name__)

JOB_TYPE = "ai.v2.plan_approval_expiry"
INTERVAL = timedelta(minutes=2)  # L4 window is 15m; sweep well inside it (Phase 7 C: <=2m)
DEFAULT_LIMIT = 100


async def handle_plan_approval_expiry(session: Any, tenant_id: Any, payload: dict) -> dict:
    """Scheduler handler: one tenant, bounded, safe no-op when off."""
    from app.modules.ai.kernel.decide_surface import expire_due_for_tenant

    limit = payload.get("limit", DEFAULT_LIMIT) if isinstance(payload, dict) else DEFAULT_LIMIT
    expired = await expire_due_for_tenant(session, str(tenant_id), limit=int(limit))
    if expired:
        logger.info("scheduler.plan_approval_expiry tenant=%s expired=%d", tenant_id, len(expired))
    return {"count": len(expired), "request_ids": [request.request_id for request in expired]}


def register_plan_approval_expiry_worker(
    *, decide_raw: str | None = None, runtime_raw: str | None = None
) -> bool:
    """Register handler + recurring job iff both flags are shadow.

    ``decide_raw``/``runtime_raw`` are for tests; production resolves
    from settings (kill switch included). Returns whether it
    registered. Idempotent: re-registering overwrites the same handler
    and recurring entry.
    """
    from app.modules.ai.kernel.approval_runtime import (
        ApprovalRuntimeMode,
        approval_runtime_mode,
    )
    from app.modules.ai.kernel.decide_surface import DecideSurfaceMode, decide_surface_mode

    if decide_surface_mode(decide_raw) is not DecideSurfaceMode.SHADOW:
        return False
    if approval_runtime_mode(runtime_raw) is not ApprovalRuntimeMode.SHADOW:
        return False
    from app.workers import scheduler_worker

    scheduler_worker.register_job_handler(JOB_TYPE, handle_plan_approval_expiry)
    scheduler_worker.RECURRING_JOBS[JOB_TYPE] = (INTERVAL, {"limit": DEFAULT_LIMIT})
    logger.info("scheduler.plan_approval_expiry registered (shadow, executes nothing)")
    return True
