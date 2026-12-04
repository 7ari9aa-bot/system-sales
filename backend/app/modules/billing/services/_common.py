"""Common constants, helpers, and types for billing services."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from app.core.errors import ValidationError

# Capability (what a caller asks for) -> plan feature (what the plan stores).
#
# Only the capabilities that are a NUMBER or an allowlist belong here: they are answered by
# `check_entitlement` / `channel_allowed`, which compare a usage counter or a channel name.
_CAPABILITY_FEATURE: dict[str, str] = {
    "CanAddUser": "max_users",
    "CanUseAI": "ai_agents",
    "CanCreateChannel": "channels",
}

# Capability -> the APPLICATION that sells it (`app/core/plan_applications.py`).
#
# F-C-213: these were listed as known capabilities in `can()` and then looked up in the map
# above, which does not contain them, so `feature is None -> return True` made the gate
# decorative on every plan. They are not counters and no plan's `features` dict declares a
# "campaigns"/"voice" key, so mapping them to a feature would deny them everywhere instead of
# nowhere. They are products: the ladder already says which plans include the application, and
# the routes that use them (marketing/campaigns) already sit behind the same application gate,
# so this makes the capability answer agree with the route instead of contradicting it.
_CAPABILITY_APPLICATION: dict[str, str] = {
    # Campaigns are the growth.marketing product (business and above).
    "CanSendCampaign": "growth.marketing",
    # A voice session is the assistant, spoken: the same product as the text assistant.
    "CanUseVoice": "ai.customer_support",
}

# Capabilities that are deliberately open, each with the reason it is open.
#
# An empty reason is a bug, not a decision: `test_every_known_capability_is_decided` asserts
# every entry has one. Nothing sells API access yet (no plan feature, no application manifest,
# no route that asks for this capability), so there is no ladder key to point at. The moment a
# product sells it, it moves to one of the two maps above.
_UNRESTRICTED_CAPABILITIES: dict[str, str] = {
    "CanUseAPI": (
        "no product sells API access yet: no plan declares an api feature, no application "
        "manifest exists and no route calls this capability"
    ),
}

#: Every capability `can()` branches on. A capability outside this set is unknown to the
#: service and keeps the documented fail-open answer (a typo must not become an outage).
KNOWN_CAPABILITIES: frozenset[str] = frozenset(
    set(_CAPABILITY_FEATURE) | set(_CAPABILITY_APPLICATION) | set(_UNRESTRICTED_CAPABILITIES)
)

# A capability answered two ways is a contradiction nobody would notice until the two answers
# disagree in production, so it fails at import time instead.
_OVERLAP = (
    set(_CAPABILITY_FEATURE) & set(_CAPABILITY_APPLICATION)
    | set(_CAPABILITY_FEATURE) & set(_UNRESTRICTED_CAPABILITIES)
    | set(_CAPABILITY_APPLICATION) & set(_UNRESTRICTED_CAPABILITIES)
)
if _OVERLAP:  # pragma: no cover - import-time guard
    raise RuntimeError(f"capability decided twice: {sorted(_OVERLAP)}")

# Features whose "usage" is a live row count, not a period accumulator.
_DERIVED_USAGE: dict[str, str] = {
    "max_users": "tenant_users",
    "seats": "tenant_users",
}

# Canonical feature name for AI token usage.
_AI_TOKENS_FEATURE = "ai_tokens"

# Money is never a float (ADR-001). Numeric(14,2) columns are quantized with an explicit mode.
_MONEY_QUANTUM = Decimal("0.01")

_BILLING_CLOSE_LOCK_NAMESPACE = 531


def _as_decimal(value: object) -> Decimal:
    """Exact Decimal from a Numeric column — never `float()`."""
    if value is None:
        return Decimal(0)
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _quantize_money(value: Decimal) -> Decimal:
    """Exact 2dp rounding for a MONEY column."""
    return value.quantize(_MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _validate_period(period_start: date, period_end: date) -> None:
    """Reject an empty or inverted period BEFORE any database access."""
    if period_start >= period_end:
        raise ValidationError(
            "period_start must be before period_end",
            details={
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
            },
        )


def _tenant_lock_key(tenant_id: uuid.UUID) -> int:
    """31 bits of tenant id, inside int4 range, for the 2-arg advisory lock."""
    return uuid.UUID(str(tenant_id)).int & 0x7FFFFFFF


class PeriodUsage(NamedTuple):
    """One tenant's metered usage over one period."""

    features: dict[str, Decimal]
    ai_cost: Decimal
