"""L2 draft expiry sweep worker (FIHRIST v2 Phase 12, Team B).

Expires overdue prepared L2 draft plans and ends their WAITING_INPUT
review tasks EXPIRED, per tenant, in the scheduler's per-tenant
transaction (tenant GUC already bound by the scheduler, same contract
as ``plan_approval_expiry``). Executes nothing, approves nothing,
queues no job.

Registered ONLY behind the existing flag:
``register_plan_draft_expiry_worker`` is called by the scheduler
module at import, and unless ``AI_V2_DRAFT_REVIEW=shadow`` it
registers nothing -- no handler, no recurring job row, zero behaviour
change (the shipped default; no new flag). Flags are process-cached,
so enabling is an env change + worker restart, like every v2 flag.
As a second lock the handler itself no-ops when the flag is off or
the kill switch is engaged, so a scheduled row that outlives a flag
flip expires nothing.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

logger = logging.getLogger(__name__)

JOB_TYPE = "ai.v2.plan_draft_expiry"
INTERVAL = timedelta(minutes=5)  # L2 TTL is 60m; list already hides overdue drafts
DEFAULT_LIMIT = 100


async def handle_plan_draft_expiry(session: Any, tenant_id: Any, payload: dict) -> dict:
    """Scheduler handler: one tenant, bounded, safe no-op when off."""
    from app.modules.ai.kernel.draft_expiry import expire_due_for_tenant

    raw_limit = payload.get("limit", DEFAULT_LIMIT) if isinstance(payload, dict) else DEFAULT_LIMIT
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    result = await expire_due_for_tenant(session, str(tenant_id), limit=limit)
    if result.count:
        logger.info(
            "scheduler.plan_draft_expiry tenant=%s expired=%d race_lost=%d task_conflicts=%d",
            tenant_id,
            result.count,
            result.race_lost,
            result.task_conflicts,
        )
    return {
        "count": result.count,
        "plan_ids": list(result.plan_ids),
        "race_lost": result.race_lost,
        "task_conflicts": result.task_conflicts,
    }


def register_plan_draft_expiry_worker(*, draft_raw: str | None = None) -> bool:
    """Register handler + recurring job iff the draft-review flag is
    shadow. ``draft_raw`` is for tests; production resolves from
    settings (kill switch included). Returns whether it registered.
    Idempotent: re-registering overwrites the same handler and
    recurring entry."""
    from app.modules.ai.kernel.draft_review import DraftReviewMode, draft_review_mode

    if draft_review_mode(draft_raw) is not DraftReviewMode.SHADOW:
        return False
    from app.workers import scheduler_worker

    scheduler_worker.register_job_handler(JOB_TYPE, handle_plan_draft_expiry)
    scheduler_worker.RECURRING_JOBS[JOB_TYPE] = (INTERVAL, {"limit": DEFAULT_LIMIT})
    logger.info("scheduler.plan_draft_expiry registered (shadow, executes nothing)")
    return True
