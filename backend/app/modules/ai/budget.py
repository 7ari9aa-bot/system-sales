"""AI budget management — monthly spending caps, reservations, and alerts.

Implements the financial guardrails for AI usage (§42):
- Hard monthly budget cap per tenant and per agent
- Pre-flight budget reservation with bounded advisory lock
- Daily cost cap enforcement (defaults to monthly_cap / 30)
- Spend alerts when approaching thresholds (50%, 80%, 90%, 100%)
- Exact decimal cost estimation for input/output tokens
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AIKillSwitchError as _CoreAIKillSwitchError
from app.core.errors import RateLimitExceededError
from app.modules.ai.models import AIBudgetReservation, AIUsage, BudgetPolicy

logger = logging.getLogger(__name__)

# Monthly AI spend cap per tenant (USD, estimated) — the fallback when a tenant
# has no BudgetPolicy row. Read from settings so a deployment can raise or lower
# it without a code change; the default keeps the previous behaviour exactly.
MONTHLY_BUDGET_CAP = 50.0

# §42: the thresholds an operator must hear about BEFORE the cap bites.
# `BudgetPolicy.warning_threshold` existed on the model and was never read, so
# no alert was raised at any percentage — a tenant could hit the hard cap with
# no warning at all.
BUDGET_ALERT_THRESHOLDS: tuple[int, ...] = (50, 80, 90, 100)

# Flat per-token fallback, used when a model has no pricing entry anywhere
# (see _MODEL_PRICING_PER_MILLION / AI_MODEL_PRICING_JSON / a tenant
# model_configs row's config.pricing). Both DIRECTIONS are priced: charging
# only output under-counts real spend, because the prompt (history +
# knowledge + tools) is usually the larger half of the tokens on a
# conversational turn. The flat rate alone was the whole ledger before:
# a cheap model was over-counted several-fold and a strong model
# under-counted by an order of magnitude, so the §42 cap was not measuring
# money. It stays as the UNKNOWN-model rate, deliberately not cheap.
_COST_PER_INPUT_TOKEN = Decimal("0.0000005")  # $0.50 / 1M tokens
_COST_PER_OUTPUT_TOKEN = Decimal("0.000002")  # $2.00 / 1M tokens

# Known list prices, USD per million tokens (input, output). Only prices
# verified in this repo are pinned here (marketing model registry,
# checked 2026-12-16); anything else is the operator's to declare via
# AI_MODEL_PRICING_JSON or a model_configs pricing block — never invented.
# Keys match as substrings so vendor prefixes and dated snapshots price too.
_MODEL_PRICING_PER_MILLION: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-6-luna": (Decimal("0.10"), Decimal("0.50")),
    "qwen3.8-flash": (Decimal("0.15"), Decimal("0.47")),
}

# Models already warned about pricing at the flat fallback (once per
# process: the point is a visible gap, not a log flood per call).
_UNPRICED_MODELS_WARNED: set[str] = set()

# Parsed AI_MODEL_PRICING_JSON, keyed by the raw setting so a changed
# value (tests, restart with new env) re-parses instead of serving stale.
_PRICING_JSON_CACHE: dict[str, dict[str, tuple[Decimal, Decimal]]] = {}

# Token floor charged per image in the vision paths (embed_vision/rerank_vision).
# The providers bill per image with an opaque internal count; the budget cap
# only needs a positive, roughly-honest estimate to bite.
_IMAGE_TOKEN_FLOOR = 258

# How long a reservation is held before a sweep may reclaim it. A run that
# crashes between reserve and settle must not hold budget forever.
RESERVATION_TTL_MINUTES = 30

# The per-tenant reservation lock is taken as a TRY-lock with a bounded wait —
# the same contract as the conversation lease. The lock is transaction-scoped,
# so it lives until the CALLER's transaction ends — i.e. across the provider
# HTTP call. A blocking pg_advisory_xact_lock here would hang a second worker
# for as long as the first run's LLM call takes (unbounded, no lock_timeout);
# the bounded expiry converts that hang into a retryable 429 and the event
# goes back to the queue instead of stalling the worker pool.
BUDGET_LOCK_WAIT_SECONDS = 5.0
_BUDGET_LOCK_POLL_SECONDS = 0.05

_CENT = Decimal("0.00000001")


def _tenant_budget_lock_id(tenant_id: UUID) -> int:
    """Deterministic 63-bit advisory-lock key for a tenant's budget."""
    return int.from_bytes(tenant_id.bytes[:8], byteorder="big", signed=False) & 0x7FFFFFFFFFFFFFFF


def _parse_pricing_entry(entry: object) -> tuple[Decimal, Decimal] | None:
    """One pricing entry -> (input, output) USD per million tokens, or None.

    Accepts {"input": x, "output": y} and the model_configs spelling
    {"input_per_million": x, "output_per_million": y}. A half-declared or
    negative price is not a price: return None so the caller falls back
    instead of booking a guessed direction as free.
    """
    if not isinstance(entry, dict):
        return None
    raw_in = entry.get("input", entry.get("input_per_million"))
    raw_out = entry.get("output", entry.get("output_per_million"))
    if raw_in is None or raw_out is None:
        return None
    try:
        rate_in, rate_out = Decimal(str(raw_in)), Decimal(str(raw_out))
    except ArithmeticError:
        return None
    if rate_in < 0 or rate_out < 0:
        return None
    return rate_in, rate_out


def _operator_pricing() -> dict[str, tuple[Decimal, Decimal]]:
    """AI_MODEL_PRICING_JSON parsed; a malformed table prices nothing.

    Loud, not fatal: a typo in an operator pricing table must not take
    every AI surface down, but it must not silently price at the flat
    rate either — the warning names the setting to fix.
    """
    raw = (getattr(get_settings(), "ai_model_pricing_json", "") or "").strip()
    if not raw:
        return {}
    cached = _PRICING_JSON_CACHE.get(raw)
    if cached is not None:
        return cached
    import json

    parsed: dict[str, tuple[Decimal, Decimal]] = {}
    try:
        table = json.loads(raw)
    except ValueError:
        table = None
    if isinstance(table, dict):
        for model, entry in table.items():
            rate = _parse_pricing_entry(entry)
            if rate is not None:
                parsed[str(model).lower()] = rate
    if not parsed:
        logger.warning(
            "ai.model_pricing_json_unusable: AI_MODEL_PRICING_JSON did not "
            "parse to any {model: {input, output}} entry; flat fallback applies"
        )
    _PRICING_JSON_CACHE.clear()
    _PRICING_JSON_CACHE[raw] = parsed
    return parsed


def model_pricing(
    model: str | None, *, pricing: object | None = None
) -> tuple[Decimal, Decimal] | None:
    """(input, output) USD per million tokens for a model, or None if unpriced.

    Resolution: an explicit per-call ``pricing`` block (a tenant
    model_configs row's config.pricing) wins, then the operator table
    (AI_MODEL_PRICING_JSON), then the pinned known prices. Table keys
    match exactly first, then as substrings (vendor prefix / snapshot).
    """
    explicit = _parse_pricing_entry(pricing)
    if explicit is not None:
        return explicit
    name = (model or "").strip().lower()
    if not name:
        return None
    for table in (_operator_pricing(), _MODEL_PRICING_PER_MILLION):
        if name in table:
            return table[name]
        for key, rate in table.items():
            if key in name:
                return rate
    return None


def estimate_cost(
    tokens_in: int,
    tokens_out: int,
    *,
    model: str | None = None,
    pricing: object | None = None,
) -> Decimal:
    """Cost of a call, in Decimal, priced for the model that actually ran.

    Returns Decimal rather than float on purpose: the column is Numeric(18,8)
    and float arithmetic would reintroduce exactly the rounding the column was
    widened to avoid (a float cost of 0.001 was being stored as 0.00, so the
    monthly total was always zero and the hard cap was unenforceable).

    ``model``/``pricing`` select the per-model rate (see model_pricing);
    an unpriced model books at the flat fallback and is warned about once
    per process, so a missing price is a visible operator gap rather than
    a silently wrong ledger.
    """
    rate = model_pricing(model, pricing=pricing)
    if rate is None:
        if model and model not in _UNPRICED_MODELS_WARNED:
            _UNPRICED_MODELS_WARNED.add(model)
            logger.warning(
                "ai.model_unpriced model=%s: booking at the flat fallback "
                "rate; declare AI_MODEL_PRICING_JSON or model_configs "
                "config.pricing for an honest ledger",
                model,
            )
        per_in, per_out = _COST_PER_INPUT_TOKEN, _COST_PER_OUTPUT_TOKEN
    else:
        per_in = rate[0] / Decimal(1_000_000)
        per_out = rate[1] / Decimal(1_000_000)
    total = (
        Decimal(max(int(tokens_in or 0), 0)) * per_in
        + Decimal(max(int(tokens_out or 0), 0)) * per_out
    )
    return total.quantize(_CENT)


async def _month_spend(
    session: AsyncSession, tenant_id: UUID, *, agent_id: UUID | None = None
) -> Decimal:
    """Sum of ai_usage cost for the current calendar month, for this tenant.

    With ``agent_id`` the sum is THAT agent's spend only — the measurement
    scope of an agent-specific cap (see ``_resolve_cap``'s third element)."""
    month_start = datetime.now(UTC).date().replace(day=1)
    conditions = [
        AIUsage.tenant_id == tenant_id,
        AIUsage.period_date >= month_start,
    ]
    if agent_id is not None:
        conditions.append(AIUsage.agent_id == agent_id)
    total = (
        await session.execute(select(func.coalesce(func.sum(AIUsage.cost), 0)).where(*conditions))
    ).scalar_one()
    total = Decimal(total or 0)
    if agent_id is None:
        total += await _marketing_spend(session, tenant_id, since=month_start)
    return total


async def _marketing_spend(session: AsyncSession, tenant_id: UUID, *, since) -> Decimal:
    """Marketing brain/critic/media cost counts against the AI budget.

    Those calls settle into ``marketing_cost_events`` (their own ledger,
    NULL = unpriced), never into ``ai_usage`` — so the tenant cap used
    to be blind to every marketing model call and a shop could blow
    past its AI budget through the marketing door alone. Tenant scope
    only: marketing spend belongs to no single agent. Read by SQL so
    ai does not import marketing (module-boundary ratchet)."""
    total = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM marketing_cost_events "
                "WHERE tenant_id = :tenant_id AND created_at >= :since"
            ),
            {"tenant_id": str(tenant_id), "since": since},
        )
    ).scalar_one()
    return Decimal(total or 0)


async def _day_spend(
    session: AsyncSession, tenant_id: UUID, *, agent_id: UUID | None = None
) -> Decimal:
    """§42: sum of ai_usage cost for today (UTC), for this tenant."""
    today = datetime.now(UTC).date()
    conditions = [
        AIUsage.tenant_id == tenant_id,
        AIUsage.period_date == today,
    ]
    if agent_id is not None:
        conditions.append(AIUsage.agent_id == agent_id)
    total = (
        await session.execute(select(func.coalesce(func.sum(AIUsage.cost), 0)).where(*conditions))
    ).scalar_one()
    total = Decimal(total or 0)
    if agent_id is None:
        day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        total += await _marketing_spend(session, tenant_id, since=day_start)
    return total


def _daily_cap(monthly_cap: Decimal) -> Decimal:
    """§42: the daily cost cap — defaults to monthly_cap / 30."""
    if monthly_cap <= 0:
        return Decimal(0)
    return (monthly_cap / Decimal(30)).quantize(Decimal("0.01"))


async def _reserved_spend(
    session: AsyncSession, tenant_id: UUID, *, agent_id: UUID | None = None
) -> Decimal:
    """Budget already committed to in-flight runs (not yet settled).

    Only reservations created inside the CURRENT window count: the spend side
    is bounded to the calendar month, so a reservation taken in the last
    minutes of the previous month — still inside its TTL — must not charge
    the fresh month's budget a second time (over-counting is fail-safe, but
    it is still a wrong bill for a window the spend already left behind).
    """
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    conditions = [
        AIBudgetReservation.tenant_id == tenant_id,
        AIBudgetReservation.status == "active",
        AIBudgetReservation.expires_at > datetime.now(UTC),
        AIBudgetReservation.created_at >= month_start,
    ]
    if agent_id is not None:
        conditions.append(AIBudgetReservation.agent_id == agent_id)
    total = (
        await session.execute(
            select(func.coalesce(func.sum(AIBudgetReservation.amount), 0)).where(*conditions)
        )
    ).scalar_one()
    return Decimal(total or 0)


async def expire_stale_reservations(
    session: AsyncSession, tenant_id: UUID, *, now: datetime | None = None
) -> int:
    """Release reservations held by runs that never settled (crash/restart)."""
    from sqlalchemy import update

    result = await session.execute(
        update(AIBudgetReservation)
        .where(
            AIBudgetReservation.tenant_id == tenant_id,
            AIBudgetReservation.status == "active",
            AIBudgetReservation.expires_at <= (now or datetime.now(UTC)),
        )
        .values(status="expired")
    )
    return result.rowcount or 0


async def settle_reservation(
    session: AsyncSession,
    reservation_id: UUID | None,
    *,
    now: datetime | None = None,
) -> None:
    """Mark a reservation settled once its run has finished (success or not)."""
    if reservation_id is None:
        return
    from sqlalchemy import update

    await session.execute(
        update(AIBudgetReservation)
        .where(
            AIBudgetReservation.id == reservation_id,
            AIBudgetReservation.status == "active",
        )
        .values(status="settled", settled_at=now or datetime.now(UTC))
    )


def _default_cap() -> Decimal:
    """The deployment's default monthly cap when a tenant has no policy row.

    Read from settings so the ceiling can be changed without a deploy; the
    setting's default preserves the previous constant exactly.
    """
    configured = getattr(get_settings(), "ai_monthly_budget_cap_default", MONTHLY_BUDGET_CAP)
    try:
        return Decimal(str(configured))
    except (ArithmeticError, ValueError):
        return Decimal(str(MONTHLY_BUDGET_CAP))


def _resolve_caps(
    policies: list, agent_id: UUID | None
) -> list[tuple[Decimal, str, UUID | None, object | None]]:
    """Every cap that governs this spend: tenant AND agent, never either/or.

    Returns ``(cap, on_exceed, scope_agent_id, policy)`` per scope — the
    tenant scope first (its policy, or the deployment default when the
    tenant has none: "no policy" must never mean "no limit"), then the
    agent's own policy when one exists for THIS agent. An agent cap used to
    REPLACE the tenant cap, so a generous per-agent ceiling silently lifted
    the tenant's — the two are independent ceilings and both bite, each
    judged against its own scope's spend.
    """
    tenant_policy = next((p for p in policies if p.agent_id is None), None)
    caps: list[tuple[Decimal, str, UUID | None, object | None]] = [
        (
            Decimal(tenant_policy.hard_cap) if tenant_policy is not None else _default_cap(),
            tenant_policy.on_exceed if tenant_policy is not None else "block",
            None,
            tenant_policy,
        )
    ]
    if agent_id is not None:
        agent_policy = next((p for p in policies if p.agent_id == agent_id), None)
        if agent_policy is not None:
            caps.append(
                (Decimal(agent_policy.hard_cap), agent_policy.on_exceed, agent_id, agent_policy)
            )
    return caps


def _resolve_cap(policies: list, agent_id: UUID | None) -> tuple[Decimal, str, bool]:
    """The most specific single cap — kept for the gateway re-export/tests.

    Enforcement itself goes through :func:`_resolve_caps`, which checks the
    tenant and agent ceilings together; this answers only "which cap is
    this agent's own" for callers that report one figure.
    """
    cap, on_exceed, scope_agent_id, _policy = _resolve_caps(policies, agent_id)[-1]
    return cap, on_exceed, scope_agent_id is not None


def _notification_service():
    """The notifications service, imported at call scope.

    Module-scope `.service` imports are a ratcheted surface
    (test_module_scope_service_imports_do_not_grow) — the alert helpers share
    ONE call-scoped import instead of each carrying its own.
    """
    from app.modules.notifications.service import NotificationService

    return NotificationService


async def _raise_budget_alerts(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    cap: Decimal,
    committed: Decimal,
    agent_id: UUID | None = None,
) -> None:
    """Notify the tenant's owners when spend crosses a §42 threshold.

    ``agent_id`` is the CAP'S SCOPE — None for the tenant-wide cap, the agent's
    id for an agent-scoped one — and it is part of the dedup key. Two different
    caps can cross the same threshold in one period; a scope-less key let
    whichever crossed first swallow the other's alert for the whole period,
    worst case the tenant cap's alert (the one the owners must hear).
    """
    if cap <= 0:
        return
    ratio = (committed / cap) * Decimal(100)
    crossed = [threshold for threshold in BUDGET_ALERT_THRESHOLDS if ratio >= threshold]
    if not crossed:
        return
    threshold = max(crossed)

    NotificationService = _notification_service()
    owner_ids = await _alert_audience_ids(session, tenant_id)
    if not owner_ids:
        return

    period_key = datetime.now(UTC).strftime("%Y-%m")
    # The key carries the cap's scope so a tenant alert and an agent alert can
    # never dedup each other away (same pattern as the soft-cap key below),
    # AND the cap value: raising the cap mid-month is a new ceiling, and
    # crossing the same threshold of the NEW cap must alert again — a
    # cap-less key swallowed it for the rest of the period (I12 dedup).
    scope = f"agent:{agent_id}" if agent_id is not None else "tenant"
    for owner_id in owner_ids:
        await NotificationService.create(
            session,
            tenant_id,
            owner_id,
            kind="ai_budget_threshold",
            title="AI budget threshold reached",
            title_ar="اقترب استهلاك الذكاء الاصطناعي من الحد الشهري",
            body=(f"AI spend has reached {ratio:.0f}% of the monthly cap ({committed} of {cap})."),
            body_ar=(
                f"وصل استهلاك الذكاء الاصطناعي إلى {ratio:.0f}% من الحد الشهري "
                f"({committed} من {cap}). راجع الاستهلاك قبل توقف المساعد."
            ),
            action_url="/settings/usage",
            # At 100% the assistant is about to stop answering customers:
            # that alert bypasses quiet-hours/digest holding. Below it,
            # the person's own channel rules govern (I12 routing).
            priority="critical" if threshold >= 100 else "information",
            payload={
                "threshold": threshold,
                "ratio": str(ratio.quantize(Decimal("0.01"))),
                "cap": str(cap),
                "committed": str(committed),
                "period": period_key,
                "scope": scope,
                "agent_id": str(agent_id) if agent_id is not None else None,
            },
            dedup_key=f"ai_budget:{tenant_id}:{period_key}:{threshold}:{scope}:{cap}",
        )


async def _raise_soft_cap_alert(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    soft_cap: Decimal,
    committed: Decimal,
) -> None:
    """The SOFT tier: a renewal-asking warning. Usage continues.

    Distinct kind and dedup key from the percent thresholds so a tenant with
    both configured hears both stories; dedup is per month, matching the cap
    window.
    """
    NotificationService = _notification_service()
    owner_ids = await _alert_audience_ids(session, tenant_id)
    if not owner_ids:
        return

    period_key = datetime.now(UTC).strftime("%Y-%m")
    for owner_id in owner_ids:
        await NotificationService.create(
            session,
            tenant_id,
            owner_id,
            kind="ai_budget_soft_cap",
            title="AI usage warning — renewal needed soon",
            title_ar="تحذير استهلاك الذكاء الاصطناعي — جدّد قريباً",
            body=(
                "AI usage has reached the warning limit "
                f"({committed} of {soft_cap}). Please renew or upgrade your "
                "subscription to keep the assistant running."
            ),
            body_ar=(
                "وصل استهلاك الذكاء الاصطناعي إلى حد التحذير "
                f"({committed} من {soft_cap}). جدّد اشتراكك أو رقِّه "
                "حتى يستمر المساعد في العمل."
            ),
            action_url="/settings/usage",
            payload={
                "soft_cap": str(soft_cap),
                "committed": str(committed),
                "period": period_key,
            },
            # Cap value in the key, same as the threshold alerts: a
            # changed soft cap is a new warning line.
            dedup_key=f"ai_budget_soft:{tenant_id}:{period_key}:{soft_cap}",
        )


async def _owner_ids(session: AsyncSession, tenant_id: UUID) -> list:
    """The tenant's owner-role user ids."""
    return (
        (
            await session.execute(
                text(
                    "SELECT tu.user_id FROM tenant_users tu "
                    "JOIN roles r ON r.id = tu.role_id "
                    "WHERE tu.tenant_id = :tenant_id AND r.code = 'owner'"
                ),
                {"tenant_id": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )


async def _alert_audience_ids(session: AsyncSession, tenant_id: UUID) -> list:
    """Who budget alerts route to (I12): owners PLUS billing:read
    holders. The usage surface itself is gated billing:read (owner +
    billing_manager); alerting owners only meant the person who can
    actually raise the cap might never hear it was hit. SQL, not an
    identity import — the same boundary shape as ``_owner_ids``."""
    return (
        (
            await session.execute(
                text(
                    "SELECT DISTINCT tu.user_id FROM tenant_users tu "
                    "JOIN roles r ON r.id = tu.role_id "
                    "LEFT JOIN role_permissions rp ON rp.role_id = tu.role_id "
                    "LEFT JOIN permissions p ON p.id = rp.permission_id "
                    "AND p.code = 'billing:read' "
                    "WHERE tu.tenant_id = :tenant_id "
                    "AND (r.code = 'owner' OR p.id IS NOT NULL)"
                ),
                {"tenant_id": str(tenant_id)},
            )
        )
        .scalars()
        .all()
    )


def _current_period() -> str:
    """The "YYYY-MM" budget window key shared by the stop and lift states."""
    return datetime.now(UTC).strftime("%Y-%m")


async def lift_hard_stop(session: AsyncSession, tenant_id: UUID) -> bool:
    """Clear the durable hard stop, honouring the lift for the rest of the period.

    Called automatically when a tenant is reactivated (the registered
    ``tenant_reactivated`` hook) and manually from the owner console. The
    ``hard_stop_lifted_period`` stamp is what keeps a mid-month renewal from
    flip-flopping stop/lift/stop: within the same period a lifted stop is not
    re-applied, and next month the cap governs again.
    """
    from sqlalchemy import update

    result = await session.execute(
        update(BudgetPolicy)
        .where(
            BudgetPolicy.tenant_id == tenant_id,
            BudgetPolicy.agent_id.is_(None),
            BudgetPolicy.hard_stopped_at.is_not(None),
        )
        .values(hard_stopped_at=None, hard_stop_lifted_period=_current_period())
    )
    await session.flush()
    return (result.rowcount or 0) > 0


class AIBudgetFallbackRequested(Exception):
    """§42: the cap is exhausted and the policy says DOWNGRADE, not die.

    Raised instead of RateLimitExceededError when BudgetPolicy.on_exceed ==
    "fallback". The runner catches it and retries the same step on the
    "fallback" alias; if the fallback alias is the one that just failed it
    hands the conversation to a human instead of looping.
    """

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


class AIBudgetExhaustedError(RateLimitExceededError):
    """§42: a spend ceiling was reached — monthly cap, daily cap or fairness."""

    code = "ai_budget_exhausted"
    retryable = False


class AIKillSwitchError(_CoreAIKillSwitchError, AIBudgetExhaustedError):
    """The v1 global kill switch (AI_KILL_SWITCH) is engaged.

    Subclasses the budget-exhausted error on purpose: every caller already
    has a graceful path for "AI cannot run right now" (customer turns hand
    over to a human, owner chat says so plainly, background callers drop
    the nicety) — an emergency stop must reuse those paths, not invent a
    new failure shape mid-incident. ``details.reason`` distinguishes it
    from a real cap in logs and API responses.
    """

    code = "ai_kill_switch_engaged"


def ai_kill_switch_engaged() -> bool:
    """Whether AI_KILL_SWITCH stops every live (v1) model call.

    Distinct from AI_V2_KILL_SWITCH, which only forces the off-by-default
    v2 flags off and never touched the live customer/owner agents — an
    operator flipping it during a live incident stopped nothing that was
    actually answering customers.
    """
    from app.core.ai_kill_switch import ai_kill_switch_engaged as _engaged

    return _engaged(get_settings())


def enforce_ai_kill_switch(surface: str) -> None:
    """Refuse a live model call while the kill switch is engaged.

    Called at the gateway entry points BEFORE budget reservation or any
    provider spend, so an engaged switch costs nothing and holds nothing.
    """
    if ai_kill_switch_engaged():
        logger.warning("ai.kill_switch engaged: %s refused", surface)
        raise AIKillSwitchError(
            "AI service is stopped by the operator kill switch",
            details={"reason": "kill_switch", "surface": surface},
        )


def _on_budget_exceeded(on_exceed: str, message: str, *, details: dict) -> None:
    """§42 mode dispatch when committed spend crosses the cap."""
    if on_exceed == "fallback":
        raise AIBudgetFallbackRequested(message, details=details)
    if on_exceed == "warn":
        logger.warning("ai.budget_exceeded_warn %s %s", message, details)
        return
    raise AIBudgetExhaustedError(message, details=details)


SHORT_TRANSACTION_FLAG = "ai_budget_short_transaction"


async def reserve_budget(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    agent_id: UUID | None = None,
    estimated_cost: Decimal | float = 0,
) -> UUID | None:
    """Spec §42 reserve half: take budget BEFORE the provider call.

    The advisory lock this takes is TRANSACTION scoped, so it lives until the
    caller's transaction ends, not until the reservation is written. For an HTTP
    turn that is the same thing. For a live voice call the turn's transaction
    stays open while the model streams, so a second turn of the same shop waits
    out BUDGET_LOCK_WAIT_SECONDS and then fails on a rate limit it did not earn.

    A caller that knows its transaction is long marks the session with
    ``SHORT_TRANSACTION_FLAG``: the reservation is then taken on its own session
    and committed at once, so the lock covers the read-modify-write it exists for
    and nothing else. Every other caller keeps the exact behaviour it had.
    """
    if _wants_short_transaction(session):
        return await _reserve_on_its_own_session(
            tenant_id, agent_id=agent_id, estimated_cost=estimated_cost
        )
    try:
        return await _reserve_in_session(
            session, tenant_id, agent_id=agent_id, estimated_cost=estimated_cost
        )
    except AIBudgetExhaustedError:
        # A spend ceiling was reached: that decision is final, not contention.
        # It subclasses RateLimitExceededError, so without this re-raise the
        # handler below would mistake it for a lock timeout and retry on a
        # fresh session that can never acquire the lock — the caller's own
        # transaction still holds it — turning a clear budget refusal into a
        # misleading 5s rate-limit timeout.
        raise
    except RateLimitExceededError:
        # The lock is still held after BUDGET_LOCK_WAIT_SECONDS. The holder can be the
        # caller's own transaction: a turn that reserved once before it knew it was long
        # (or any path that forgot the flag) keeps the transaction-scoped lock on its own
        # connection, so waiting on the same connection is waiting for itself, and the
        # turn dies with a 409 the shop did not earn. Retrying on a dedicated session
        # leaves that lock behind and contends only with a real concurrent writer.
        logger.warning("ai.budget_lock_contended_retry tenant=%s agent=%s", tenant_id, agent_id)
        return await _reserve_on_its_own_session(
            tenant_id, agent_id=agent_id, estimated_cost=estimated_cost
        )


async def _reserve_on_its_own_session(
    tenant_id: UUID,
    *,
    agent_id: UUID | None = None,
    estimated_cost: Decimal | float = 0,
) -> UUID | None:
    """Reserve inside a transaction of our own, committed at once.

    A fresh connection carries no tenant GUC, and every budget table is tenant isolated:
    without the bind the reservation is refused by RLS.
    """
    from app.core.db import bind_tenant, get_sessionmaker

    async with get_sessionmaker()() as budget_session:
        await bind_tenant(budget_session, tenant_id)
        reservation_id = await _reserve_in_session(
            budget_session, tenant_id, agent_id=agent_id, estimated_cost=estimated_cost
        )
        await budget_session.commit()
    return reservation_id


def _wants_short_transaction(session: AsyncSession) -> bool:
    """Did the caller declare that its own transaction is long-lived?"""
    holder = getattr(session, "sync_session", session)
    info = getattr(holder, "info", None) or {}
    return bool(info.get(SHORT_TRANSACTION_FLAG))


async def _reserve_in_session(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    agent_id: UUID | None = None,
    estimated_cost: Decimal | float = 0,
) -> UUID | None:
    """The reservation itself, on whichever session the caller owns."""
    from sqlalchemy import select as sa_select

    lock_id = _tenant_budget_lock_id(tenant_id)
    deadline = time.monotonic() + BUDGET_LOCK_WAIT_SECONDS
    while True:
        acquired = (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:lock_id) AS acquired"),
                {"lock_id": lock_id},
            )
        ).scalar()
        if acquired:
            break
        if time.monotonic() >= deadline:
            raise RateLimitExceededError(
                "AI budget reservation timed out waiting for another run of "
                "this tenant to release the budget lock"
            )
        await asyncio.sleep(_BUDGET_LOCK_POLL_SECONDS)

    await expire_stale_reservations(session, tenant_id)

    policies = (
        (
            await session.execute(
                sa_select(BudgetPolicy)
                .where(
                    BudgetPolicy.tenant_id == tenant_id,
                    BudgetPolicy.period == "monthly",
                )
                .order_by(BudgetPolicy.agent_id.is_(None))
            )
        )
        .scalars()
        .all()
    )
    caps = _resolve_caps(list(policies), agent_id)
    tenant_policy = next((p for p in policies if p.agent_id is None), None)
    # A negative estimate would mint budget; the estimate is a cost, floor it.
    estimate = max(Decimal(str(estimated_cost or 0)), Decimal(0))

    # The durable hard stop (two-tier budget, fe2026110504) short-circuits
    # EVERYTHING once set: the platform stopped this tenant and only a lift —
    # automatic on reactivation or manual from the console — resumes service.
    # A lift is honoured for the rest of its period, so a stop stamped after a
    # lift in the same month would be silent flip-flop and is refused.
    if tenant_policy is not None and tenant_policy.hard_stopped_at is not None:
        if tenant_policy.hard_stop_lifted_period != _current_period():
            raise AIBudgetExhaustedError(
                "AI service stopped — monthly budget hard limit reached. "
                "Renew the subscription to resume.",
                details={
                    "hard_stopped_at": tenant_policy.hard_stopped_at.isoformat(),
                    "reason": "hard_stop",
                },
            )

    # EVERY governing cap bites — tenant and agent together, each judged
    # against its own scope's spend, each dispatching its own on_exceed.
    for cap, on_exceed, scope_agent_id, _policy in caps:
        scope = f"agent:{scope_agent_id}" if scope_agent_id is not None else "tenant"
        if cap < 0:
            # A negative cap is corrupt data (the policy endpoint refuses
            # one), and corrupt must fail CLOSED: it blocks, whatever the
            # row's on_exceed says. It used to return "no reservation, no
            # cap" — unlimited spend on a data error.
            raise AIBudgetExhaustedError(
                "AI budget cap is negative",
                details={"cap": str(cap), "scope": scope, "estimate": str(estimate)},
            )
        if cap == 0:
            # Zero is a statement, not a vacancy: NO spend at this scope.
            # Dispatch the policy's own on-exceed action (block / fallback /
            # warn) for any spend attempt; warn falls through to the other
            # scope's check.
            _on_budget_exceeded(
                on_exceed,
                "AI budget cap is zero",
                details={"cap": "0", "scope": scope, "estimate": str(estimate)},
            )
            continue

        spend = await _month_spend(session, tenant_id, agent_id=scope_agent_id)
        reserved = await _reserved_spend(session, tenant_id, agent_id=scope_agent_id)
        committed = spend + reserved

        await _raise_budget_alerts(
            session, tenant_id, cap=cap, committed=committed, agent_id=scope_agent_id
        )

        # The SOFT tier (tenant scope only — an agent-scoped cap governs one
        # agent, not the tenant's subscription): crossing it warns and asks
        # for renewal, usage continues.
        soft_cap = tenant_policy.soft_cap if tenant_policy is not None else None
        if (
            scope_agent_id is None
            and soft_cap is not None
            and soft_cap > 0
            and committed + estimate >= soft_cap
        ):
            await _raise_soft_cap_alert(session, tenant_id, soft_cap=soft_cap, committed=committed)

        if committed + estimate >= cap:
            if scope_agent_id is None and on_exceed == "block" and tenant_policy is not None:
                # Stamp the durable stop ONCE per period. The flush before
                # the raise matters: the caller catches
                # AIBudgetExhaustedError and continues the same transaction
                # (handover rows), so the stamp must already be dirty here
                # to survive with it.
                if (
                    tenant_policy.hard_stopped_at is None
                    and tenant_policy.hard_stop_lifted_period != _current_period()
                ):
                    tenant_policy.hard_stopped_at = datetime.now(UTC)
                    await session.flush()
            _on_budget_exceeded(
                on_exceed,
                "monthly AI budget exceeded",
                details={
                    "spend": str(spend),
                    "reserved": str(reserved),
                    "cap": str(cap),
                    "scope": scope,
                },
            )

        # The day check mirrors the month check: active reservations count
        # here too, or N concurrent runs each under the daily cap pass
        # together by N×estimate until their reservations settle.
        day_spend = await _day_spend(session, tenant_id, agent_id=scope_agent_id)
        daily_cap = _daily_cap(cap)
        if daily_cap > 0 and day_spend + reserved + estimate >= daily_cap:
            _on_budget_exceeded(
                on_exceed,
                "daily AI budget exceeded",
                details={
                    "day_spend": str(day_spend),
                    "reserved": str(reserved),
                    "daily_cap": str(daily_cap),
                    "estimate": str(estimate),
                    "scope": scope,
                },
            )

    if not any(cap > 0 for cap, _on_exceed, _scope, _policy in caps):
        # Every governing cap is zero-with-warn: allowed, but there is no
        # positive cap to reserve against, so no reservation row.
        return None

    reservation = AIBudgetReservation(
        tenant_id=tenant_id,
        agent_id=agent_id,
        amount=estimate,
        status="active",
        expires_at=datetime.now(UTC) + timedelta(minutes=RESERVATION_TTL_MINUTES),
    )
    session.add(reservation)
    await session.flush()
    return reservation.id


async def enforce_budget(
    session: AsyncSession, tenant_id: UUID, *, agent_id: UUID | None = None
) -> dict:
    """Read-only budget view (spend, cap, ratio) without taking a reservation."""
    from sqlalchemy import select as sa_select

    policies = (
        (
            await session.execute(
                sa_select(BudgetPolicy)
                .where(
                    BudgetPolicy.tenant_id == tenant_id,
                    BudgetPolicy.period == "monthly",
                )
                .order_by(BudgetPolicy.agent_id.is_(None))
            )
        )
        .scalars()
        .all()
    )
    # Both ceilings, as in reserve: a read-only view that reported only the
    # agent cap would call a tenant over its own cap "under budget".
    caps = _resolve_caps(list(policies), agent_id)
    views = []
    for cap, on_exceed, scope_agent_id, _policy in caps:
        scope = f"agent:{scope_agent_id}" if scope_agent_id is not None else "tenant"
        if cap < 0:
            raise AIBudgetExhaustedError(
                "AI budget cap is negative",
                details={"cap": str(cap), "scope": scope},
            )
        spend = await _month_spend(session, tenant_id, agent_id=scope_agent_id)
        if spend >= cap and on_exceed == "block":
            raise AIBudgetExhaustedError(
                "monthly AI budget exceeded",
                details={"spend": str(spend), "cap": str(cap), "scope": scope},
            )
        views.append(
            {
                "scope": scope,
                "spend": str(spend),
                "cap": str(cap),
                "ratio": float(spend / cap * 100) if cap > 0 else 0.0,
                "on_exceed": on_exceed,
            }
        )
    tenant_view = views[0]
    return {
        "spend": tenant_view["spend"],
        "cap": tenant_view["cap"],
        "ratio": tenant_view["ratio"],
        "on_exceed": tenant_view["on_exceed"],
        "caps": views,
    }
