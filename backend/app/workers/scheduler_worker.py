"""Durable scheduler poller (spec §154).

Claims due ScheduledJob rows (FOR UPDATE SKIP LOCKED), executes the
registered handler, records attempts/error/result. Handlers register by
job_type; re-check conditions at execution time (spec: customer may have
replied / order changed / consent revoked since scheduling).

Recurring jobs (reconcile sweeps) are self-rescheduling: on completion the
handler path inserts the NEXT occurrence via a stable idempotency key, so a
crash between completion and re-schedule re-runs the sweep idempotently.

RLS: `scheduled_jobs` is **FORCE ROW LEVEL SECURITY** with a `tenant_isolation`
policy on BOTH `USING` and `WITH CHECK`. This docstring used to claim the table
was "RLS-exempt (system plumbing)" and that the claim query ran "before any
tenant context exists" — the schema says otherwise, and that false assumption
was the bug: an INSERT without `app.tenant_id` bound is rejected by WITH CHECK,
and a SELECT without it matches ZERO rows. So this worker enumerates active
tenants and runs ONE TRANSACTION PER TENANT with the GUC bound, the same
cross-tenant pattern as `retention_worker`. Before that fix the table was empty
in production and no recurring sweep had ever run.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.core.db import SessionLocal, bind_tenant
from app.core.events.bus import Event
from app.modules.platform.models import ScheduledJob
from app.workers.base import StreamWorker
from app.workers.marketing_publish import register_marketing_publish_worker
from app.workers.plan_approval_expiry import register_plan_approval_expiry_worker
from app.workers.plan_draft_expiry import register_plan_draft_expiry_worker

logger = logging.getLogger(__name__)

# How often the sweeper task wakes. The shortest sweeper interval is five
# seconds; two keeps a 5s sweep from drifting without spinning.
_GLOBAL_SWEEPER_TICK = 2.0

_HANDLERS: dict[str, Callable] = {}

# Recurring sweeps: job_type -> (interval, default payload)
RECURRING_JOBS: dict[str, tuple[timedelta, dict]] = {
    "reconcile_unknown_messages": (timedelta(minutes=5), {"threshold_minutes": 15}),
    "reconcile_payments": (timedelta(minutes=15), {"threshold_minutes": 15}),
    # §188: ledger ≟ projection — a discrepancy becomes a finding row, never
    # a silent fix. Half-hourly is cheap: the checks are two indexed queries.
    "reconcile_inventory": (timedelta(minutes=30), {}),
    "expire_reservations": (timedelta(minutes=5), {}),
    # §135: a PENDING approval past its TTL must not stay decidable forever —
    # the parked run would hang indefinitely otherwise.
    "expire_approvals": (timedelta(minutes=10), {}),
    # §42: a reservation whose run crashed before settling parks budget until
    # its TTL — but only that tenant's NEXT reserve reclaims it, so a quiet
    # tenant's parked spend is invisible. This sweep is the leak metric.
    "expire_budget_reservations": (timedelta(minutes=15), {}),
    # Outbound webhook deliveries whose retry schedule lapsed: the delivery
    # worker is crash-safe through the stream's PEL reclaim, but a row whose
    # stream event is gone (Redis flush, maxlen trim, DLQ'd entry) would sit
    # queued/failed forever — the retry schedule lives on the ROW, so
    # something durable must read it back.
    "webhook_delivery_sweep": (timedelta(minutes=10), {}),
    # "See it before the customer does": synthetic probes of the storefront +
    # RUM monitors over the visitor_events stream (error spikes, telemetry
    # silence). Tripped alerts surface on the owner console System tab.
    "platform_monitors": (timedelta(minutes=5), {}),
    # §46: without a sweep a deadline is decorative — nothing ever notices it
    # passing, so "SLA risk" would never turn into "breached".
    "sla.sweep": (timedelta(minutes=5), {}),
    # Assignment automation backlog + wait-time escalation. The event path
    # assigns on arrival; this sweep is what guarantees a conversation no
    # event covered (rule created later, cap freed, member back) still
    # reaches a human, and what moves a conversation whose customer has
    # waited past the rule's threshold. No-op without enabled rules.
    "inbox.assignment_sweep": (timedelta(minutes=5), {}),
    # §52: retention only happens if something runs it. The worker existed but
    # was not in POOLS and nothing ever scheduled it, so no tenant's
    # RetentionPolicy was ever enforced.
    "retention.run": (timedelta(hours=24), {}),
    # Analytics phase 1: daily aggregates + inventory snapshot. Every 6h so
    # today's snapshot exists before close and late returns re-finalise the
    # lookback window; rebuild is idempotent (delete + re-insert per day).
    "analytics.daily_rollup": (timedelta(hours=6), {"lookback_days": 3}),
    # §56: a monthly partition must exist BEFORE the month it belongs to. The
    # migration pre-creates a horizon; without a sweep that horizon simply runs
    # out and rows start falling into the DEFAULT partition, where retention
    # cannot reach them month-by-month.
    "partition.ensure_months": (timedelta(days=1), {"months_ahead": 3}),
    # §57: the destructive half, and deliberately the slowest sweep here — a
    # dropped month cannot be un-dropped. Safe to run from every tenant's row
    # because the consent gate it consults is global: `ai_usage` is partitioned
    # by month, not by tenant (spec §56), so the act either applies to all
    # tenants or to none. `partitioning_purge_month` takes an advisory lock on
    # (parent, month), so two workers racing the same month cannot both drop it.
    "retention.purge_partitions": (timedelta(days=1), {}),
    # §82: the `segments.materialize` job handler existed with NO producer —
    # `JobService.create` had zero production callers, so in production the
    # recompute could never run ("built, tested in isolation, never called").
    # This sweep is that producer: per tenant, it ENQUEUES the runner job.
    "segments.recompute": (timedelta(hours=6), {}),
    # ADR-062: images whose malware verdict never came back at ingest sit
    # "pending" and the vision gate refuses them forever. Hourly per tenant,
    # scanner-configured only — see MediaService.rescan_pending_images.
    "media.rescan_pending_images": (timedelta(hours=1), {}),
    # ETA e-receipts are stored first and delivered here, oldest first per till. Receipts must
    # reach the authority in issue order and inside a legal window, so this cannot wait for a
    # daily sweep; it is a no-op for a store with no configured Egyptian till.
    "einvoice.eta_deliver": (timedelta(minutes=1), {}),
    # §69: secrets past their rotation window surface as a notification to the
    # owner. The sweep reads `security.api_key_rotation_days` via the settings
    # resolver, finds `SecretReference` rows that have outlived it, and
    # notifies the owner once per day per overdue key.
    "secret_rotation_sweep": (timedelta(hours=24), {}),
    # Settings-driven sweeps: low-stock alerts and POS auto-close. These
    # handlers were registered without a recurring-job producer, so the
    # deployment-declaration guard flagged them as orphans. Both are
    # tenant-scoped and read their gating setting at execution time.
    "inventory.low_stock_alerts": (timedelta(hours=6), {}),
    # Purchases: supplier payments due soon/overdue and partial receipts
    # pending too long ring the owner's bell (deduped per document per day
    # in SupplierService.payable_alerts). Internal only — nothing messages
    # the supplier.
    "purchasing.payable_alerts": (timedelta(hours=6), {}),
    "pos.auto_close_shifts": (timedelta(hours=1), {}),
    # §settings: security.audit_retention_days — a daily sweep that deletes
    # audit_logs older than the retention window. 0 means skip (no deletion).
    "audit_retention_sweep": (timedelta(hours=24), {}),
    # §169: the canary monitor exists but nothing ever ran it, so every
    # approved canary sat at canary_5 forever. Hourly: the ramp is 4 steps
    # over a 24h window, and each pass measures then ramps one step when the
    # rate holds — hourly reaches full rollout in ~4h of good measurements.
    "ai.canary_monitor": (timedelta(hours=1), {}),
    # Handover SLA escalation (I10): open handovers past their first-reply
    # deadline escalate to assignee + owners. 15 minutes matches the
    # tightest SLA (customer_request) so a breach is shouted about while
    # the customer is still waiting, not at the next hour.
    "ai.handover_escalation": (timedelta(minutes=15), {}),
    # Production evaluation producer: deterministic graders over finished
    # runs, one measured evaluation row per agent per day. No model
    # spend — the paid live eval stays a HAMED decision.
    "ai.production_eval": (timedelta(days=1), {}),
    # Stored model thinking is kept 30 days for the timing report and audit,
    # then stripped (ai.chat.trace.purge_stale_reasoning). Daily is plenty:
    # the retention window is a month, so a day's drift is invisible.
    "ai.reasoning_purge": (timedelta(hours=24), {}),
    # G9: voice transcripts are kept for the window the owner controls
    # (``voice.transcript_retention_days``, default 30), then deleted by
    # ``voice.application.transcript_sync.purge_stale_voice_transcripts``.
    # Daily, like the reasoning purge: the window is a month, so a day's drift
    # is invisible. 0 means keep forever, so the handler skips.
    "voice.transcript_purge": (timedelta(hours=24), {}),
    # Gap 13: pending digest groups are delivered by an hourly sweep —
    # without a producer the digest_mode setting changed nothing observable.
    "notifications.digest_send": (timedelta(hours=1), {}),
    # Gap 12: one in-app sales summary per day, in plain Arabic, to owners.
    "notifications.daily_sales_summary": (timedelta(days=1), {}),
    # Operations log: one daily exception digest to owner/admin (never instant
    # per-event spam); thresholds live in activity.service.
    "activity.exception_digest": (timedelta(days=1), {}),
}


async def _deliver_password_reset_email() -> int:
    from app.modules.identity.email_delivery import PasswordResetEmailDelivery

    count = await PasswordResetEmailDelivery.run_once()
    if count:
        logger.info("auth.password_reset_email_sent count=%s", count)
    return count


async def _deliver_email_verification_email() -> int:
    # Same pre-GUC possession pattern as the reset sweep: the delivery worker
    # claims leased verification-token rows by token hash, so it binds no
    # tenant/user GUC and must run as a global sweeper.
    from app.modules.identity.email_delivery import EmailVerificationEmailDelivery

    count = await EmailVerificationEmailDelivery.run_once()
    if count:
        logger.info("auth.email_verification_email_sent count=%s", count)
    return count


async def _execute_account_closures() -> int:
    """Run every closure request whose grace period has passed."""
    from app.modules.identity.services.account_closure import AccountClosureService

    async with SessionLocal() as session:
        async with session.begin():
            return await AccountClosureService.execute_due(session)


async def _deliver_email_change_email() -> int:
    from app.modules.identity.email_delivery import EmailChangeEmailDelivery

    return await EmailChangeEmailDelivery.run_once()


async def _deliver_invitation_email() -> int:
    from app.modules.identity.email_delivery import InvitationEmailDelivery

    return await InvitationEmailDelivery.run_once()


async def _deliver_security_notice_email() -> int:
    # New-device and password-changed notices: a global sweeper for the same
    # reason as the other queues, since security_notices is FORCE ROW LEVEL
    # SECURITY and this process holds no tenant.
    from app.modules.identity.email_delivery import SecurityNoticeDelivery

    count = await SecurityNoticeDelivery.run_once()
    if count:
        logger.info("auth.security_notice_email_sent count=%s", count)
    return count


async def _lock_expired_trials() -> int:
    from app.modules.billing.services.trial_expiry import lock_expired_trials

    return await lock_expired_trials()


async def _purge_expired_offboarding_tenants() -> int:
    from app.workers.retention_worker import OffboardingWorker

    return await OffboardingWorker.sweep_expired()


# Global maintenance tasks cannot be represented as ScheduledJob rows because
# that table is tenant-scoped and recurring-job seeding only sees active
# tenants. Each function owns its own durable claim/transaction semantics.
async def _sweep_vision_product_indexing() -> int:
    from app.modules.ai.agents.customer.vision.indexer import (
        sweep_unindexed_product_images,
    )

    return await sweep_unindexed_product_images()


async def _sweep_pp_ocr_product_shadow() -> int:
    from app.workers.ocr.product_shadow import sweep_product_image_ocr_shadow

    return await sweep_product_image_ocr_shadow()


async def _sweep_pending_embeddings() -> int:
    from app.modules.ai.knowledge import sweep_pending_embeddings

    return await sweep_pending_embeddings()


async def _refresh_meta_channel_tokens() -> int:
    from app.workers.meta_token_refresh import sweep_expiring_tokens

    return await sweep_expiring_tokens()


async def _reconcile_messenger_backfill() -> int:
    from app.workers.messenger_backfill_worker import sweep_messenger_backfill

    return await sweep_messenger_backfill()


async def _sweep_voice_sessions(close_fn_name: str) -> int:
    """Run one voice reaper over every active tenant, one bound transaction each.

    voice_sessions carries ENABLE + FORCE row level security, so an app-role session with no
    app.tenant_id set matches ZERO rows: a sweep written as a single unbound query looks healthy
    and closes nothing, which is worse than no sweep at all because the log says it ran. The
    enumeration therefore rides the global Tenant table (the only cross-tenant read the app role
    is allowed) and each tenant's close runs in its own bound transaction, so one tenant's failure
    cannot roll the others back.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.identity.models import Tenant
    from app.modules.voice.application import session_reaper
    from app.modules.voice.application.session_manager import VoiceSessionManager
    from app.modules.voice.infrastructure.sql_store import SqlSessionStore

    close_fn = getattr(session_reaper, close_fn_name)
    async with get_sessionmaker()() as session:
        tenant_ids = (
            (await session.execute(select(Tenant.id).where(Tenant.is_active))).scalars().all()
        )

    closed = 0
    for tenant_id in tenant_ids:
        async with get_sessionmaker()() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                manager = VoiceSessionManager(SqlSessionStore(session))
                closed += await close_fn(session, manager=manager)
    return closed


async def _close_stale_voice_sessions() -> int:
    """A call that never reached audio must not sit open forever.

    Nothing moved a session past CONFIGURING when the provider never answered, so the row stayed
    live: interrupt and close ran against a call that never happened, and anything counting live
    calls counted it. Reaped by the manager itself, and announced in the same transaction.
    """
    return await _sweep_voice_sessions("close_stale_setup_sessions")


async def _close_expired_voice_sessions() -> int:
    """A call whose media vanished: the tab died or the network never came back.

    The lease is extended on every connect and while audio flows, so only a call that stopped
    proving it is alive runs out. Closing it is what stops a dead call from counting as live and
    from keeping a session row open forever.
    """
    return await _sweep_voice_sessions("close_expired_live_sessions")


async def _sync_whatsapp_template_status() -> int:
    from app.workers.whatsapp_template_sync import sweep_template_status

    return await sweep_template_status()


async def _purge_processed_events() -> int:
    """Review-3 F12: consumer-inbox markers must not grow forever.

    Redelivery windows are minutes (PEL reclaim) to hours (outbox replay);
    markers older than the retention window can never dedupe anything again.
    Batched delete so a huge backlog never becomes one giant transaction.
    processed_events carries an app_all RLS policy for sales_app
    (fe2026101001), so the unbound delete is permitted.
    """
    from app.core.config import get_settings

    days = max(1, get_settings().processed_events_retention_days)
    total = 0
    for _ in range(20):
        async with SessionLocal() as session:
            async with session.begin():
                result = await session.execute(
                    text(
                        "DELETE FROM processed_events WHERE id IN ("
                        "SELECT id FROM processed_events "
                        "WHERE processed_at < now() - make_interval(days => :days) "
                        "LIMIT 5000)"
                    ),
                    {"days": days},
                )
                deleted = result.rowcount or 0
        total += deleted
        if deleted < 5000:
            break
    if total:
        logger.info("scheduler.processed_events_purged rows=%d retention_days=%d", total, days)
    return total


GLOBAL_SWEEPERS: dict[str, tuple[timedelta, Callable[[], object]]] = {
    "processed_events_purge": (timedelta(hours=24), _purge_processed_events),
    "password_reset_email": (timedelta(seconds=5), _deliver_password_reset_email),
    "email_verification_email": (timedelta(seconds=5), _deliver_email_verification_email),
    "email_change_email": (timedelta(seconds=5), _deliver_email_change_email),
    "invitation_email": (timedelta(seconds=5), _deliver_invitation_email),
    "security_notice_email": (timedelta(seconds=5), _deliver_security_notice_email),
    "account_closure_sweep": (timedelta(minutes=15), _execute_account_closures),
    "offboarding.purge": (timedelta(hours=1), _purge_expired_offboarding_tenants),
    # A free trial that ran out unpaid closes the business API (sign-in and billing stay open).
    # OFF unless settings.trial_lock_starts_at is set, and then only trials started after it.
    "billing.lock_expired_trials": (timedelta(minutes=30), _lock_expired_trials),
    # 6.3: product image embeddings lived only behind a manual CLI — prod sat
    # at images=1/embeddings=0 and vision matched nothing. Every five minutes
    # in a bounded, token-paced, tenant-fair pass (the sweep caps its own
    # duration); idempotent only-missing selection doubles as backfill,
    # reconciliation, and the model-change re-index.
    "vision.product_indexing": (timedelta(minutes=5), _sweep_vision_product_indexing),
    # PP-OCR's first production caller, in shadow: newest sellable
    # product image per tenant, metrics-only log, nothing persisted.
    # Inert unless PP_OCR_ENABLED and PP_OCR_PRODUCT_SHADOW_ENABLED are
    # both on (the sweep returns before any DB/storage/engine touch);
    # bounded per pass so it cannot starve the 5s email sweepers.
    "pp_ocr.product_shadow": (timedelta(minutes=15), _sweep_pp_ocr_product_shadow),
    # Text embeddings: policy/knowledge/memory writes land pending when no
    # embedding model is configured or the provider fails; this bounded
    # pass revisits them once a model exists. Tenants with no embedding
    # route are not enumerated, so an unconfigured deployment stays quiet.
    "ai.embedding_backfill": (timedelta(minutes=15), _sweep_pending_embeddings),
    # Meta system-user tokens expire after 60 days when the business login
    # configuration requests expiring tokens. Renew ahead of time so channel
    # owners do not have to repeat OAuth every two months.
    "meta.channel_token_refresh": (timedelta(hours=6), _refresh_meta_channel_tokens),
    # Meta reviews a template after it is submitted and can pause one later. Asked every
    # 15 minutes, and only for stores that have a template Meta may still change.
    "whatsapp.template_status_sync": (timedelta(minutes=15), _sync_whatsapp_template_status),
    # A webhook only carries what happens after the subscription, so a store that connects today
    # opens an empty inbox and a missed delivery leaves a hole. This sweep reads each connected
    # Page's own conversations on an interval and fills both, capped per store.
    "messenger.backfill_reconcile": (timedelta(minutes=30), _reconcile_messenger_backfill),
    # A voice session only becomes ACTIVE once the media path opens; when the provider never
    # answers, nothing else moves it, and it stayed live forever. Every two minutes, older than
    # the setup timeout only.
    "voice.stale_sessions": (timedelta(minutes=2), _close_stale_voice_sessions),
    # A live call that lost its media never sends close, and nothing else would ever end it. The
    # lease is an hour and is extended by every connect and every stretch of audio.
    "voice.expired_leases": (timedelta(minutes=5), _close_expired_voice_sessions),
}


def register_job_handler(job_type: str, fn: Callable) -> None:
    """fn signature: async fn(session, tenant_id, payload) -> dict|None"""
    _HANDLERS[job_type] = fn


def recurring_failure_outcome(
    job_type: str, *, attempts: int, max_attempts: int, now: datetime
) -> dict | None:
    """Re-arm fields for a recurring sweep that just spent its retry budget.

    A recurring row IS the schedule (one row per job_type+tenant, re-armed in
    place). Marking it ``failed`` at max_attempts therefore did not fail one
    occurrence — it deleted the schedule: the seeder inserts-if-absent, so
    nothing ever revived it and the sweep (digest, daily summary, retention,
    reservation expiry, …) silently stopped forever after five transient
    failures. The correct terminal state for one bad occurrence is the next
    occurrence, with the error kept on the row for the operator. One-shot
    jobs and recurring jobs with budget left return None (normal handling).
    """
    if job_type not in RECURRING_JOBS or attempts < max_attempts:
        return None
    interval, _payload = RECURRING_JOBS[job_type]
    return {
        "status": "queued",
        "attempts": 0,
        "run_at": now + interval,
        "next_attempt_at": None,
    }


async def _handle_reconcile_messages(session, tenant_id, payload: dict) -> dict:
    from app.modules.conversations.service import ConversationService

    minutes = int(payload.get("threshold_minutes", 15))
    reconciled = await ConversationService.reconcile_unknown_messages(
        session, tenant_id, stuck_threshold_minutes=minutes
    )
    return {"count": len(reconciled), "items": reconciled}


register_job_handler("reconcile_unknown_messages", _handle_reconcile_messages)


async def _handle_reconcile_payments(session, tenant_id, payload: dict) -> dict:
    from app.modules.orders.service import OrderService

    minutes = int(payload.get("threshold_minutes", 15))
    reconciled = await OrderService.reconcile_stuck_payments(
        session, tenant_id, stuck_threshold_minutes=minutes
    )
    return {"count": len(reconciled), "items": reconciled}


register_job_handler("reconcile_payments", _handle_reconcile_payments)


async def _handle_reconcile_inventory(session, tenant_id, payload: dict) -> dict:
    from app.modules.inventory.reconciliation import InventoryReconciliationService

    return await InventoryReconciliationService.reconcile_tenant(session, tenant_id)


register_job_handler("reconcile_inventory", _handle_reconcile_inventory)


async def _handle_expire_reservations(session, tenant_id, payload: dict) -> dict:
    from app.modules.inventory.service import InventoryReservationService

    expired = await InventoryReservationService.expire_stale(session, tenant_id)
    return {"count": expired}


register_job_handler("expire_reservations", _handle_expire_reservations)


async def _handle_expire_approvals(session, tenant_id, payload: dict) -> dict:
    """§135: expire PENDING approvals past their TTL.

    Nothing called expire_stale() before, so an undecided approval stayed
    PENDING forever and its parked run never resolved either way.
    """
    from app.modules.ai.approvals import ApprovalService

    expired = await ApprovalService.expire_stale(session, tenant_id)
    return {"count": expired}


register_job_handler("expire_approvals", _handle_expire_approvals)

# FIHRIST v2 Phase 7A: kernel plan-approval expiry. Registered only
# when AI_V2_DECIDE_SURFACE + AI_V2_APPROVAL_RUNTIME are both shadow
# (default off = no handler, no recurring job, zero behaviour change).
register_plan_approval_expiry_worker()

# FIHRIST v2 Phase 12B: L2 draft expiry sweep. Registered only when
# AI_V2_DRAFT_REVIEW=shadow (default off = no handler, no recurring
# job, zero behaviour change). Expires overdue drafts + review tasks;
# approves/executes/queues nothing.
register_plan_draft_expiry_worker()

# Brand Marketing Publish Gate sweep. Registered only when
# MARKETING_PUBLISH_GATE is shadow/on (default off = no handler, no
# recurring job, zero behaviour change).
register_marketing_publish_worker()


async def _handle_expire_budget_reservations(session, tenant_id, payload: dict) -> dict:
    """§42: expire budget reservations whose run never settled.

    reserve_budget expires stale rows lazily, per tenant, on the next reserve —
    a tenant that makes no further AI call keeps its crashed-run budget parked
    forever. The rowcount is the parked-budget leak metric.
    """
    from app.modules.ai.budget import expire_stale_reservations

    expired = await expire_stale_reservations(session, tenant_id)
    logger.info("scheduler.budget_reservations_expired tenant=%s count=%d", tenant_id, expired)
    return {"count": expired}


register_job_handler("expire_budget_reservations", _handle_expire_budget_reservations)


async def _handle_webhook_delivery_sweep(session, tenant_id, payload: dict) -> dict:
    """Re-enqueue outbound deliveries whose retry schedule lapsed.

    Non-terminal rows (queued/failed) past their next_retry_at — or never
    scheduled (a worker crash between the prepare commit and the outcome
    write) — re-enter the pipeline through the outbox, the same route the
    worker's own failure path uses. Budgeted like the live path: a row past
    the attempts ceiling dies instead of looping. A 5-minute staleness grace
    keeps the sweep from racing a live worker's three phases.
    """
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.events.writer import add_outbox_event
    from app.modules.platform.models import WebhookDelivery

    now = datetime.now(UTC)
    grace = now - timedelta(minutes=5)
    max_attempts = get_settings().worker_max_attempts
    rows = (
        (
            await session.execute(
                select(WebhookDelivery)
                .where(
                    WebhookDelivery.tenant_id == tenant_id,
                    WebhookDelivery.status.in_(("queued", "failed")),
                    (WebhookDelivery.next_retry_at.is_(None))
                    | (WebhookDelivery.next_retry_at <= now),
                    WebhookDelivery.updated_at < grace,
                )
                .order_by(WebhookDelivery.updated_at)
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    requeued = 0
    for row in rows:
        if row.attempts >= max_attempts:
            row.status = "dead"
            row.last_error = "sweep: attempts budget exhausted"
            continue
        row.status = "queued"
        await add_outbox_event(
            session,
            aggregate_type="webhook",
            aggregate_id=row.id,
            event_type="webhook.deliver",
            tenant_id=tenant_id,
            payload={"delivery_id": str(row.id)},
        )
        requeued += 1
    if requeued or rows:
        logger.info(
            "scheduler.webhook_delivery_sweep tenant=%s rows=%d requeued=%d",
            tenant_id,
            len(rows),
            requeued,
        )
    return {"scanned": len(rows), "requeued": requeued}


register_job_handler("webhook_delivery_sweep", _handle_webhook_delivery_sweep)


async def _operator_emails(session, tenant_id=None) -> list[str]:
    """Active platform admins — the recipients of platform-level alerts."""
    from sqlalchemy import select as sa_select

    from app.modules.identity.models import User

    rows = (
        (
            await session.execute(
                sa_select(User.email).where(
                    User.is_platform_admin.is_(True), User.is_active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    # A fresh install has no platform admins at all, so this list used to come
    # back empty and every alert was dropped before it reached Resend — the
    # path looked configured and delivered to nobody. The configured inboxes
    # are the floor: alerts always have somewhere to go.
    from app.core.config import get_settings as _get_settings

    recipients = [email.strip().lower() for email in rows if email and "@" in email]
    for address in _get_settings().platform_alert_recipients:
        if address not in recipients:
            recipients.append(address)
    return recipients


async def _push_operator_emails(session, alerts: list) -> int:
    """Email each platform admin per fresh trip — best-effort, contained.

    Uses the existing generic transactional send; delivery-idempotent via
    uuid5(fingerprint + hour + recipient). An unconfigured gate, a Resend
    outage or a dead operator record is logged and swallowed — the monitors
    job must never die because its own alert could not be delivered.
    """
    if not alerts:
        return 0
    import uuid as _uuid
    from datetime import datetime as _dt

    from app.core.config import get_settings
    from app.modules.identity.email_delivery import (
        EmailDeliveryError,
        ResendEmailSender,
    )

    settings = get_settings()
    if not settings.auth_email_delivery_configured:
        return 0
    recipients = await _operator_emails(session)
    if not recipients:
        # Never silent: an alert with nowhere to go is an outage, not a no-op.
        logger.warning(
            "platform.monitor_alert_no_recipients alerts=%s — no platform admin and "
            "PLATFORM_ALERT_EMAILS is empty, so nobody is being told",
            len(alerts),
        )
        return 0

    sender = ResendEmailSender()
    sent = 0
    # Observable success: without this line a delivered alert and a silently
    # skipped one (no gate, no operator) look identical in the logs, which is
    # how "the email path was never actually proven" happens.
    logger.info(
        "platform.monitor_alerts_sending alerts=%s recipients=%s",
        len(alerts),
        len(recipients),
    )
    hour_bucket = _dt.now(UTC).strftime("%Y%m%d%H")
    for alert in alerts:
        subject = f"[SalesOS monitor] {alert.severity}: {alert.code}"
        text = f"{alert.detail}\n\nFingerprint: {alert.fingerprint}"
        html = (
            "<!doctype html><html><body>"
            f"<h2>Platform monitor: {alert.code}</h2>"
            f"<p><b>{alert.severity}</b> — {alert.detail}</p>"
            "<p style='color:#666'>"
            f"fingerprint: {alert.fingerprint}</p></body></html>"
        )
        for recipient in recipients:
            key = f"monitor:{alert.fingerprint}:{hour_bucket}:{recipient}"
            delivery_id = _uuid.uuid5(_uuid.NAMESPACE_URL, key)
            try:
                await sender.send_receipt(
                    delivery_id=delivery_id,
                    recipient=recipient,
                    subject=subject,
                    html=html,
                    text=text,
                )
                sent += 1
            except EmailDeliveryError as exc:
                logger.warning(
                    "platform.monitor_alert_undelivered code=%s to=%s retryable=%s",
                    alert.code,
                    recipient,
                    exc,
                )
            except Exception:  # noqa: BLE001 — alerting must never kill the job
                logger.warning(
                    "platform.monitor_alert_failed code=%s to=%s",
                    alert.code,
                    recipient,
                    exc_info=True,
                )
    return sent


async def _tenant_owner_ids(session, tenant_id) -> list:
    """Users holding the owner role in the tenant (the people to wake)."""
    from sqlalchemy import select as sa_select

    from app.modules.identity.models import Role, TenantUser

    rows = (
        await session.execute(
            sa_select(TenantUser.user_id)
            .join(Role, Role.id == TenantUser.role_id)
            .where(TenantUser.tenant_id == tenant_id, Role.code == "owner")
        )
    ).scalars()
    return list(rows)


async def _handle_platform_monitors(session, tenant_id, payload: dict) -> dict:
    """Synthetic probes + RUM monitors, deduplicated over a cooldown.

    Runs once per tenant row (the scheduler iterates tenants) — but probes
    are PLATFORM-level: only the run holding a short Redis lock actually
    fetches, so five tenant rows do not become five probe storms.
    """
    import json as _json

    from app.core.redis import get_redis
    from app.modules.platform.services import monitors

    redis = get_redis()
    lock_key = "platform:monitors:run-lock"
    if redis is not None:
        got_lock = await redis.set(lock_key, "1", nx=True, ex=240)
        if not got_lock:
            return {"skipped": "another worker holds the monitor lock"}

    try:
        probe_results = await monitors.run_probes()
        alerts = await monitors.evaluate_monitors(session)
        fresh = alerts if redis is None else await monitors.trip_if_new(redis, alerts)
        # Push: operators get an email the moment a monitor trips (contained —
        # an undeliverable alert never kills the job; the System tab still
        # shows it).
        # The glue lives HERE since 338b5dbc ("the monitors glue belongs to
        # the workers layer"): monitors evaluates, this module delivers. The
        # old `monitors.notify_operators(...)` call survived the move and
        # pointed at a function that no longer exists, so every
        # platform_monitors run died with AttributeError before it reached
        # _push_operator_emails — no operator email, no tenant alert, ever.
        await _push_operator_emails(session, fresh)
        for alert in fresh:
            logger.warning(
                "platform.monitor_tripped code=%s severity=%s detail=%s",
                alert.code,
                alert.severity,
                alert.detail,
            )
        if redis is not None and probe_results:
            await redis.set(
                "platform:monitors:last-trip",
                _json.dumps([a.as_dict() for a in alerts]),
                ex=24 * 3600,
            )

        # TENANT-SCOPED business health: the merchant's own alert feed. The
        # drain bound THIS tenant's GUC, so the evaluation is RLS-honest.
        tenant_alerts = await monitors.evaluate_tenant_monitors(session, tenant_id)
        tenant_fresh = tenant_alerts
        if redis is not None:
            tenant_fresh = await monitors.trip_if_new(redis, tenant_alerts, cooldown_minutes=720)
        if tenant_fresh:
            # The glue: monitors evaluates, notifications records — the two
            # modules never import each other (boundary discipline).
            from app.modules.notifications.service import NotificationService

            owner_ids = await _tenant_owner_ids(session, tenant_id)
            await NotificationService.record_monitor_alerts(
                session,
                tenant_id,
                owner_ids,
                [a.as_dict() for a in tenant_fresh],
            )

        return {
            "probes": len(probe_results),
            "alerts": len(alerts),
            "fresh": len(fresh),
            "tenant_alerts": len(tenant_fresh),
        }
    finally:
        if redis is not None:
            await redis.delete(lock_key)


register_job_handler("platform_monitors", _handle_platform_monitors)


async def _handle_sla_sweep(session, tenant_id, payload: dict) -> dict:
    """§46: mark first-response SLAs whose deadline has passed as breached."""
    from app.modules.operations.sla import SlaService

    return await SlaService.sweep(session, tenant_id)


register_job_handler("sla.sweep", _handle_sla_sweep)


async def _handle_assignment_sweep(session, tenant_id, payload: dict) -> dict:
    """Assign the unassigned backlog and escalate long-waiting conversations."""
    from app.workers.inbox_assignment import run_assignment_sweep

    return await run_assignment_sweep(session, tenant_id, payload)


register_job_handler("inbox.assignment_sweep", _handle_assignment_sweep)


async def _handle_retention(session, tenant_id, payload: dict) -> dict:
    """§52: enforce the tenant's RetentionPolicy rows.

    The caller (this scheduler) already bound the tenant GUC, which is what
    RetentionWorker.run_once expects.
    """
    from app.workers.retention_worker import RetentionWorker

    return await RetentionWorker.run_once(session, tenant_id)


register_job_handler("retention.run", _handle_retention)


async def _handle_analytics_rollup(session, tenant_id, payload: dict) -> dict:
    """Analytics daily aggregates + inventory snapshot for one tenant.

    The scheduler already bound the tenant GUC; rollups.run_daily only
    flushes — the scheduler owns the transaction.
    """
    from app.modules.analytics.rollups import run_daily

    return await run_daily(session, tenant_id, lookback_days=int(payload.get("lookback_days", 3)))


register_job_handler("analytics.daily_rollup", _handle_analytics_rollup)


async def _handle_partition_ensure(session, tenant_id, payload: dict) -> dict:
    """§56: make sure the next months' partitions exist.

    The DDL cannot be issued by this process: `sales_app` has no CREATE on
    schema public, so `app.core.partitioning` calls the SECURITY DEFINER
    maintenance functions the migration installs. A missing grant or a lagging
    migration therefore raises `PartitionMaintenanceUnavailable` and shows up in
    `scheduled_jobs.last_error` — which is the point. Silently reporting "0
    created" on a database where nothing can be created is how this repo's
    sweeps stayed dead for their whole life.
    """
    from app.core.partitioning import ensure_month_partitions

    months_ahead = int(payload.get("months_ahead", 3))
    created = await ensure_month_partitions(session, months_ahead=months_ahead)
    return {"created": created, "months_ahead": months_ahead}


register_job_handler("partition.ensure_months", _handle_partition_ensure)


async def _handle_retention_purge(session, tenant_id, payload: dict) -> dict:
    """§57: drop whole months, but only after every active tenant chose it.

    Deliberately one call, into the module that owns the decision. It must not
    reach for `partitioning.purge_month` directly: the consent gate is the only
    thing separating this from the `archive_old_rows` that was deleted for
    having no policy behind it.
    """
    from app.modules.analytics.retention import purge_expired_partitions

    return await purge_expired_partitions(session, tenant_id)


register_job_handler("retention.purge_partitions", _handle_retention_purge)


async def _handle_segments_recompute(session, tenant_id, payload: dict) -> dict:
    """§82: enqueue this tenant's segment recompute as a §84 Job.

    Deliberately NOT a direct recompute: the heavy DSL evaluation belongs to
    `job_runner`'s `segments.materialize` handler, where progress, retries and
    the operations job views apply — the scheduler row is only the wake-up.
    A still-pending job is not doubled: the sweep re-fires every 6 hours and
    a stalled runner must not turn it into a queue pile-up.
    """
    from app.modules.platform.models import Job
    from app.modules.platform.service import JobService

    pending = (
        await session.execute(
            select(Job.id)
            .where(
                Job.tenant_id == tenant_id,
                Job.kind == "segments.materialize",
                Job.status.in_(["queued", "processing", "retrying"]),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if pending is not None:
        return {"skipped": "pending", "job_id": str(pending)}
    job = await JobService.create(session, tenant_id, kind="segments.materialize")
    return {"job_id": str(job.id), "kind": job.kind}


register_job_handler("segments.recompute", _handle_segments_recompute)


async def _handle_media_rescan(session, tenant_id, payload: dict) -> dict:
    """ADR-062: give scanner-orphaned images a second verdict chance.

    The ingest scan runs on in-memory bytes; when clamd is down (or was never
    deployed yet) the row stays ``pending`` and no other code ever revisits
    it. This is the revisit. A no-scanner tenant is a cheap no-op, not an
    error — the sweep must not retry-loop against a decision not to scan.
    """
    from app.modules.conversations.media import MediaService

    scanned = await MediaService.rescan_pending_images(session, tenant_id)
    return {"scanned": scanned}


register_job_handler("media.rescan_pending_images", _handle_media_rescan)


async def _handle_journey_resume(session, tenant_id, payload: dict) -> dict:
    """§175: continue a journey run whose DELAY step has elapsed.

    The producer is ``marketing.journey._handle_delay``, which creates this
    row and parks the run at ``waiting_delay``. Until this handler existed the
    row had no handler at all: every delayed journey step was claimed, then
    written back ``failed / "no handler for journey.resume"``, so a journey
    stopped dead at its first wait and the merchant saw a run stuck in
    ``waiting_delay`` forever. That is this repo's named failure mode —
    built, unit-tested, never called — one level down from a whole worker.

    ``resume_after_delay`` owns the step bookkeeping (it is the journey
    module's own invariant, not the scheduler's); this handler only unmarshals
    the payload and reports what the run did next.
    """
    from uuid import UUID

    from app.core.errors import ValidationError
    from app.modules.marketing.journey import JourneyExecutionService

    run_id = payload.get("run_id")
    if not run_id:
        raise ValidationError("journey.resume payload carries no run_id")
    run = await JourneyExecutionService.resume_after_delay(session, tenant_id, UUID(str(run_id)))
    if run is None:
        return {"skipped": "not waiting", "run_id": str(run_id)}
    return {"run_id": str(run.id), "status": run.status, "step": run.current_step}


register_job_handler("journey.resume", _handle_journey_resume)


async def ensure_recurring_jobs() -> None:
    """Insert the recurring sweep jobs (per active tenant) if absent.

    Runs at scheduler start; ON CONFLICT DO NOTHING on the idempotency key
    makes it safe to call on every boot and from multiple replicas.

    ONE TRANSACTION PER TENANT with the GUC bound first. `scheduled_jobs` is
    FORCE RLS with `tenant_isolation` on both USING and WITH CHECK, so an INSERT
    with no `app.tenant_id` is rejected outright. The previous version read the
    tenant list and inserted every row inside one UNBOUND transaction, so every
    insert was rejected — which is exactly why the table was empty in production
    and no recurring sweep had ever run.
    """
    from sqlalchemy import select as sa_select
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.modules.identity.models import Tenant

    # `tenants` itself carries no RLS, so the enumeration needs no context.
    async with SessionLocal() as session:
        tenant_ids = (
            (await session.execute(sa_select(Tenant.id).where(Tenant.is_active))).scalars().all()
        )

    now = datetime.now(UTC)
    for tenant_id in tenant_ids:
        async with SessionLocal() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                for job_type, (_interval, payload) in RECURRING_JOBS.items():
                    # Insert-if-absent is the right key because a recurring sweep
                    # has exactly ONE logical occurrence per (job_type, tenant):
                    # there is no schedule table of future rows, the row IS the
                    # schedule and `_reschedule_recurring` re-arms THIS row in
                    # place after each run. So the row is made unique by its
                    # stable idempotency_key (`recurring:{job_type}:{tenant_id}`),
                    # backed by the uq_scheduled_jobs_idem UNIQUE constraint — a
                    # duplicate `(job_type, tenant)` pair is meaningless, there can
                    # only ever be one next-run. ON CONFLICT DO NOTHING on that key
                    # therefore makes this idempotent across boots and replicas:
                    # a restart never multiplies the sweep, and two workers racing
                    # at boot converge on a single row.
                    stmt = (
                        pg_insert(ScheduledJob)
                        .values(
                            tenant_id=tenant_id,
                            job_type=job_type,
                            status="queued",
                            run_at=now,
                            payload=payload,
                            attempts=0,
                            max_attempts=5,
                            idempotency_key=f"recurring:{job_type}:{tenant_id}",
                        )
                        # A recurring row that reached "failed" (five transient
                        # failures under the old terminal handling) is a dead
                        # schedule, not a finished job: revive it. Live rows
                        # (queued/retrying/processing) are untouched — the
                        # WHERE on the conflict update is what keeps a running
                        # sweep from being reset under its worker.
                        .on_conflict_do_update(
                            index_elements=["idempotency_key"],
                            set_={
                                "status": "queued",
                                "attempts": 0,
                                "run_at": now,
                                "next_attempt_at": None,
                            },
                            where=(ScheduledJob.status == "failed"),
                        )
                    )
                    await session.execute(stmt)
    if tenant_ids:
        logger.info("scheduler.recurring_jobs_ensured tenants=%d", len(tenant_ids))


class SchedulerWorker(StreamWorker):
    """Runs alongside stream consumers: polls scheduled_jobs for due work."""

    stream = "platform.events"  # participates in the worker process lifecycle
    group = "scheduler-workers"
    name = "scheduler-worker"
    poll_interval = 5.0

    #: True once the recurring jobs have been seeded. Observable on purpose: a
    #: boot that never seeded them must be detectable, instead of looking like a
    #: healthy poll loop over an empty table — which is how the RLS bug survived.
    bootstrap_done: bool = False

    #: How often recurring jobs are re-seeded after boot. Seeding only at
    #: boot meant a tenant created afterwards had NO recurring sweeps
    #: (digest, daily summary, retention, expiry…) until the next worker
    #: restart/deploy. The seeder is idempotent, so re-running it on this
    #: cadence is what gives new tenants their schedule.
    seed_interval_seconds: float = 300.0

    def __init__(self, bus) -> None:
        super().__init__(bus)
        self._global_sweeper_last_run: dict[str, float] = {}
        self._sweeper_heartbeat_at: float = 0.0
        self._last_seed_at: float | None = None
        # Instance state, not the shared class attribute (Review-3 F13): one
        # scheduler's bootstrap must not mark another's as done.
        self.bootstrap_done = False

    async def handle(self, event: Event) -> None:
        # The scheduler does not consume stream events; run() drives polling.
        return

    async def run(self) -> None:  # noqa: D102 — override: poll loop, no streams
        logger.info("scheduler.started consumer=%s", self.name)
        # Say out loud whether this process is allowed to touch a provider. Every
        # auth-email sweeper returns 0 in silence when it is not, so "no mail and
        # no error" used to be indistinguishable from "no mail to send".
        from app.core.config import get_settings

        _settings = get_settings()
        logger.info(
            "scheduler.email_delivery configured=%s sender=%s public_url=%s",
            _settings.auth_email_delivery_configured,
            _settings.email_from or "-",
            _settings.frontend_public_url or "-",
        )
        self._running = True
        # Global sweepers get their own clock. They used to be called between
        # tenant polls, so a single slow pass (fifty tenants, each draining its
        # own jobs) starved every five-second sweeper: queued auth mail waited
        # for a whole pass, and a pass could take longer than the mail was worth.
        sweeper_task = asyncio.create_task(self._global_sweeper_loop(), name="global-sweepers")
        try:
            await self._poll_loop()
        finally:
            self._running = False
            sweeper_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper_task

    async def _poll_loop(self) -> None:
        while self._running:
            await self._heartbeat()
            # Bootstrap is RETRIED, not attempted once. It used to run once inside
            # a try/except that only logged: a transient database blip at boot
            # therefore meant no recurring job was EVER seeded and nothing ever
            # retried — a permanent, invisible failure. The table being empty in
            # production is exactly how that looked from the outside.
            import time as _time

            seed_due = (
                not self.bootstrap_done
                or self._last_seed_at is None
                or _time.monotonic() - self._last_seed_at >= self.seed_interval_seconds
            )
            if seed_due:
                try:
                    await ensure_recurring_jobs()
                    self.bootstrap_done = True
                    self._last_seed_at = _time.monotonic()
                except Exception:  # noqa: BLE001 — never block the poll loop
                    logger.exception("scheduler.bootstrap_failed — retrying next poll")
            try:
                processed = await self._poll_once()
            except Exception:  # noqa: BLE001 — scheduler must survive anything
                logger.exception("scheduler.poll_failed")
                processed = 0
            if not processed:
                await asyncio.sleep(self.poll_interval)

    async def _global_sweeper_loop(self) -> None:
        """Run due global sweepers every couple of seconds, independently."""
        while self._running:
            from app.workers.heartbeat import write_heartbeat

            write_heartbeat("global-sweepers")
            try:
                await self._run_global_sweepers()
            except Exception:  # noqa: BLE001 — this task must outlive any one sweeper
                logger.exception("scheduler.sweeper_loop_failed")
            await asyncio.sleep(_GLOBAL_SWEEPER_TICK)

    async def _run_global_sweepers(self) -> int:
        import time

        now_monotonic = time.monotonic()
        processed = 0
        ran: list[str] = []
        for name, (interval, handler) in GLOBAL_SWEEPERS.items():
            last_run = self._global_sweeper_last_run.get(name)
            if last_run is not None and now_monotonic - last_run < interval.total_seconds():
                continue
            # Mark due before calling. A failing maintenance action must not
            # create a hot loop; the normal interval retries it.
            self._global_sweeper_last_run[name] = now_monotonic
            ran.append(name)
            try:
                # Review-2 HIGH-2: a hung sweeper must not starve the 5s
                # auth-email sweepers behind it in this sequential loop.
                processed += int(
                    await asyncio.wait_for(handler(), timeout=self._handler_timeout()) or 0
                )
            except Exception:  # noqa: BLE001 — one global task cannot kill scheduling
                logger.exception("scheduler.global_sweeper_failed name=%s", name)
                # Review-3 F13: a transient failure retries within a minute,
                # not after the full (possibly hourly) interval. The
                # mark-before-call above still prevents a hot loop.
                retry_in = min(60.0, interval.total_seconds())
                self._global_sweeper_last_run[name] = (
                    now_monotonic - interval.total_seconds() + retry_in
                )
        # A once-a-minute heartbeat: without it, "the sweeper never ran" and
        # "the sweeper ran and found nothing" are the same silence, which is how
        # queued auth mail sat undelivered with a healthy-looking log.
        if now_monotonic - self._sweeper_heartbeat_at > 60:
            self._sweeper_heartbeat_at = now_monotonic
            logger.info(
                "scheduler.sweepers_ran ran=%s processed=%s",
                ",".join(ran) or "-",
                processed,
            )
        return processed

    async def _poll_once(self) -> int:
        """Claim and run due jobs for every active tenant.

        ONE TRANSACTION PER TENANT with the GUC bound, because `scheduled_jobs`
        is FORCE RLS: the claim query used to run unbound and therefore matched
        ZERO rows on every poll, forever — the scheduler was polling an empty
        view while logging a healthy loop. `tenants` has no RLS, so the
        enumeration itself needs no context. Same shape as retention_worker.
        """
        from app.modules.identity.models import Tenant

        async with SessionLocal() as session:
            tenant_ids = (
                (await session.execute(select(Tenant.id).where(Tenant.is_active))).scalars().all()
            )

        processed = 0
        for tenant_id in tenant_ids:
            # One tenant's failure outside the per-job savepoint (claim
            # query, commit, connection drop) must not abort the poll for
            # every tenant after it — with unordered enumeration a poison
            # tenant could starve the rest on every pass.
            try:
                async with SessionLocal() as session:
                    async with session.begin():
                        await bind_tenant(session, tenant_id)
                        processed += await self._drain_tenant(session, tenant_id)
            except Exception:  # noqa: BLE001 — isolate, then keep draining
                logger.exception("scheduler.tenant_poll_failed tenant=%s", tenant_id)
        return processed

    async def _drain_tenant(self, session, tenant_id) -> int:
        """Claim and execute this tenant's due jobs inside the caller's tx."""
        processed = 0
        now = datetime.now(UTC)
        rows = (
            (
                await session.execute(
                    select(ScheduledJob)
                    .where(
                        ScheduledJob.tenant_id == tenant_id,
                        ScheduledJob.status.in_(["queued", "retrying"]),
                        ScheduledJob.run_at <= now,
                        (ScheduledJob.next_attempt_at.is_(None))
                        | (ScheduledJob.next_attempt_at <= now),
                    )
                    # Fairness/order defined (Review-3 F13): oldest due first.
                    .order_by(ScheduledJob.run_at, ScheduledJob.created_at)
                    .with_for_update(skip_locked=True)
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        for job in rows:
            if job.idempotency_key:
                claimed = (
                    await session.execute(
                        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
                        {"key": job.idempotency_key},
                    )
                ).scalar()
                if not claimed:
                    continue
            handler = _HANDLERS.get(job.job_type)
            job.attempts += 1
            job.status = "processing"
            if handler is None:
                job.last_error = f"no handler for {job.job_type}"
                # A recurring schedule must survive a deploy where its
                # handler is briefly unregistered, for the same reason it
                # survives exhausted attempts: failed here deletes the
                # schedule. Re-arm it; the error stays visible on the row.
                rearm = recurring_failure_outcome(
                    job.job_type,
                    attempts=job.max_attempts,
                    max_attempts=job.max_attempts,
                    now=now,
                )
                if rearm is not None:
                    logger.error(
                        "scheduler.recurring_no_handler job_type=%s tenant=%s "
                        "— re-armed for next interval",
                        job.job_type,
                        tenant_id,
                    )
                    for field, value in rearm.items():
                        setattr(job, field, value)
                else:
                    job.status = "failed"
                processed += 1
                continue
            try:
                # SAVEPOINT per job. A handler that raises a *database* error
                # aborts the enclosing transaction, so the next statement in the
                # batch (the advisory lock of job #2) died with
                # InFailedSQLTransaction, the whole per-tenant transaction rolled
                # back, and nothing was ever recorded: 836 rows sat at
                # attempts=0 with an empty last_error while every poll re-ran the
                # same broken handler. Rolling back to the savepoint keeps the
                # session usable, so one bad job can no longer stop the other
                # eighteen — and its own error is persisted for the next reader.
                async with session.begin_nested():
                    # Already bound by _poll_once; re-binding is harmless and
                    # keeps _drain_tenant safe to call from anywhere.
                    await bind_tenant(session, job.tenant_id)
                    # Review-2 HIGH-2: bound the handler; TimeoutError lands
                    # in the failure path below (backoff/retrying/failed)
                    # instead of wedging every tenant behind this one.
                    result = await asyncio.wait_for(
                        handler(session, job.tenant_id, job.payload or {}),
                        timeout=self._handler_timeout(),
                    )
                    job.result = result or {}
                    # Recurring sweeps re-arm this row; one-shot jobs finish.
                    if not await self._reschedule_recurring(session, job, now):
                        job.status = "completed"
            except Exception as exc:  # noqa: BLE001
                # Backoff with jitter — the previous code left
                # next_attempt_at NULL, burning all 5 attempts in ~25s.
                job.last_error = str(exc)[:500]
                rearm = recurring_failure_outcome(
                    job.job_type,
                    attempts=job.attempts,
                    max_attempts=job.max_attempts,
                    now=now,
                )
                if rearm is not None:
                    # Never terminally fail a schedule (see the helper):
                    # keep last_error, run again next interval.
                    logger.error(
                        "scheduler.recurring_exhausted job_type=%s tenant=%s "
                        "error=%s — re-armed for next interval",
                        job.job_type,
                        tenant_id,
                        job.last_error,
                    )
                    for field, value in rearm.items():
                        setattr(job, field, value)
                elif job.attempts >= job.max_attempts:
                    job.status = "failed"
                else:
                    job.status = "retrying"
                    base = min(2.0 * (2 ** (job.attempts - 1)), 300.0)
                    # Jitter floor base/2 (Review-3 F13): uniform(0, base)
                    # could retry ~instantly against a down dependency.
                    job.next_attempt_at = now + timedelta(seconds=random.uniform(base / 2, base))
            processed += 1
        return processed

    async def _reschedule_recurring(self, session, job: ScheduledJob, now: datetime) -> bool:
        """Recurring sweeps re-arm the SAME row for their next occurrence.

        Returns True when the job was re-armed (caller must not mark it
        completed), False for one-shot jobs.

        Re-arming in place — instead of inserting a second row carrying the
        same stable key — is required for correctness: `idempotency_key` is
        UNIQUE (uq_scheduled_jobs_idem), the flush lands at commit time
        (OUTSIDE the per-job try/except), so the duplicate insert rolled back
        the entire claim batch. Every poll re-claimed the same job and failed
        the same way: reconcile/expire sweeps never ran at all.
        """
        if job.job_type not in RECURRING_JOBS or not job.tenant_id:
            return False
        interval, payload = RECURRING_JOBS[job.job_type]
        job.status = "queued"
        job.run_at = now + interval
        job.attempts = 0
        job.next_attempt_at = None
        job.last_error = None
        job.payload = payload
        return True


async def _handle_eta_deliver(session, tenant_id, payload: dict) -> dict:
    """Send what is due for every ETA till of this store (see ``deliver_tenant``)."""
    from app.modules.einvoice.providers.eta.delivery import deliver_tenant, notify_owners

    result = await deliver_tenant(session, tenant_id)
    await notify_owners(
        session, tenant_id, result["attention"], await _tenant_owner_ids(session, tenant_id)
    )
    return result


register_job_handler("einvoice.eta_deliver", _handle_eta_deliver)


async def _handle_secret_rotation_sweep(session, tenant_id, payload: dict) -> dict:
    """§69: flag secrets past their rotation window and notify the owner.

    Reads ``security.api_key_rotation_days`` through the settings_read resolver
    (the single settings read path), finds active ``SecretReference`` rows whose
    ``rotated_at`` exceeds the window, and creates one notification per owner
    per overdue key (deduped per day so a persistent overdue reminds once).
    """
    from app.core.api_key_rotation import due_secret_references
    from app.modules.notifications.service import NotificationService

    due = await due_secret_references(session, tenant_id)
    if not due:
        return {"due": 0}

    owner_ids = await _tenant_owner_ids(session, tenant_id)
    if not owner_ids:
        return {"due": len(due), "notifications": 0}

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    created = 0
    for ref in due:
        dedup = f"secret_rotation:{ref['id']}:{today}"
        # JSONB-safe copy: UUIDs and datetimes are not JSON-serializable.
        safe_payload = {
            "id": str(ref["id"]),
            "provider": ref["provider"],
            "vault_key": ref["vault_key"],
            "rotated_at": ref["rotated_at"].isoformat() if ref["rotated_at"] else None,
            "version": ref["version"],
        }
        for uid in owner_ids:
            await NotificationService.create(
                session,
                tenant_id,
                uid,
                kind="security",
                title="API key rotation due",
                title_ar="حان وقت تدوير مفتاح API",
                body=(
                    f"The key for {ref['provider']} "
                    f"(vault: {ref['vault_key']}, version {ref['version']}) "
                    f"is past its rotation window and should be rotated."
                ),
                body_ar=(
                    f"انتهت مهلة تدوير المفتاح الخاص بـ {ref['provider']} "
                    f"(الإصدار {ref['version']}) — دوّر المفتاح الآن من إعدادات الأمان."
                ),
                payload=safe_payload,
                dedup_key=dedup,
            )
            created += 1
    return {"due": len(due), "notifications": created}


register_job_handler("secret_rotation_sweep", _handle_secret_rotation_sweep)


async def _handle_low_stock_alerts(session, tenant_id, payload: dict) -> dict:
    """§settings: notifications.low_stock_alert — check for low stock and notify owners.

    Gated by the setting: if disabled, this is a no-op. When enabled, finds
    variants at or below their reorder level — the one low-stock definition
    (settings map D22, phase 6) — and creates one notification per owner
    (deduped per variant+warehouse per day so a persistent shortage reminds
    once, not every sweep).
    """
    from app.modules.inventory.services.reporting import InventoryReportingService
    from app.modules.notifications.service import NotificationService
    from app.modules.settings.service import SettingsService

    enabled = await SettingsService(session, tenant_id).value("notifications.low_stock_alert")
    if not enabled:
        return {"skipped": True, "reason": "low_stock_alert disabled"}

    alerts = await InventoryReportingService.low_stock_alerts(session, tenant_id)
    owner_ids = await _tenant_owner_ids(session, tenant_id)
    # Data truth: one UNREAD low-stock row per variant+warehouse, matching
    # the current low-stock count. The per-day dedup accumulated a new
    # unread row daily for the same shortage (live: 26/28 notifications
    # vs 8 low variants), and rows for restocked variants never cleared.
    # Supersede every earlier unread low-stock row for these owners; the
    # loop below re-creates today's row for variants still low.
    from sqlalchemy import update as _update

    from app.modules.notifications.models import Notification

    if owner_ids:
        await session.execute(
            _update(Notification)
            .where(
                Notification.tenant_id == tenant_id,
                Notification.user_id.in_(owner_ids),
                Notification.kind == "low_stock",
                Notification.read_at.is_(None),
            )
            .values(read_at=datetime.now(UTC))
        )
    if not alerts:
        return {"alerts": 0}
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    created = 0
    for alert in alerts:
        dedup = f"low_stock:{alert['variant_id']}:{alert['warehouse_id']}:{today}"
        # L1: the payload is rendered in the bell — it carries no ids. The
        # variant/warehouse stay in the dedup key, which is never shown.
        # The body never falls back to a raw UUID either: an unlabeled
        # variant reads "Unknown variant".
        variant_label = alert.get("variant_label") or "Unknown variant"
        warehouse_name = alert.get("warehouse_name") or "Unknown warehouse"
        payload = {k: v for k, v in alert.items() if k not in ("variant_id", "warehouse_id")}
        for uid in owner_ids:
            await NotificationService.create(
                session,
                tenant_id,
                uid,
                kind="low_stock",
                title="Low stock alert",
                title_ar="تنبيه انخفاض المخزون",
                body=(
                    f"{variant_label} in {warehouse_name} "
                    f"is at {alert['available']} (min: {alert['min_stock']})."
                ),
                body_ar=(
                    f"{variant_label} في {warehouse_name} "
                    f"وصل إلى {alert['available']} (الحد الأدنى: {alert['min_stock']})."
                ),
                payload=payload,
                dedup_key=dedup,
            )
            created += 1
    return {"alerts": len(alerts), "notifications": created}


register_job_handler("inventory.low_stock_alerts", _handle_low_stock_alerts)


async def _handle_payable_alerts(session, tenant_id, payload: dict) -> dict:
    """Supplier money due soon/overdue + stale partial receipts -> bell.

    The purchasing service decides WHAT is alertable (same numbers as the
    aging screen); this handler only delivers it to owners, like the
    low-stock sweep. Sound/preferences ride NotificationService routing.
    """
    from app.modules.notifications.service import NotificationService
    from app.modules.purchasing.service import SupplierService

    alerts = await SupplierService.payable_alerts(session, tenant_id)
    if not alerts:
        return {"alerts": 0, "notifications": 0}
    owner_ids = await _tenant_owner_ids(session, tenant_id)
    created = 0
    copy = {
        "supplier_payment_overdue": (
            "Supplier payment overdue",
            "دفعة مورد متأخرة",
            "Payment of {amount} to {supplier} on {number} was due {due}.",
            "دفعة {amount} للمورد {supplier} على {number} استحقت في {due}.",
        ),
        "supplier_payment_due_soon": (
            "Supplier payment due soon",
            "دفعة مورد قرب استحقاقها",
            "Payment of {amount} to {supplier} on {number} is due {due}.",
            "دفعة {amount} للمورد {supplier} على {number} تستحق في {due}.",
        ),
        "supplier_return_pending": (
            "Supplier return awaiting decision",
            "مرتجع مورد بانتظار القرار",
            "Return {number} to {supplier} worth {amount} has waited {days} days.",
            "المرتجع {number} للمورد {supplier} بقيمة {amount} بانتظار القرار منذ {days} أيام.",
        ),
        "purchase_partial_pending": (
            "Partial receipt still pending",
            "استلام جزئي لم يكتمل",
            "{number} from {supplier} still has {qty} units pending.",
            "{number} من {supplier} ما تزال تنقصه {qty} قطعة.",
        ),
    }
    for alert in alerts:
        title, title_ar, body_t, body_ar_t = copy[alert["kind"]]
        fields = {
            "amount": f"{alert['amount']:.2f}" if alert.get("amount") is not None else "",
            "supplier": alert.get("supplier_name") or "بدون مورد",
            "number": alert["number"],
            "due": alert["due_date"].isoformat() if alert.get("due_date") else "",
            "qty": alert.get("remaining_quantity") or "",
            "days": alert.get("days_overdue") or "",
        }
        for uid in owner_ids:
            await NotificationService.create(
                session,
                tenant_id,
                uid,
                kind=alert["kind"],
                title=title,
                title_ar=title_ar,
                body=body_t.format(**fields),
                body_ar=body_ar_t.format(**fields),
                action_url=alert["action_url"],
                payload={
                    "purchase_order_id": (
                        str(alert["purchase_order_id"]) if alert.get("purchase_order_id") else None
                    ),
                    "supplier_return_id": (
                        str(alert["supplier_return_id"])
                        if alert.get("supplier_return_id")
                        else None
                    ),
                    "number": alert["number"],
                },
                dedup_key=alert["dedup_key"],
            )
            created += 1
    return {"alerts": len(alerts), "notifications": created}


register_job_handler("purchasing.payable_alerts", _handle_payable_alerts)


async def _handle_auto_close_shifts(session, tenant_id, payload: dict) -> dict:
    """§settings: branch.auto_close_shift — auto-close POS sessions past shift_end_time.

    Finds OPEN pos_sessions whose opened_at is older than today's shift_end_time
    and closes them (record-only close, no counted cash). Gated by the tenant's
    ``branch.auto_close_shift`` setting; ``branch.shift_end_time`` sets the cutoff.
    """
    from app.modules.settings.service import SettingsService

    auto_close = await SettingsService(session, tenant_id).value("branch.auto_close_shift")
    if not auto_close:
        return {"skipped": True, "reason": "auto_close_shift disabled"}

    shift_end = await SettingsService(session, tenant_id).value("branch.shift_end_time")
    shift_end = str(shift_end or "23:59")

    from sqlalchemy import select

    from app.modules.pos.models import PosSession

    now = datetime.now(UTC)
    # Build today's cutoff timestamp from shift_end_time (HH:MM).
    try:
        hh, mm = shift_end.split(":")
        cutoff = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    except (ValueError, AttributeError):
        cutoff = now

    if now < cutoff:
        return {"skipped": True, "reason": "before shift_end_time"}

    open_sessions = (
        (
            await session.execute(
                select(PosSession.id).where(
                    PosSession.tenant_id == tenant_id,
                    PosSession.status == "OPEN",
                    PosSession.opened_at < cutoff,
                )
            )
        )
        .scalars()
        .all()
    )

    if not open_sessions:
        return {"closed": 0}

    from app.modules.pos.service import PosService

    closed = 0
    for sid in open_sessions:
        try:
            async with session.begin_nested():
                await PosService.close_session(session, tenant_id, sid, shift_override=True)
                closed += 1
        except Exception:  # noqa: BLE001 — one stuck session must not block the rest
            pass
    return {"closed": closed, "shift_end_time": shift_end}


register_job_handler("pos.auto_close_shifts", _handle_auto_close_shifts)


async def _handle_audit_retention_sweep(session, tenant_id, payload: dict) -> dict:
    """§settings: security.audit_retention_days — delete audit logs older than the window.

    Reads the tenant-level setting; ``0`` means no deletion (skip). Otherwise
    deletes ``audit_logs`` rows for THIS tenant whose ``created_at`` is older
    than ``now - retention_days``. Tenant-scoped by construction: the scheduler
    binds the tenant GUC before calling this handler, so the DELETE only
    touches this tenant's rows even without an explicit tenant_id filter (the
    filter is kept for clarity and for tests that run without RLS).
    """
    from app.modules.settings.service import SettingsService

    days = await SettingsService(session, tenant_id).value("security.audit_retention_days")
    if not days or int(days) <= 0:
        return {"skipped": True, "reason": "retention disabled (0 days)"}

    from sqlalchemy import delete

    from app.modules.platform.models import AuditLog

    cutoff = datetime.now(UTC) - timedelta(days=int(days))
    result = await session.execute(
        delete(AuditLog).where(
            AuditLog.tenant_id == tenant_id,
            AuditLog.created_at < cutoff,
        )
    )
    return {"deleted": result.rowcount, "retention_days": int(days)}


register_job_handler("audit_retention_sweep", _handle_audit_retention_sweep)


async def _handle_ai_canary_monitor(session, tenant_id, payload: dict) -> dict:
    """§169: one monitor pass over this tenant's canarying evaluations.

    The measurement half existed (``measure_canary``) but no caller ever ran
    it and nothing could ramp, so every approved canary sat at ``canary_5``
    forever. This recurring job is the producer that was missing: measure
    each canary from finished runs, then ramp one step (or roll back on a
    degraded rate). A canary with too few runs is left where it is and
    reported ``unmeasured`` — the monitor never invents a rate to unstick it.
    """
    from app.modules.ai.evaluation import AIEvaluationService

    outcomes = await AIEvaluationService.run_canary_monitor(session, tenant_id)
    moved = [o for o in outcomes if o.get("outcome", "").startswith("canary_")]
    logger.info(
        "scheduler.ai_canary_monitor tenant=%s canaries=%d ramped=%d unmeasured=%d",
        tenant_id,
        len(outcomes),
        len(moved),
        sum(1 for o in outcomes if o.get("outcome") == "unmeasured"),
    )
    return {"canaries": len(outcomes), "outcomes": outcomes}


register_job_handler("ai.canary_monitor", _handle_ai_canary_monitor)


async def _handle_ai_handover_escalation(session, tenant_id, payload: dict) -> dict:
    """Escalate open handovers past their SLA deadline (I10)."""
    from app.modules.ai.handover import escalate_overdue_handovers

    outcomes = await escalate_overdue_handovers(session, tenant_id)
    if outcomes:
        logger.warning(
            "scheduler.ai_handover_escalation tenant=%s escalated=%d",
            tenant_id,
            len(outcomes),
        )
    return {"escalated": len(outcomes), "outcomes": outcomes}


register_job_handler("ai.handover_escalation", _handle_ai_handover_escalation)


async def _handle_ai_production_eval(session, tenant_id, payload: dict) -> dict:
    """Daily deterministic production evaluation (no model spend)."""
    from app.modules.ai.production_eval import produce_production_evaluations

    outcomes = await produce_production_evaluations(session, tenant_id, days=7)
    logger.info(
        "scheduler.ai_production_eval tenant=%s agents=%d measured=%d",
        tenant_id,
        len(outcomes),
        sum(1 for o in outcomes if o.get("outcome") in ("passed", "failed")),
    )
    return {"agents": len(outcomes), "outcomes": outcomes}


register_job_handler("ai.production_eval", _handle_ai_production_eval)


async def _handle_ai_reasoning_purge(session, tenant_id, payload: dict) -> dict:
    """Strip stored model thinking from traces older than the retention window.

    ``ai_chat_messages.trace`` keeps raw model thinking for the timing report
    and audit, but not forever: ``purge_stale_reasoning`` strips the reasoning
    keys and leaves the measured steps and the summary. Tenant-scoped by
    construction: the scheduler binds the tenant GUC before calling this
    handler, so the purge only touches this tenant's rows.
    """
    from app.modules.ai.chat.trace import purge_stale_reasoning

    touched = await purge_stale_reasoning(session)
    logger.info("scheduler.ai_reasoning_purge tenant=%s rows=%d", tenant_id, touched)
    return {"rows_purged": touched}


register_job_handler("ai.reasoning_purge", _handle_ai_reasoning_purge)


async def _handle_voice_transcript_purge(session, tenant_id, payload: dict) -> dict:
    """Delete voice transcripts older than the owner's retention window.

    ``voice.transcript_retention_days`` (default 30); ``0`` means keep forever
    (skip). Only the words go: ``purge_stale_voice_transcripts`` deletes the
    ``ai_chat_messages`` rows a spoken turn became and leaves the call's own
    record (``voice_turns``), recent transcripts, typed messages, and other
    tenants' rows alone. Tenant-scoped by construction: the scheduler binds the
    tenant GUC before calling this handler, and the purge carries the tenant
    filter anyway.
    """
    from app.modules.settings.service import SettingsService

    days = await SettingsService(session, tenant_id).value("voice.transcript_retention_days")
    if not days or int(days) <= 0:
        return {"skipped": True, "reason": "retention disabled (0 days)"}

    from app.modules.voice.application.transcript_sync import (
        purge_stale_voice_transcripts,
    )

    deleted = await purge_stale_voice_transcripts(session, tenant_id=tenant_id, days=int(days))
    logger.info("scheduler.voice_transcript_purge tenant=%s rows=%d", tenant_id, deleted)
    return {"deleted": deleted, "retention_days": int(days)}


register_job_handler("voice.transcript_purge", _handle_voice_transcript_purge)


async def _handle_notification_digest_send(session, tenant_id, payload: dict) -> dict:
    """Deliver pending notification digest groups (gap 13).

    Hourly sweep: ``NotificationService.send_due_digests`` decides, per
    group, whether its window has passed (hourly/daily mode age, or a
    quiet-hours hold that has ended) and stages one summary email/push per
    due group. Quiet owners are skipped, never overridden.
    """
    from app.modules.notifications.service import NotificationService

    result = await NotificationService.send_due_digests(session, tenant_id)
    logger.info("scheduler.notifications_digest_send tenant=%s %s", tenant_id, result)
    return result


register_job_handler("notifications.digest_send", _handle_notification_digest_send)


def daily_summary_window(now_utc: datetime, tenant_timezone: str | None):
    """(local date label, window start UTC, window end UTC) for the summary.

    Review-2 MED-4: the day is the TENANT's local day (``tenants.timezone``
    via the analytics resolver), not the UTC calendar day — a Cairo shop's
    summary used to count from 02:00 local and dedup on the wrong date.
    The send HOUR is still the recurring schedule's drift-prone interval;
    anchoring it (e.g. 21:00 local, completed day) is a product call for
    the owner, deliberately not guessed here.
    """
    from app.modules.analytics.timekit import merchant_day, merchant_day_window

    label_day = merchant_day(now_utc, tenant_timezone)
    start, end = merchant_day_window(label_day, tenant_timezone)
    return label_day.isoformat(), start, end


async def _handle_daily_sales_summary(session, tenant_id, payload: dict) -> dict:
    """One in-app sales summary per day (gap 12), in plain Arabic.

    Today's orders (the tenant's LOCAL day, excluding cancelled), counted
    and totalled per currency, as a single bell row per owner (deduped per
    local day, so a second run the same day is a no-op). A day with no
    orders writes nothing — a daily "zero sales" row is noise, not
    information. Email/push follow the workspace masters, the person's
    channels, quiet hours and digest mode through ``create``'s routing,
    like every other notification.
    """
    from app.modules.identity.models import Tenant
    from app.modules.notifications.service import NotificationService, format_money_ar

    _tz_row = (
        await session.execute(
            select(Tenant.timezone, Tenant.country_code).where(Tenant.id == tenant_id)
        )
    ).first()
    from app.core.shop_timezone import shop_timezone

    tenant_timezone = shop_timezone(_tz_row[0], _tz_row[1]) if _tz_row else None
    today, start, end = daily_summary_window(datetime.now(UTC), tenant_timezone)
    rows = (
        await session.execute(
            text(
                "SELECT currency, COUNT(*), COALESCE(SUM(grand_total), 0) "
                "FROM orders WHERE tenant_id = :tid AND created_at >= :start "
                "AND created_at < :end "
                "AND status <> 'cancelled' GROUP BY currency ORDER BY currency"
            ),
            {"tid": str(tenant_id), "start": start, "end": end},
        )
    ).all()
    total_orders = sum(int(r[1]) for r in rows)
    if total_orders == 0:
        return {"orders": 0, "notifications": 0}
    totals_ar = "، ".join(format_money_ar(r[2], r[0]) for r in rows)
    owner_ids = await _tenant_owner_ids(session, tenant_id)
    created = 0
    for uid in owner_ids:
        # One summary per day per owner: the dedup_key below makes a second
        # run a no-op in ``create`` — but ``create`` still returns the
        # existing row, so count only rows this run actually created.
        already = (
            await session.execute(
                text(
                    "SELECT 1 FROM notifications WHERE tenant_id = :tid "
                    "AND user_id = :uid AND dedup_key = :key LIMIT 1"
                ),
                {
                    "tid": str(tenant_id),
                    "uid": str(uid),
                    "key": f"daily_sales_summary:{today}",
                },
            )
        ).first()
        if already is not None:
            continue
        await NotificationService.create(
            session,
            tenant_id,
            uid,
            kind="daily_sales_summary",
            title=f"Daily sales summary — {today}",
            title_ar=f"ملخص مبيعات اليوم — {today}",
            body=f"Today: {total_orders} order(s), total {totals_ar}.",
            body_ar=(
                f"مبيعات اليوم: {total_orders} طلب بقيمة {totals_ar}. "
                "افتح لوحة المبيعات لمراجعة التفاصيل."
            ),
            payload={
                "date": today,
                "orders": total_orders,
                "totals": {r[0]: str(r[2]) for r in rows},
            },
            dedup_key=f"daily_sales_summary:{today}",
        )
        created += 1
    logger.info(
        "scheduler.daily_sales_summary tenant=%s orders=%d notifications=%d",
        tenant_id,
        total_orders,
        created,
    )
    return {"orders": total_orders, "notifications": created}


register_job_handler("notifications.daily_sales_summary", _handle_daily_sales_summary)


async def _handle_activity_exception_digest(session, tenant_id, payload: dict) -> dict:
    """Daily operations-log exception digest to owner/admin.

    Counts only exceptions above the documented threshold (activity.service:
    voids, discounts over DISCOUNT_ALERT_PCT, price/permission changes, drawer
    variance at least VARIANCE_ALERT_AMOUNT). A quiet day writes nothing.
    Deduped per tenant-local day; sound/channels/quiet hours follow the global
    notification routing in ``create`` — the log page itself makes no sound.
    """
    from app.modules.activity.service import ActivityService
    from app.modules.identity.models import Tenant
    from app.modules.notifications.service import NotificationService, role_user_ids
    from app.modules.settings.service import SettingsService

    enabled = await SettingsService(session, tenant_id).value("notifications.exception_digest")
    if enabled is False:
        return {"skipped": True, "reason": "exception_digest disabled"}
    _tz_row = (
        await session.execute(
            select(Tenant.timezone, Tenant.country_code).where(Tenant.id == tenant_id)
        )
    ).first()
    from app.core.shop_timezone import shop_timezone

    tenant_timezone = shop_timezone(_tz_row[0], _tz_row[1]) if _tz_row else None
    today, start, end = daily_summary_window(datetime.now(UTC), tenant_timezone)
    counts = await ActivityService.digest_counts(session, tenant_id, date_from=start, date_to=end)
    alerting = (
        counts["voids"]
        + counts["big_discounts"]
        + counts["price_changes"]
        + counts["permission_changes"]
        + counts["drawer_variances"]
    )
    if alerting == 0:
        return {"exceptions": counts["exceptions"], "notifications": 0}
    parts_ar = []
    if counts["voids"]:
        parts_ar.append(f"إلغاء فواتير: {counts['voids']}")
    if counts["big_discounts"]:
        parts_ar.append(f"خصومات كبيرة: {counts['big_discounts']}")
    if counts["price_changes"]:
        parts_ar.append(f"تغيير أسعار: {counts['price_changes']}")
    if counts["permission_changes"]:
        parts_ar.append(f"تغيير صلاحيات: {counts['permission_changes']}")
    if counts["drawer_variances"]:
        parts_ar.append(f"عجز/زيادة درج: {counts['drawer_variances']}")
    created = 0
    for uid in await role_user_ids(session, tenant_id, ("owner", "admin")):
        already = (
            await session.execute(
                text(
                    "SELECT 1 FROM notifications WHERE tenant_id = :tid "
                    "AND user_id = :uid AND dedup_key = :key LIMIT 1"
                ),
                {
                    "tid": str(tenant_id),
                    "uid": str(uid),
                    "key": f"activity_exception_digest:{today}",
                },
            )
        ).first()
        if already is not None:
            continue
        await NotificationService.create(
            session,
            tenant_id,
            uid,
            kind="activity_exception_digest",
            title=f"Operations-log exceptions — {today}",
            title_ar=f"استثناءات سجل العمليات — {today}",
            body="; ".join(parts_ar),
            body_ar="؛ ".join(parts_ar) + ". افتح سجل العمليات للمراجعة.",
            action_url="/cashier/activity-log?exceptions=1",
            payload={"date": today, "counts": counts},
            dedup_key=f"activity_exception_digest:{today}",
        )
        created += 1
    logger.info(
        "scheduler.activity_exception_digest tenant=%s alerting=%d notifications=%d",
        tenant_id,
        alerting,
        created,
    )
    return {"exceptions": counts["exceptions"], "notifications": created}


register_job_handler("activity.exception_digest", _handle_activity_exception_digest)
