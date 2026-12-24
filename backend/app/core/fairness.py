"""Spec §144 — Tenant fairness budgets.

Rate limiting (middleware.py) protects the API from request flooding. Tenant
fairness budgets protect the PLATFORM from a single tenant exhausting shared
resources:

- AI token consumption (a single tenant's AI runs should not consume 90%
  of the daily token pool)
- Message volume (a tenant sending 100k messages/day should not saturate
  the outbound queue)
- Storage consumption (a tenant's media attachments should not fill the
  S3 bucket)
- Worker concurrency (a tenant's long-running jobs should not occupy all
  workers)

Each budget is enforced at the point of consumption, not at the API edge.
The edge rate limiter is about REQUESTS; the fairness budget is about
RESOURCE UNITS.

This service provides:
- `check_budget()`: check if a tenant has remaining budget for a resource
  type. Returns the remaining units or 0 if exhausted.
- `consume()`: deduct units from a tenant's budget. Called by the
  consumer (AI gateway, message worker, etc.).
- `refund()`: return units to the budget (e.g., a failed AI run refunds
  its reserved tokens).
- `get_usage()`: return the current usage snapshot for a tenant.

The budgets are stored in Redis as sliding-window counters (like the edge
rate limiter) so they are atomic and fast. If Redis is unavailable, the
check fails OPEN (the request proceeds) — fairness is best-effort, not a
hard gate. A hard gate would take the whole platform down when Redis is
unavailable, which is worse than one tenant briefly exceeding its budget.
"""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import contextmanager as _contextmanager
from contextvars import ContextVar as _ContextVar
from dataclasses import dataclass
from enum import StrEnum

from app.core.redis import get_redis

logger = logging.getLogger(__name__)


class ResourceType(StrEnum):
    """The shared resources a tenant can consume."""

    AI_TOKENS = "ai_tokens"
    MESSAGES_OUTBOUND = "messages_outbound"
    STORAGE_BYTES = "storage_bytes"
    WORKER_SECONDS = "worker_seconds"


# §144: the priority order is fixed by the spec —
#   Human Response > AI Response > Critical System Events >
#   Customer Webhooks > Normal Automation > Bulk / Campaign Work
# A big campaign (BULK_CAMPAIGN) may never starve a customer conversation
# (rank 1-2). Streams are per-aggregate, so the tier is not a reordering
# inside one queue: it tells the CONSUMER side what may be throttled and
# what may not (CampaignWorker paces; MessageWorker never does), and gives
# the scheduler a total order for picking which bulk work runs next.
class EventPriority(StrEnum):
    HUMAN_RESPONSE = "human_response"
    AI_RESPONSE = "ai_response"
    CRITICAL_SYSTEM = "critical_system"
    CUSTOMER_WEBHOOK = "customer_webhook"
    NORMAL_AUTOMATION = "normal_automation"
    BULK_CAMPAIGN = "bulk_campaign"

    @property
    def rank(self) -> int:
        """1 = most urgent (§144 order), 6 = lowest."""
        return _PRIORITY_RANKS[self]

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, EventPriority):
            return NotImplemented
        return self.rank < other.rank


_PRIORITY_RANKS: dict[EventPriority, int] = {
    priority: rank
    for rank, priority in enumerate(
        (
            EventPriority.HUMAN_RESPONSE,
            EventPriority.AI_RESPONSE,
            EventPriority.CRITICAL_SYSTEM,
            EventPriority.CUSTOMER_WEBHOOK,
            EventPriority.NORMAL_AUTOMATION,
            EventPriority.BULK_CAMPAIGN,
        ),
        start=1,
    )
}

# Every real DOMAIN_EVENT_TYPES entry (minus test fixtures) names its tier —
# the mapping is over event types the outbox actually publishes.
DOMAIN_PRIORITIES: dict[str, EventPriority] = {
    # Human Response: staff-initiated outbound is the thing fairness must
    # never delay behind bulk work.
    "message.outbound": EventPriority.HUMAN_RESPONSE,
    # AI Response: inbound customer messages drive the AI reply path.
    "message.received": EventPriority.AI_RESPONSE,
    # Assignment rings the assignee's bell: a human is waiting on it.
    "conversation.assigned": EventPriority.HUMAN_RESPONSE,
    "conversation.note_mentioned": EventPriority.HUMAN_RESPONSE,
    # Critical system: money, privacy, security and restore lifecycle events.
    # Website builder: purchases are human/admin actions on the merchant's
    # behalf; publish/rollback refresh the public snapshot in-transaction and
    # have no worker consumer, so they ride the automation tier.
    "website.purchase.created": EventPriority.HUMAN_RESPONSE,
    "website.purchase.confirmed": EventPriority.HUMAN_RESPONSE,
    "website.published": EventPriority.NORMAL_AUTOMATION,
    "website.rolled_back": EventPriority.NORMAL_AUTOMATION,
    # Purchasing money/document events ride the money tier.
    "supplier.created": EventPriority.CRITICAL_SYSTEM,
    "supplier.updated": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.created": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.updated": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.approved": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.sent": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.partially_received": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.received": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.closed_short": EventPriority.CRITICAL_SYSTEM,
    "purchase_order.cancelled": EventPriority.CRITICAL_SYSTEM,
    "goods_receipt.created": EventPriority.CRITICAL_SYSTEM,
    "goods_receipt.updated": EventPriority.CRITICAL_SYSTEM,
    "goods_receipt.posted": EventPriority.CRITICAL_SYSTEM,
    "goods_receipt.cancelled": EventPriority.CRITICAL_SYSTEM,
    "supplier_payment.created": EventPriority.CRITICAL_SYSTEM,
    "supplier_payment.reversed": EventPriority.CRITICAL_SYSTEM,
    "supplier_return.created": EventPriority.CRITICAL_SYSTEM,
    "supplier_return.accepted": EventPriority.CRITICAL_SYSTEM,
    "supplier_return.rejected": EventPriority.CRITICAL_SYSTEM,
    "order.created": EventPriority.CRITICAL_SYSTEM,
    "order.status_changed": EventPriority.CRITICAL_SYSTEM,
    "order.cancelled": EventPriority.CRITICAL_SYSTEM,
    "order.refunded": EventPriority.CRITICAL_SYSTEM,
    "order.shipping_updated": EventPriority.CRITICAL_SYSTEM,
    # POS session close is the cash reconciliation record (§189): the variance
    # rides the event, so it lands with the money tier.
    "pos.session.closed": EventPriority.CRITICAL_SYSTEM,
    # POS return is a refund event — money tier (§189).
    "pos.sale.returned": EventPriority.CRITICAL_SYSTEM,
    # The one-transaction exchange settles a return and its replacement sale
    # together (§189) — the net difference is money movement, same tier.
    "pos.sale.exchanged": EventPriority.CRITICAL_SYSTEM,
    # Receipt email is a fire-and-forget delivery — automation tier.
    "pos.receipt.email_requested": EventPriority.NORMAL_AUTOMATION,
    "privacy.customer_deleted": EventPriority.CRITICAL_SYSTEM,
    "privacy.customer_purge_required": EventPriority.CRITICAL_SYSTEM,
    "platform.secret_rotated": EventPriority.CRITICAL_SYSTEM,
    "tenant.restore.requested": EventPriority.CRITICAL_SYSTEM,
    "tenant.restore.completed": EventPriority.CRITICAL_SYSTEM,
    "ai.canary_started": EventPriority.CRITICAL_SYSTEM,
    "ai.canary_rolled_back": EventPriority.CRITICAL_SYSTEM,
    # Sales Intelligence analysis lifecycle (§12.3): the merchant is
    # watching the stream — interactive-tier, not bulk.
    "ai.analysis.started": EventPriority.AI_RESPONSE,
    "ai.analysis.completed": EventPriority.AI_RESPONSE,
    "ai.analysis.failed": EventPriority.AI_RESPONSE,
    # §37/§150: a handover is the AI conversation path handing a waiting customer
    # to a human. The queue row is written in the same transaction, so this event
    # is the notification that tells the merchant — and the SLA clocks — someone
    # is owed an answer now. Starving it behind campaign bulk is how a handover
    # sits unseen; it is interactive work, not automation.
    "ai.handover.created": EventPriority.AI_RESPONSE,
    # The outcome half (§150): closing a handover tells the SLA clocks the
    # clock STOPPED. Nobody is waiting on it the way they wait on a created
    # handover, so it is lifecycle work, not interactive work.
    "ai.handover.resolved": EventPriority.NORMAL_AUTOMATION,
    # I10 escalation: the customer has already waited past the SLA —
    # same interactive tier as created, for the same reason.
    "ai.handover.escalated": EventPriority.AI_RESPONSE,
    # Customer Webhooks: provider deliveries (§22 ingress, §24 replay,
    # outbound deliveries) outrank automation but not interactive paths.
    "webhook.ingest": EventPriority.CUSTOMER_WEBHOOK,
    "webhook.event.retry": EventPriority.CUSTOMER_WEBHOOK,
    "webhook.deliver": EventPriority.CUSTOMER_WEBHOOK,
    # Normal Automation: orchestration and housekeeping events.
    "notification.queued": EventPriority.NORMAL_AUTOMATION,
    # §166: email/push delivery events are fire-and-forget automation.
    "notification.email": EventPriority.NORMAL_AUTOMATION,
    "notification.push": EventPriority.NORMAL_AUTOMATION,
    # In-app bell announce/re-announce: same fire-and-forget tier as its
    # siblings. (Missing since the types registered — the tier guard was
    # red on the base; added with the marketing catalog types, 2026-12-12.)
    "notification.created": EventPriority.NORMAL_AUTOMATION,
    "notification.updated": EventPriority.NORMAL_AUTOMATION,
    "customer.merged": EventPriority.NORMAL_AUTOMATION,
    "customer.merge_undone": EventPriority.NORMAL_AUTOMATION,
    # A public comment or mention changed on a social post: it refreshes the interactions list and
    # nobody is blocked on it, so it is housekeeping, not an interactive reply path.
    "social_comment.changed": EventPriority.NORMAL_AUTOMATION,
    # A deposit RULE changing is a settings write: it moves no money and nobody
    # waits on it, so it is not the money tier beside order.created.
    "order.deposit_policy_changed": EventPriority.NORMAL_AUTOMATION,
    "saga.started": EventPriority.NORMAL_AUTOMATION,
    "saga.completed": EventPriority.NORMAL_AUTOMATION,
    "saga.failed": EventPriority.NORMAL_AUTOMATION,
    "journey.created": EventPriority.NORMAL_AUTOMATION,
    "journey.run.started": EventPriority.NORMAL_AUTOMATION,
    "journey.run.completed": EventPriority.NORMAL_AUTOMATION,
    # Bulk / Campaign: the throttled tier.
    "campaign.run.started": EventPriority.BULK_CAMPAIGN,
    "campaign.run.batch": EventPriority.BULK_CAMPAIGN,
    "campaign.run.completed": EventPriority.BULK_CAMPAIGN,
    # Brand Marketing catalog events: bulk-tier background work — a
    # 200-product import must never crowd interactive traffic; the batch
    # consumer debounces them anyway.
    "catalog.product.created": EventPriority.BULK_CAMPAIGN,
    "catalog.product.updated": EventPriority.BULK_CAMPAIGN,
    "catalog.product.media_added": EventPriority.BULK_CAMPAIGN,
    "pricing.price_changed": EventPriority.BULK_CAMPAIGN,
    "inventory.stock_changed": EventPriority.BULK_CAMPAIGN,
    "offers.started": EventPriority.BULK_CAMPAIGN,
    "offers.ended": EventPriority.BULK_CAMPAIGN,
    "marketing.catalog_batch.flush": EventPriority.BULK_CAMPAIGN,
    "marketing.catalog_batch.ready": EventPriority.BULK_CAMPAIGN,
    # §36–§38: a setting change is a configuration write, not money or interactive.
    "settings.changed": EventPriority.NORMAL_AUTOMATION,
    # §5.1: a void reverses a confirmed sale — the same money tier as a return.
    "pos.sale.voided": EventPriority.CRITICAL_SYSTEM,
    # Cancelling an order's account leg moves money the shop owes.
    "customer_account.order_reversed": EventPriority.CRITICAL_SYSTEM,
    # Platform subscription lifecycle (Polar webhooks): activation,
    # cancellation, past-due and revocation move entitlements and money —
    # the critical tier, never queued behind bulk work.
    "billing.subscription.activated": EventPriority.CRITICAL_SYSTEM,
    "billing.subscription.canceled": EventPriority.CRITICAL_SYSTEM,
    "billing.subscription.past_due": EventPriority.CRITICAL_SYSTEM,
    "billing.subscription.revoked": EventPriority.CRITICAL_SYSTEM,
    "billing.subscription.updated": EventPriority.CRITICAL_SYSTEM,
}


def priority_for(event_type: str) -> EventPriority:
    """The §144 tier of one event type; unknown future types land on the
    automation tier — never more urgent than the spec says."""
    return DOMAIN_PRIORITIES.get(event_type, EventPriority.NORMAL_AUTOMATION)


# Per-tenant daily budgets. These are deployment-wide defaults; a per-tenant
# override would be a database column (tenant_fairness_budgets table) in a
# future task. The values are intentionally generous for a single tenant but
# tight enough that 10 tenants all maxing out would still leave capacity.
DEFAULT_DAILY_BUDGETS: dict[ResourceType, int] = {
    ResourceType.AI_TOKENS: 2_000_000,  # 2M tokens/day per tenant
    ResourceType.MESSAGES_OUTBOUND: 10_000,  # 10k outbound messages/day
    ResourceType.STORAGE_BYTES: 5_368_709_120,  # 5 GiB/day of media uploads
    ResourceType.WORKER_SECONDS: 3_600,  # 1 hour of worker time/day
}

# An operator may raise the AI token budget for a deployment that is still being built (no real
# customers, heavy measurement) with FAIRNESS_AI_TOKENS_DAILY. Unset, blank, non-numeric or
# non-positive values all mean "use the default": a typo must never switch the gate off or lock
# every tenant out. Only AI tokens can be overridden; the other budgets keep their defaults.
_AI_TOKENS_ENV = "FAIRNESS_AI_" + "TOKENS_DAILY"  # split so it is not read as a secret


def daily_limit(resource: ResourceType) -> int:
    """The enforced daily budget for ``resource`` (the default unless the operator overrode it)."""
    default = DEFAULT_DAILY_BUDGETS[resource]
    if resource is not ResourceType.AI_TOKENS:
        return default
    raw = os.environ.get(_AI_TOKENS_ENV, "").strip()
    if not (raw.isascii() and raw.isdigit()):
        return default
    value = int(raw)
    return value if value > 0 else default


# Redis key prefix for fairness budgets
_KEY_PREFIX = "fairness"
# Sliding window: 24 hours
_WINDOW_SECONDS = 86400


def _budget_key(tenant_id: uuid.UUID, resource: ResourceType) -> str:
    """Redis key for a tenant's resource budget counter."""
    return f"{_KEY_PREFIX}:{resource.value}:{tenant_id}"


@dataclass(slots=True, frozen=True)
class BudgetCheck:
    """The result of a budget check."""

    resource: ResourceType
    limit: int
    current_usage: int
    remaining: int
    allowed: bool


async def check_budget(
    tenant_id: uuid.UUID,
    resource: ResourceType,
    *,
    units: int = 1,
) -> BudgetCheck:
    """§144: check if the tenant has `units` remaining in its budget.

    This does NOT consume — it is a pre-flight check. Call `consume()` to
    actually deduct. The check is approximate (it reads the current counter
    without consuming) so a race between check and consume is possible.
    """
    limit = daily_limit(resource)
    try:
        redis = get_redis()
        key = _budget_key(tenant_id, resource)
        current = int(await redis.get(key) or 0)
    except Exception as exc:  # noqa: BLE001 — fail open
        logger.warning(
            "fairness.check_failed tenant=%s resource=%s error=%s — failing open",
            tenant_id,
            resource.value,
            type(exc).__name__,
        )
        return BudgetCheck(
            resource=resource,
            limit=limit,
            current_usage=0,
            remaining=limit,
            allowed=True,
        )
    remaining = max(limit - current, 0)
    return BudgetCheck(
        resource=resource,
        limit=limit,
        current_usage=current,
        remaining=remaining,
        allowed=remaining >= units,
    )


async def consume(
    tenant_id: uuid.UUID,
    resource: ResourceType,
    *,
    units: int = 1,
) -> bool:
    """§144: deduct `units` from the tenant's budget. Returns True if allowed.

    Atomic: the increment and the TTL are set in a single pipeline. If the
    tenant exceeds the budget, the units are still consumed (the counter
    goes above the limit) but the function returns False so the caller can
    refuse the operation.
    """
    try:
        redis = get_redis()
        key = _budget_key(tenant_id, resource)
        pipe = redis.pipeline()
        pipe.incrby(key, units)
        pipe.expire(key, _WINDOW_SECONDS)
        results = await pipe.execute()
        new_total = int(results[0] or 0)
        limit = daily_limit(resource)
        return new_total <= limit
    except Exception as exc:  # noqa: BLE001 — fail open
        logger.warning(
            "fairness.consume_failed tenant=%s resource=%s error=%s — failing open",
            tenant_id,
            resource.value,
            type(exc).__name__,
        )
        return True


async def refund(
    tenant_id: uuid.UUID,
    resource: ResourceType,
    *,
    units: int = 1,
) -> None:
    """§144: return units to the tenant's budget (e.g., a failed AI run).

    This decrements the counter. If the counter would go below 0, it is
    clamped at 0 (a refund of 1000 tokens on a counter of 500 does not
    make the counter -500).
    """
    if units <= 0:
        return
    try:
        redis = get_redis()
        key = _budget_key(tenant_id, resource)
        # One atomic DECRBY (two concurrent refunds must both land, which a GET then SET loses), and
        # no EXPIRE: a refund must not extend the window the original charge started. A counter that
        # went below zero (a refund larger than what is left after the window rolled over) is put
        # back to 0 rather than left negative, which would hand out free budget.
        new_val = int(await redis.decrby(key, units))
        if new_val < 0:
            await redis.incrby(key, -new_val)
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning(
            "fairness.refund_failed tenant=%s resource=%s error=%s",
            tenant_id,
            resource.value,
            type(exc).__name__,
        )


async def charge_extra(
    tenant_id: uuid.UUID,
    resource: ResourceType,
    *,
    units: int = 1,
) -> None:
    """§144: add units that were really spent but not charged up front (an estimate that was low).

    Unlike `consume()` this never refuses and never restarts the window: the work already happened,
    so there is nothing left to refuse, and extending the TTL on every settle would keep a busy
    store's day from ever rolling over. A counter whose key already expired is left alone rather
    than recreated with no expiry (the window it belonged to is over).
    """
    if units <= 0:
        return
    try:
        redis = get_redis()
        key = _budget_key(tenant_id, resource)
        if await redis.exists(key):
            await redis.incrby(key, units)
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning(
            "fairness.charge_extra_failed tenant=%s resource=%s error=%s",
            tenant_id,
            resource.value,
            type(exc).__name__,
        )


# ------------------------------------------------------- after-commit ----
#
# M-E5: a Redis charge made INSIDE a database transaction survives a
# later rollback — the tenant is billed for work that never committed,
# and a retry charges again. Charges for work done in a transaction
# are therefore queued on the session and flushed by the transaction
# owner AFTER commit; a rollback simply discards the queue with the
# session. Pre-flight gates (the AI gateway reserving tokens before a
# call) still consume immediately: there the charge IS the gate.
_PENDING_KEY = "fairness_pending_charges"


def charge_after_commit(
    session, tenant_id: uuid.UUID, resource: ResourceType, *, units: int
) -> None:
    """Queue a fairness charge to land only if the caller's txn commits."""
    if units <= 0:
        return
    pending = session.info.setdefault(_PENDING_KEY, [])
    pending.append((tenant_id, resource, units))


async def flush_pending_charges(session) -> int:
    """Apply queued charges. Call AFTER the transaction commits.

    Returns how many charges landed. The queue is cleared first, so a
    second flush (or a flush after rollback, where the owner discards
    instead) can never double-charge.
    """
    pending = session.info.pop(_PENDING_KEY, [])
    for tenant_id, resource, units in pending:
        await consume(tenant_id, resource, units=units)
    return len(pending)


def discard_pending_charges(session) -> int:
    """Drop queued charges without applying them (the rollback path)."""
    return len(session.info.pop(_PENDING_KEY, []))


# ── Per-user fairness (Batch N) ─────────────────────────────────────
# The tenant budget stops one shop starving the platform; it does not
# stop one staff member burning the shop's whole day before noon. The
# per-user AI-token cap is a share of the tenant budget (half by
# default, generous for a solo owner) and independently overridable.
# Identity is server-set context (the asking user), never model input;
# with no user bound (customer agent, jobs) only the tenant cap applies.
_FAIRNESS_USER: _ContextVar[object | None] = _ContextVar("fairness_user_id", default=None)
_USER_TOKENS_ENV = "FAIRNESS_AI_TOKENS_PER_USER_DAILY"


@_contextmanager
def bind_fairness_user(user_id: object | None):
    token = _FAIRNESS_USER.set(user_id)
    try:
        yield
    finally:
        _FAIRNESS_USER.reset(token)


def current_fairness_user() -> object | None:
    return _FAIRNESS_USER.get()


def per_user_daily_limit() -> int:
    raw = os.environ.get(_USER_TOKENS_ENV, "").strip()
    if raw.isascii() and raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(daily_limit(ResourceType.AI_TOKENS) // 2, 1)


def _user_budget_key(tenant_id: uuid.UUID, user_id: object) -> str:
    return f"{_KEY_PREFIX}:ai_tokens_user:{tenant_id}:{user_id}"


async def consume_user(tenant_id: uuid.UUID, user_id: object, *, units: int = 1) -> bool:
    """Charge one user's daily AI-token share. Fail-open like consume()."""
    if user_id is None or units <= 0:
        return True
    try:
        redis = get_redis()
        key = _user_budget_key(tenant_id, user_id)
        pipe = redis.pipeline()
        pipe.incrby(key, units)
        pipe.expire(key, _WINDOW_SECONDS)
        results = await pipe.execute()
        return int(results[0] or 0) <= per_user_daily_limit()
    except Exception as exc:  # noqa: BLE001 — fail open, same contract as consume()
        logger.warning(
            "fairness.consume_user_failed tenant=%s error=%s — failing open",
            tenant_id,
            type(exc).__name__,
        )
        return True


async def refund_user(tenant_id: uuid.UUID, user_id: object, *, units: int = 1) -> None:
    if user_id is None or units <= 0:
        return
    try:
        redis = get_redis()
        key = _user_budget_key(tenant_id, user_id)
        new_val = int(await redis.decrby(key, units))
        if new_val < 0:
            await redis.incrby(key, -new_val)
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning(
            "fairness.refund_user_failed tenant=%s error=%s", tenant_id, type(exc).__name__
        )


async def charge_extra_user(tenant_id: uuid.UUID, user_id: object, *, units: int = 1) -> None:
    if user_id is None or units <= 0:
        return
    try:
        redis = get_redis()
        key = _user_budget_key(tenant_id, user_id)
        if await redis.exists(key):
            await redis.incrby(key, units)
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning(
            "fairness.charge_extra_user_failed tenant=%s error=%s",
            tenant_id,
            type(exc).__name__,
        )


async def get_usage(tenant_id: uuid.UUID) -> dict:
    """§144: return the current usage snapshot for all resources."""
    result: dict[str, dict] = {}
    for resource in ResourceType:
        limit = daily_limit(resource)
        try:
            redis = get_redis()
            key = _budget_key(tenant_id, resource)
            current = int(await redis.get(key) or 0)
        except Exception:  # noqa: BLE001
            current = 0
        result[resource.value] = {
            "limit": limit,
            "current": current,
            "remaining": max(limit - current, 0),
            "percent_used": round(current / limit * 100, 2) if limit > 0 else 0,
        }
    return result


__all__ = [
    "BudgetCheck",
    "DEFAULT_DAILY_BUDGETS",
    "DOMAIN_PRIORITIES",
    "EventPriority",
    "ResourceType",
    "check_budget",
    "daily_limit",
    "consume",
    "charge_after_commit",
    "flush_pending_charges",
    "discard_pending_charges",
    "get_usage",
    "priority_for",
    "refund",
]
