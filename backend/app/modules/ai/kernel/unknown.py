"""UNKNOWN resolution machine. Design only in this thin slice -- no effect
has run, so nothing can be UNKNOWN yet; this is the contract Phase 2/3
execution must plug into.

Ownership (Phase-0 must-fix): the Kernel owns the UNKNOWN state and this
machine, the capability defines its probe, the Task layer schedules probe
attempts. The model never retries a side effect and never guesses an
outcome to the merchant: while UNKNOWN, the only honest report is
"جارٍ التحقق" (verification in progress).

Terminal honesty: RESOLVED_NOT_APPLIED is reached only on a conclusive
not-found probe. An inconclusive probe can never manufacture a failure
claim, and a found probe is the only path to a success claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .contract import ProbeSpec


class ProbeOutcome(Enum):
    FOUND = "found"  # effect exists in the source system
    NOT_FOUND = "not_found"  # effect absent (conclusive only if probe says so)
    INCONCLUSIVE = "inconclusive"  # probe itself could not tell


class ResolutionState(Enum):
    UNKNOWN = "unknown"
    RESOLVED_APPLIED = "resolved_applied"
    RESOLVED_NOT_APPLIED = "resolved_not_applied"  # safe to re-prepare, never auto-retry
    ESCALATED = "escalated"  # ops alert + one clear merchant decision


@dataclass(frozen=True)
class Resolution:
    state: ResolutionState
    attempt: int
    next_probe_delay_seconds: int | None = None  # None = no further probe scheduled
    escalate_ops: bool = False
    merchant_message_key: str = "verifying"  # never a guessed success/failure


def backoff_seconds(probe: ProbeSpec, attempt: int) -> int:
    """Exponential backoff, capped. attempt is 1-based (first retry = 1)."""
    delay = probe.initial_backoff_seconds * (2 ** max(0, attempt - 1))
    return min(delay, probe.max_backoff_seconds)


def resolve(
    probe: ProbeSpec,
    outcome: ProbeOutcome,
    *,
    attempt: int,
    elapsed_seconds: int,
) -> Resolution:
    """One deterministic transition. ``attempt`` counts probes already run."""
    if outcome is ProbeOutcome.FOUND:
        return Resolution(ResolutionState.RESOLVED_APPLIED, attempt, merchant_message_key="applied")
    if outcome is ProbeOutcome.NOT_FOUND and probe.conclusive_not_found:
        return Resolution(
            ResolutionState.RESOLVED_NOT_APPLIED,
            attempt,
            merchant_message_key="not_applied",
        )
    # INCONCLUSIVE, or NOT_FOUND the probe cannot prove: still UNKNOWN.
    exhausted = attempt >= probe.max_attempts or elapsed_seconds >= probe.deadline_seconds
    if exhausted:
        return Resolution(
            ResolutionState.ESCALATED,
            attempt,
            escalate_ops=True,
            merchant_message_key="needs_decision",
        )
    return Resolution(
        ResolutionState.UNKNOWN,
        attempt,
        next_probe_delay_seconds=backoff_seconds(probe, attempt + 1),
        merchant_message_key="verifying",
    )
