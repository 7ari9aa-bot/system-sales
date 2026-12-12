"""Marketing Publish Gate sweep (Brand Marketing).

One recurring job per tenant drives the gate's internal scheduler:
Instagram due submits (no native scheduling), Facebook native-schedule
submits inside Meta's lead window, pre-live fact re-checks, AMBIGUOUS
reconciliation probes, and read-back verifies.

Registered ONLY behind the flag: unless ``MARKETING_PUBLISH_GATE`` is
``shadow`` or ``on`` (and the v2 kill switch is not engaged) nothing
registers — no handler, no recurring job row, zero behaviour change.
The handler also no-ops when the flag is off, so a scheduled row that
outlives a flag flip publishes nothing.

Transaction ownership: the gate must commit its PUBLISHING claim
before calling Meta, so the handler runs on its OWN session (the
scheduler's per-job savepoint only owns the job row) and the
checkpoint callback commits + re-binds the tenant GUC (transaction-
local, so it must be re-bound after every commit).

Fact provider: fail-closed until the marketing spec wiring lands.
The gate re-checks price/availability/offer/account/pause from
current system facts; until a real provider is composed here, every
record blocks with ``facts_unavailable`` and nothing can publish on
stale approval facts — flipping the flag alone is never enough.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

logger = logging.getLogger(__name__)

JOB_TYPE = "marketing.publish_gate_sweep"
INTERVAL = timedelta(minutes=1)  # Instagram due-time precision
DEFAULT_LIMIT = 50


class _UnavailableFactProvider:
    """Fail-closed placeholder: no current facts, no publish."""

    async def current_state(self, record: Any) -> Any:
        from app.modules.marketing.publishing.contracts import FactsUnavailableError

        raise FactsUnavailableError(
            "marketing fact provider is not wired yet (catalog/pricing/inventory "
            "read model pending); refusing to publish on approval-time facts"
        )


async def handle_marketing_publish_sweep(session: Any, tenant_id: Any, payload: dict) -> dict:
    """Scheduler handler: one tenant, bounded, safe no-op when off.

    ``session`` is the scheduler's job-row session and is deliberately
    not used for gate work (see module docstring).
    """
    from app.core.db import SessionLocal, bind_tenant
    from app.modules.marketing.publishing.adapters import default_adapters
    from app.modules.marketing.publishing.effects import DbEffectRecorder
    from app.modules.marketing.publishing.flags import PublishGateMode, publish_gate_mode
    from app.modules.marketing.publishing.gate import PublishGate
    from app.modules.marketing.publishing.store import DbPublishStore

    if publish_gate_mode() is PublishGateMode.OFF:
        return {"count": 0, "skipped": "flag_off"}
    limit = payload.get("limit", DEFAULT_LIMIT) if isinstance(payload, dict) else DEFAULT_LIMIT
    async with SessionLocal() as gate_session:
        await bind_tenant(gate_session, tenant_id)

        async def checkpoint() -> None:
            await gate_session.commit()
            await bind_tenant(gate_session, tenant_id)

        gate = PublishGate(
            DbPublishStore(gate_session),
            default_adapters(),
            _UnavailableFactProvider(),
            DbEffectRecorder(gate_session),
            checkpoint=checkpoint,
        )
        results = await gate.run_due(tenant_id, limit=int(limit))
        await gate_session.commit()
    if results:
        logger.info("scheduler.marketing_publish tenant=%s advanced=%d", tenant_id, len(results))
    return {"count": len(results), "record_ids": [str(r.id) for r in results]}


def register_marketing_publish_worker(*, raw: str | None = None) -> bool:
    """Register handler + recurring job iff the gate flag is on/shadow."""
    from app.modules.marketing.publishing.flags import PublishGateMode, publish_gate_mode

    if publish_gate_mode(raw) is PublishGateMode.OFF:
        return False
    from app.workers import scheduler_worker

    scheduler_worker.register_job_handler(JOB_TYPE, handle_marketing_publish_sweep)
    scheduler_worker.RECURRING_JOBS[JOB_TYPE] = (INTERVAL, {"limit": DEFAULT_LIMIT})
    logger.info("scheduler.marketing_publish registered (mode=%s)", publish_gate_mode(raw).value)
    return True
