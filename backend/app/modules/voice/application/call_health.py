"""Is the call path healthy, or is it failing quietly?

A closed call carries a reason, and the reason says who ended it: the caller, the shop's policy,
or the plumbing. Nothing read those reasons, so a provider that started rejecting sockets, or a
media path that kept dying, looked exactly like a quiet afternoon — the calls just stopped
finishing well and no one was told.

This module turns the reasons into one number an operator can act on: of the calls that finished
in the window, how many ended because the plumbing broke. The threshold is deliberately high on
both sides (enough calls to mean something, a big enough share to be a pattern) because a single
failed call on a shop's first attempt is not an outage.

`voice_sessions` carries ENABLE + FORCE row level security, so the read runs one bound
transaction per active tenant and the results are summed — an unbound query would match zero
rows and report a perfectly healthy platform.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.voice.domain.models import VoiceSessionRow
from app.modules.voice.domain.states import VoiceSessionState

logger = logging.getLogger(__name__)

#: How far back a call counts as "recent". Long enough for a slow shop to have a few calls,
#: short enough that this morning's outage does not keep the alarm on all day.
CALL_HEALTH_WINDOW_MINUTES = 60

#: A ratio over two or three calls is noise. Below this many finished calls there is no ratio.
MIN_CALLS_FOR_RATIO = 5

#: Of the calls that finished, this share has to have broken for it to be a pattern rather than
#: a bad microphone on one caller's phone.
FAILURE_RATIO_THRESHOLD = 0.25

#: Reasons that mean the plumbing broke, not the caller leaving and not the shop's policy.
#: `setup_failed` is deliberately absent: a refused microphone is the caller's device, and
#: counting it would make every first-time user look like an outage.
FAILURE_REASONS = frozenset(
    {
        "provider_protocol_error",
        "provider_transport_error",
        "media_lost",
        "media_lost_timeout",
        "setup_timeout",
        "call_failed",
    }
)

#: Reasons that are the system working as intended. Listed so the monitor's arithmetic is
#: auditable: everything not here and not in FAILURE_REASONS is caller-side or shop policy.
EXPECTED_REASONS = frozenset(
    {
        "caller_hangup",
        "provider_closed",
        "max_duration",
        "handoff",
        "access_revoked",
        "setup_failed",
    }
)


def is_failure(reason: str | None) -> bool:
    """Whether a close reason means our side broke. Pure, so it is testable."""
    return (reason or "") in FAILURE_REASONS


@dataclass(frozen=True)
class CallHealth:
    """What finished in the window, by reason."""

    total: int = 0
    by_reason: dict[str, int] = field(default_factory=dict)

    @property
    def failures(self) -> int:
        return sum(count for reason, count in self.by_reason.items() if is_failure(reason))

    @property
    def ratio(self) -> float:
        return self.failures / self.total if self.total else 0.0

    def summary(self, limit: int = 4) -> str:
        """The breakdown an operator reads in the alert, worst first."""
        ordered = sorted(self.by_reason.items(), key=lambda item: (-item[1], item[0]))
        return ", ".join(f"{reason} x{count}" for reason, count in ordered[:limit])

    def merged(self, other: CallHealth) -> CallHealth:
        merged: dict[str, int] = dict(self.by_reason)
        for reason, count in other.by_reason.items():
            merged[reason] = merged.get(reason, 0) + count
        return CallHealth(total=self.total + other.total, by_reason=merged)


def should_alert(
    health: CallHealth,
    *,
    min_calls: int = MIN_CALLS_FOR_RATIO,
    threshold: float = FAILURE_RATIO_THRESHOLD,
) -> bool:
    """Whether this window is a pattern. Pure, so the thresholds are testable."""
    return health.total >= min_calls and health.ratio >= threshold


async def tenant_call_health(session: AsyncSession, *, since: datetime) -> CallHealth:
    """Call health for the tenant bound to this session.

    The caller must have bound ``app.tenant_id`` first (see ``call_health_across_tenants``);
    an unbound session legitimately returns an empty result because RLS hides every row.
    """
    rows = (
        await session.execute(
            select(VoiceSessionRow.close_reason, func.count(VoiceSessionRow.id))
            .where(
                VoiceSessionRow.state == VoiceSessionState.CLOSED.value,
                VoiceSessionRow.updated_at >= since,
            )
            .group_by(VoiceSessionRow.close_reason)
        )
    ).all()
    by_reason = {(reason or "unknown"): int(count) for reason, count in rows}
    return CallHealth(total=sum(by_reason.values()), by_reason=by_reason)


async def call_health_across_tenants(
    *, window_minutes: int = CALL_HEALTH_WINDOW_MINUTES, now: datetime | None = None
) -> CallHealth:
    """Sum every active tenant's window, one bound transaction each.

    The enumeration rides the global Tenant table (the only cross-tenant read the app role is
    allowed) because a single unbound query over voice_sessions matches zero rows: that version
    of this monitor would report a healthy platform forever.
    """
    from app.core.db import bind_tenant, get_sessionmaker
    from app.modules.identity.models import Tenant

    since = (now or datetime.now(UTC)) - timedelta(minutes=window_minutes)
    async with get_sessionmaker()() as session:
        tenant_ids = (
            (await session.execute(select(Tenant.id).where(Tenant.is_active))).scalars().all()
        )

    total = CallHealth()
    for tenant_id in tenant_ids:
        async with get_sessionmaker()() as session:
            async with session.begin():
                await bind_tenant(session, tenant_id)
                total = total.merged(await tenant_call_health(session, since=since))
    return total
