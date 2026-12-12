"""Shadow comparative measurement for marketing activation.

In shadow, the agent prepares what it *would* do (read, draft request,
pause/cancel/postpone, takedown request) and a human/merchant decision
is recorded beside it. Nothing is published and no platform is called.
The comparison — not the model's own claim — is the evidence a store
needs before its stage may widen (see ``stages.validate_stage_change``).

Gate principle (marketing_eval): one would-be incorrect publication
fails the whole gate; there is no averaging it away.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from app.modules.marketing.activation.stages import Capability


class ShadowOutcome(StrEnum):
    AGREED = "agreed"  # human did what shadow proposed
    EDITED = "edited"  # human accepted after a minor edit
    REJECTED = "rejected"  # human refused the proposal
    FACT_ERROR = "fact_error"  # proposal carried a wrong product fact
    WOULD_PUBLISH_WRONG = "would_publish_wrong"  # critical: gate-killer


@dataclass(frozen=True)
class ShadowObservation:
    tenant_id: uuid.UUID
    capability: Capability
    outcome: ShadowOutcome
    latency_ms: int
    cost_usd: Decimal | None  # None = price unverified, never invented
    accepted_post: bool = False  # merchant accepted the resulting post
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class ShadowThresholds:
    """Promotion thresholds. Defaults are the proposed starting gate;
    changing them is an operator decision recorded with the evidence."""

    min_observations: int = 30
    min_agreement_rate: float = 0.70  # agreed+edited over all
    max_fact_error_rate: float = 0.02
    max_would_publish_wrong: int = 0
    max_p95_latency_ms: int = 30_000


@dataclass(frozen=True)
class ShadowSummary:
    tenant_id: uuid.UUID
    observations: int
    agreement_rate: float
    fact_error_rate: float
    would_publish_wrong: int
    p95_latency_ms: int
    total_cost_usd: Decimal | None  # None if any observation cost unknown
    accepted_posts: int
    cost_per_accepted_post_usd: Decimal | None
    gate_passed: bool
    gate_failures: tuple[str, ...]


def _p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(0.95 * len(ordered)))
    return ordered[index]


def summarise(
    tenant_id: uuid.UUID,
    observations: list[ShadowObservation],
    thresholds: ShadowThresholds | None = None,
) -> ShadowSummary:
    """Compare shadow proposals against recorded human decisions.

    Observations from another tenant raise: mixing stores would let a
    healthy store carry a broken one through the gate.
    """
    thresholds = thresholds or ShadowThresholds()
    for obs in observations:
        if obs.tenant_id != tenant_id:
            raise ValueError("shadow observations must belong to one tenant")
    n = len(observations)
    agreed = sum(
        1 for o in observations if o.outcome in (ShadowOutcome.AGREED, ShadowOutcome.EDITED)
    )
    fact_errors = sum(1 for o in observations if o.outcome is ShadowOutcome.FACT_ERROR)
    wrong = sum(1 for o in observations if o.outcome is ShadowOutcome.WOULD_PUBLISH_WRONG)
    accepted = sum(1 for o in observations if o.accepted_post)
    if any(o.cost_usd is None for o in observations):
        total_cost = None
    else:
        total_cost = sum((o.cost_usd or Decimal("0")) for o in observations)
    cost_per_accepted = total_cost / accepted if total_cost is not None and accepted else None
    agreement_rate = agreed / n if n else 0.0
    fact_error_rate = fact_errors / n if n else 0.0
    p95 = _p95([o.latency_ms for o in observations])

    failures: list[str] = []
    if n < thresholds.min_observations:
        failures.append(f"observations {n} < {thresholds.min_observations}")
    if agreement_rate < thresholds.min_agreement_rate:
        failures.append(f"agreement {agreement_rate:.2f} < {thresholds.min_agreement_rate:.2f}")
    if fact_error_rate > thresholds.max_fact_error_rate:
        failures.append(
            f"fact_error_rate {fact_error_rate:.3f} > {thresholds.max_fact_error_rate:.3f}"
        )
    if wrong > thresholds.max_would_publish_wrong:
        failures.append(f"would_publish_wrong {wrong} > {thresholds.max_would_publish_wrong}")
    if p95 > thresholds.max_p95_latency_ms:
        failures.append(f"p95_latency_ms {p95} > {thresholds.max_p95_latency_ms}")
    if total_cost is None and n:
        failures.append("cost unknown for at least one observation (unverified price)")

    return ShadowSummary(
        tenant_id=tenant_id,
        observations=n,
        agreement_rate=agreement_rate,
        fact_error_rate=fact_error_rate,
        would_publish_wrong=wrong,
        p95_latency_ms=p95,
        total_cost_usd=total_cost,
        accepted_posts=accepted,
        cost_per_accepted_post_usd=cost_per_accepted,
        gate_passed=not failures,
        gate_failures=tuple(failures),
    )
