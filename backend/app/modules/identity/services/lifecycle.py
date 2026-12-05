"""TenantLifecycleService — §48 state machine, capability policies, transition logic.

Extracted from the original monolithic service.py.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.identity.models import Tenant
from app.modules.identity.services._common import (
    _now,
    _record_audit,
    _record_security_event,
)

# --- tenant lifecycle (spec §48) -------------------------------------------
#
# State machine — every transition is validated, never assigned directly:
#
#   provisioning ──> trial ──> active <──> past_due ──> grace
#         │            │         │  ▲          │           │
#         └──> active ─┘         │  └──────────┘           │
#                               │  (payment received)     │
#                               ▼                         ▼
#                           suspended ──> offboarding ──> deleted [terminal]
#
# `deleted` is reachable ONLY from `offboarding` (platform-validation §5):
# every platform pairs deletion with a retention window, and a tenant that
# goes straight from active/suspended to `deleted` bypasses the window, the
# export and the restore chance entirely. The gate lives in transition():
# the state must be `offboarding`, the 30-day window must have elapsed, and
# the §49 export must exist on the tenant row (or be explicitly waived).
# `is_active` (the coarse flag) is derived from the state via
# TenantLifecycleService.is_coarse_active. The two can never disagree because
# transition() is the only writer of both.
TENANT_LIFECYCLE_STATES: tuple[str, ...] = (
    "provisioning",
    "trial",
    "trial_expired",
    "active",
    "past_due",
    "grace",
    "suspended",
    "offboarding",
    "deleted",
)

TENANT_INITIAL_STATE = "provisioning"

# current state -> states it may move to. `deleted` is terminal, and it is
# reachable ONLY from `offboarding` — see the diagram above (§5).
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "provisioning": frozenset({"trial", "active"}),
    "trial": frozenset({"trial_expired", "active", "past_due", "suspended", "offboarding"}),
    # A trial that ran out unpaid. Paying (or the platform admin) brings it back to active;
    # the owner can still ask to leave. It never goes to past_due/grace: nothing was ever billed.
    "trial_expired": frozenset({"active", "suspended", "offboarding"}),
    # active -> trial_expired exists ONLY for the trial-expiry sweep. A new tenant is created
    # `active` (the column default) and its trial lives on the subscription, so that is where it
    # lapses from. The sweep refuses any tenant that ever paid: this is not a general lock switch.
    "active": frozenset({"trial_expired", "past_due", "suspended", "offboarding"}),
    "past_due": frozenset({"active", "grace", "suspended", "offboarding"}),
    "grace": frozenset({"active", "suspended", "offboarding"}),
    "suspended": frozenset({"active", "offboarding"}),
    "offboarding": frozenset({"active", "deleted"}),
    "deleted": frozenset(),
}

# Lifecycle targets that RESTORE service or steer billing (external audit
# finding 1): anything that takes a tenant out of past_due/grace/suspension
# re-opens the money firehose, and `deleted` is the irreversible half of the
# same authority. Those transitions are platform-admin-only.
PLATFORM_ONLY_LIFECYCLE_TARGETS: frozenset[str] = frozenset(
    {"active", "past_due", "grace", "trial_expired", "deleted"}
)
# The only target a non-platform-admin may request through the route.
TENANT_REQUESTABLE_LIFECYCLE_TARGETS: frozenset[str] = frozenset({"offboarding"})

# States in which the tenant still operates normally.
TENANT_OPERATIONAL_STATES: frozenset[str] = frozenset(
    {"provisioning", "trial", "active", "past_due", "grace"}
)

# Entering one of these states takes capability away from the tenant.
_REASON_REQUIRED: frozenset[str] = frozenset({"suspended", "offboarding", "deleted"})

# §67: security event types for lifecycle changes.
_LIFECYCLE_SECURITY_EVENTS: dict[str, str] = {
    "suspended": "tenant_suspended",
    "offboarding": "tenant_offboarding_started",
    "deleted": "tenant_deleted",
}

# How long a tenant keeps working after payment fails, and how long after
# offboarding starts the data is retained before deletion.
GRACE_PERIOD_DAYS = 14
OFFBOARDING_RETENTION_DAYS = 30


@dataclass(frozen=True, slots=True)
class TenantCapabilityPolicy:
    """What a tenant is allowed to do in a given lifecycle state (§48)."""

    allows_login: bool
    allows_api: bool
    allows_ai: bool
    allows_channels: bool
    allows_automation: bool
    allows_data_access: bool


_FULL = TenantCapabilityPolicy(
    allows_login=True,
    allows_api=True,
    allows_ai=True,
    allows_channels=True,
    allows_automation=True,
    allows_data_access=True,
)
_SETUP = TenantCapabilityPolicy(
    allows_login=True,
    allows_api=True,
    allows_ai=False,
    allows_channels=False,
    allows_automation=False,
    allows_data_access=True,
)
_SUSPENDED = TenantCapabilityPolicy(
    allows_login=False,
    allows_api=False,
    allows_ai=False,
    allows_channels=False,
    allows_automation=False,
    allows_data_access=True,
)
_OFFBOARDING = TenantCapabilityPolicy(
    allows_login=True,
    allows_api=False,
    allows_ai=False,
    allows_channels=False,
    allows_automation=False,
    allows_data_access=True,
)
# A trial that ended without payment: the owner can sign in, see the billing page and export their
# data, but the business API is closed until they pay. Same capabilities as offboarding, but it does
# NOT start the deletion clock (see transition()).
_TRIAL_EXPIRED = _OFFBOARDING

_DELETED = TenantCapabilityPolicy(
    allows_login=False,
    allows_api=False,
    allows_ai=False,
    allows_channels=False,
    allows_automation=False,
    allows_data_access=False,
)

STATE_POLICIES: dict[str, TenantCapabilityPolicy] = {
    "provisioning": _SETUP,
    "trial": _FULL,
    "trial_expired": _TRIAL_EXPIRED,
    "active": _FULL,
    "past_due": _FULL,
    "grace": _FULL,
    "suspended": _SUSPENDED,
    "offboarding": _OFFBOARDING,
    "deleted": _DELETED,
}


def _enforce_deletion_readiness(tenant: Tenant, *, now, waive_export: bool) -> None:
    """The §5 deletion gate: refuse the purge until the policy is met.

    Every platform pairs deletion with a retention window and a pre-delete
    export (GitHub/Shopify 90 days, Notion 30). FIHRIST's window is 30 days
    (``OFFBOARDING_RETENTION_DAYS``). The checks run in the order a caller
    can act on them — wrong state, then no clock, then clock still running,
    then no export — and each refusal names the remedy. A waive is recorded
    on the tenant row here (flushed by the caller) so the audit written
    after it can carry the decision.
    """
    if tenant.lifecycle_state != "offboarding":
        raise ConflictError(
            "a tenant can only be deleted from offboarding — move it to "
            "offboarding first, so the retention window runs and the data "
            "can be exported before the purge"
        )
    if tenant.deletion_scheduled_at is None:
        raise ConflictError(
            "this tenant never entered offboarding (no deletion date was "
            "scheduled) — move it to offboarding first, so the retention "
            "window runs before the purge"
        )
    if now < tenant.deletion_scheduled_at:
        remaining = tenant.deletion_scheduled_at - now
        raise ConflictError(
            "the retention window has not elapsed — deletion is scheduled "
            f"for {tenant.deletion_scheduled_at.isoformat()} "
            f"({remaining.days} days remaining); the tenant can still be "
            "restored to active until then"
        )
    if tenant.data_export_path is None and not waive_export:
        raise ConflictError(
            "export the tenant's data first (POST "
            "/tenants/{tenant_id}/offboarding/export) or waive the export "
            "explicitly with waive_export=true — a purge without a copy out "
            "is refused"
        )
    if waive_export:
        tenant.data_export_waived = True
        tenant.data_export_waived_at = now


class TenantLifecycleService:
    """Owns the §48 tenant lifecycle: transitions, timestamps and audit."""

    @staticmethod
    async def get(session, tenant_id: uuid.UUID, *, for_update: bool = False) -> Tenant:
        statement = select(Tenant).where(Tenant.id == tenant_id)
        if for_update:
            statement = statement.with_for_update()
        tenant = (await session.execute(statement)).scalar_one_or_none()
        if tenant is None:
            raise NotFoundError("tenant not found")
        return tenant

    @staticmethod
    def policy_for(state: str) -> TenantCapabilityPolicy:
        """The capability policy for a state (unknown state is a bug, not a 404)."""
        try:
            return STATE_POLICIES[state]
        except KeyError:
            raise ValidationError(f"unknown tenant lifecycle state: {state}") from None

    @staticmethod
    def is_state(tenant: Tenant, state: str) -> bool:
        """Callers ask this instead of poking `is_active`."""
        return tenant.lifecycle_state == state

    @staticmethod
    def is_coarse_active(state: str) -> bool:
        """The `is_active` value a state maps to (single source of the rule)."""
        return state in TENANT_OPERATIONAL_STATES

    @staticmethod
    async def transition(
        session,
        tenant_id: uuid.UUID,
        target: str,
        *,
        reason: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        waive_export: bool = False,
        actor_is_platform_admin: bool = False,
    ) -> Tenant:
        """Move a tenant to `target`, or refuse with a clear conflict.

        `waive_export` applies only to `deleted`: the platform admin may
        skip the pre-delete export, but only by saying so explicitly — the
        waive is recorded on the tenant row and in the audit trail, never
        silent.

        `actor_is_platform_admin` is enforced HERE, not only in the
        routers (round 5, Sec-L4): the targets that restore service or
        steer billing (``PLATFORM_ONLY_LIFECYCLE_TARGETS`` — active,
        past_due, grace, trial_expired, deleted) refuse a non-admin
        caller even when the call comes from a service rather than HTTP.
        A platform-owned job with no user actor (the trial-expiry sweep)
        passes True explicitly — it IS the platform, not a tenant.
        """
        if not isinstance(target, str) or target not in STATE_POLICIES:
            raise ValidationError(f"unknown tenant lifecycle state: {target!r}")
        if reason is not None and not isinstance(reason, str):
            raise ValidationError(f"a reason must be a string, got {type(reason).__name__}")
        if not isinstance(waive_export, bool):
            raise ValidationError(
                f"waive_export must be a boolean, got {type(waive_export).__name__}"
            )
        if target in _REASON_REQUIRED and not (reason or "").strip():
            raise ValidationError(f"a reason is required to move a tenant to {target}")
        if target in PLATFORM_ONLY_LIFECYCLE_TARGETS and not actor_is_platform_admin:
            raise PermissionDeniedError(
                f"moving a tenant to {target} requires a platform admin — "
                "tenant admins may only request offboarding"
            )

        tenant = await TenantLifecycleService.get(session, tenant_id, for_update=True)
        current = tenant.lifecycle_state
        now = _now()
        if target == "deleted":
            # The §5 deletion gate runs BEFORE the generic graph check, so
            # each refusal names the policy that failed instead of the bare
            # edge list.
            _enforce_deletion_readiness(tenant, now=now, waive_export=waive_export)
        allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
        if target not in allowed:
            if allowed:
                hint = f" (allowed: {', '.join(sorted(allowed))})"
            else:
                hint = " — deleted is terminal"
            raise ConflictError(f"cannot move a {current} tenant to {target}{hint}")

        was_active = tenant.is_active
        tenant.lifecycle_state = target
        tenant.is_active = TenantLifecycleService.is_coarse_active(target)
        tenant.status_reason = reason
        tenant.suspended_at = now if target == "suspended" else None
        tenant.grace_ends_at = (
            now + timedelta(days=GRACE_PERIOD_DAYS) if target == "grace" else None
        )
        tenant.deletion_scheduled_at = (
            now + timedelta(days=OFFBOARDING_RETENTION_DAYS) if target == "offboarding" else None
        )

        after = {
            "lifecycle_state": target,
            "is_active": tenant.is_active,
            "reason": reason,
        }
        if target == "deleted":
            # The audit row is anonymised by the delete that follows, but it
            # survives — and the waive decision must survive with it.
            after["export_waived"] = bool(tenant.data_export_waived)
        await _record_audit(
            session,
            tenant.id,
            actor_user_id,
            "tenant.lifecycle_changed",
            "tenant",
            tenant.id,
            before={"lifecycle_state": current, "is_active": was_active},
            after=after,
        )
        event_type = _LIFECYCLE_SECURITY_EVENTS.get(target)
        if event_type is None and target == "active" and current in _REASON_REQUIRED:
            event_type = "tenant_reactivated"
        details: dict[str, object] = {"from": current, "to": target, "reason": reason}
        if target == "deleted":
            details["export_waived"] = bool(tenant.data_export_waived)
        await _record_security_event(
            event_type or "tenant_lifecycle_changed",
            details=details,
            tenant_id=tenant.id,
            actor_user_id=actor_user_id,
        )
        if target == "active":
            # Reactivation is the automatic "renewal" moment: registered
            # modules (ai budget hard-stop lift) get the same decoupled hook
            # contract tenant creation uses. Function-scope import — identity
            # must not import ai (or anything module-scoped) at module scope.
            from app.core.tenancy import dispatch_tenant_reactivated_hooks

            await dispatch_tenant_reactivated_hooks(session, tenant.id)
        await session.flush()
        if target == "deleted":
            # "deleted" is terminal in both senses: the state flips AND the
            # data goes. The 30-day retention ran in the offboarding state
            # (enforced by _enforce_deletion_readiness above, not assumed),
            # and the export (or its audited waive) is on the tenant row;
            # once the platform moves the tenant to deleted, the offboarding
            # delete removes every tenant-scoped row child-first
            # (services/offboarding.py) and the tenant row itself. The
            # deletion's own security event is removed with the tenant's
            # other security events; the anonymised audit row (tenant_id
            # NULL, legal retention) is the surviving record.
            # The returned tenant is expunged so the router can still read
            # the state it just set from memory — the row no longer exists.
            from app.modules.identity.services.offboarding import delete_tenant

            await delete_tenant(session, tenant_id)
            session.expunge(tenant)
        return tenant
