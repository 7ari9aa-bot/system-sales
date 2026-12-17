"""Adapter: Team B settings handler -> Team A executor protocol.

Phase 8 integration. ``SettingsSetSingleCapability`` (settings_capability)
speaks CallerContext/Plan/ExecuteOutcome; ``executor_core`` speaks
ExecutionContext/ConcurrencyCheck/ProbeOutcome and owns the record
lifecycle. This adapter is the only translation between them, and it
is deliberately strict:

- Dual flag: ``execute``/``check_concurrency`` re-resolve
  ``AI_V2_SETTINGS_EXECUTE`` fresh on every call (kill switch
  included); anything but ``on`` refuses before touching the domain.
  The executor core separately requires ``AI_V2_SETTINGS_EXECUTOR=on``
  at enqueue, at claim, and immediately before submit. Either flag
  off/shadow = no domain write.
- Permissions are re-resolved at execute time through the injected
  resolver (approver membership/role NOW, not cached from approve).
  ``None`` from the resolver (revoked / not a member / inactive)
  refuses; permissions are never ``None``/bypass/trusted when they
  reach the settings domain service.
- OCC: ``check_concurrency`` reports the current history head; drift
  (including "value already equals intended" by someone else's write)
  refuses before submit -- a manual same-value write is never claimed
  as the assistant's CONFIRMED effect and no history_id is fabricated.
- Outcome mapping: proven not-applied (OCC conflict, domain refusal,
  exact before-state probe) -> ``CapabilityExecutorNotApplied``;
  ambiguous (unknown, verify mismatch, applied-without-history-move)
  -> ``CapabilityExecutorTimeout`` so the record goes UNKNOWN and
  probes, never FAILED and never blindly retried.
- ``verify``/``probe`` are read-only and run even if the flags flipped
  off after submit, so an UNKNOWN/CONFIRMED record can always be
  reconciled honestly; they have no write path.

Identity is server-injected from the stored plan/request (tenant,
workspace, branch scope, approver user id); operands come only from
the stored plan. The domain factory and permission resolver are
injected by the composition root (``app.modules.ai.settings_execution``)
so this kernel module imports no settings/identity domain code.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .executor_core import (
    CapabilityExecutionResult,
    CapabilityExecutorNotApplied,
    CapabilityExecutorTimeout,
    ConcurrencyCheck,
    ExecutionContext,
    ExecutorRefused,
)
from .policy import CallerContext
from .settings_capability import (
    EXECUTABLE_SETTING_KEYS,
    NO_HISTORY,
    PERMISSION,
    ExecuteStatus,
    SettingsDomain,
    SettingsExecuteMode,
    SettingsSetSingleCapability,
    settings_execute_mode,
)
from .unknown import ProbeOutcome

logger = logging.getLogger(__name__)

#: (session, tenant_id) -> settings domain boundary for that tenant.
DomainFactory = Callable[[Any, str], SettingsDomain]
#: (session, tenant_id, user_id) -> permission codes NOW, or None when
#: the approver is no longer an active member (refuse, never bypass).
PermissionResolver = Callable[[Any, str, str], Awaitable[frozenset[str] | None]]


class SettingsCapabilityExecutorAdapter:
    """``CapabilityExecutor`` for ``settings.set_single`` (L3 only)."""

    capability = "settings.set_single"

    def __init__(
        self,
        *,
        domain_factory: DomainFactory,
        permission_resolver: PermissionResolver,
        definition_lookup: Callable[[str], object | None] | None = None,
        mode_provider: Callable[[], SettingsExecuteMode] = settings_execute_mode,
    ) -> None:
        self._domain_factory = domain_factory
        self._permission_resolver = permission_resolver
        self._definition_lookup = definition_lookup
        self._mode_provider = mode_provider

    # -- internals -----------------------------------------------------

    def _handler(self, ctx: ExecutionContext, *, read_only: bool = False) -> Any:
        mode = SettingsExecuteMode.ON if read_only else self._mode_provider()
        return SettingsSetSingleCapability(
            domain=self._domain_factory(ctx.session, ctx.tenant_id),
            definition_lookup=self._definition_lookup,
            mode=mode,
        )

    async def _caller(self, ctx: ExecutionContext) -> CallerContext | None:
        """Server-injected caller with permissions re-resolved NOW.

        None = refuse (no approver, revoked membership, or the
        approver no longer holds ``settings:write``).
        """
        if not ctx.actor_user_id:
            return None
        permissions = await self._permission_resolver(ctx.session, ctx.tenant_id, ctx.actor_user_id)
        if permissions is None or PERMISSION not in permissions:
            return None
        plan = ctx.plan
        return CallerContext(
            user_id=ctx.actor_user_id,
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            skill="orchestrator",
            permissions=frozenset(permissions),
            branch_id=plan.scope.get("branch_id"),
            channel="screen",
        )

    def _shape_reason(self, ctx: ExecutionContext) -> str | None:
        plan = ctx.plan
        if plan.tenant_id != ctx.tenant_id or plan.workspace_id != ctx.workspace_id:
            return "tenant_workspace_mismatch"
        if plan.task_id != ctx.task_id or plan.step_id != ctx.step_id:
            return "task_step_mismatch"
        if len(plan.changes) != 1:
            return "not_single_change"
        change = plan.changes[0]
        if change.entity_id not in EXECUTABLE_SETTING_KEYS:
            return "setting_not_executable_l3"
        if plan.scope.get("setting_key") != change.entity_id:
            return "scope_key_mismatch"
        if plan.scope.get("scope") != "tenant":
            return "scope_not_tenant"
        return None

    # -- CapabilityExecutor protocol -----------------------------------

    async def check_concurrency(self, ctx: ExecutionContext) -> ConcurrencyCheck:
        if self._mode_provider() is not SettingsExecuteMode.ON:
            return ConcurrencyCheck(ok=False, reason="settings_execute_off")
        reason = self._shape_reason(ctx)
        if reason is not None:
            return ConcurrencyCheck(ok=False, reason=reason)
        caller = await self._caller(ctx)
        if caller is None:
            return ConcurrencyCheck(ok=False, reason="permission_not_held")
        change = ctx.plan.changes[0]
        handler = self._handler(ctx)
        try:
            snapshot = await handler.domain.read(caller, change.entity_id)
        except Exception:  # noqa: BLE001 -- cannot prove freshness: defer
            logger.exception(
                "ai.kernel.settings_adapter concurrency_read_failed plan=%s", ctx.plan.plan_id
            )
            return ConcurrencyCheck(ok=False, reason="concurrency_check_failed")
        current = snapshot.history_id or NO_HISTORY
        if current != ctx.expected_data_version:
            # History moved since prepare (manual edit, another plan,
            # reset/rollback -- including a manual write to the very
            # intended value): drift, never overwrite, never claim.
            return ConcurrencyCheck(
                ok=False, current_data_version=current, reason="data_version_mismatch"
            )
        if snapshot.current_value != change.before:
            return ConcurrencyCheck(
                ok=False, current_data_version=current, reason="before_value_moved"
            )
        return ConcurrencyCheck(ok=True, current_data_version=current)

    async def execute(self, ctx: ExecutionContext) -> CapabilityExecutionResult:
        mode = self._mode_provider()
        if mode is not SettingsExecuteMode.ON:
            # Proven no write; deferred code parks instead of failing.
            raise ExecutorRefused(
                "settings_execute_shadow"
                if mode is SettingsExecuteMode.SHADOW
                else "settings_execute_off"
            )
        reason = self._shape_reason(ctx)
        if reason is not None:
            raise CapabilityExecutorNotApplied(reason)
        caller = await self._caller(ctx)
        if caller is None:
            raise CapabilityExecutorNotApplied("permission_not_held")
        handler = self._handler(ctx)
        outcome = await handler.execute(caller, ctx.plan, now=ctx.now)
        if outcome.status is ExecuteStatus.APPLIED:
            if not outcome.history_id or outcome.history_id == ctx.expected_data_version:
                # Claimed applied but no new history revision: do not
                # fabricate a history_id or a confirmation -- UNKNOWN.
                raise CapabilityExecutorTimeout()
            return CapabilityExecutionResult(
                output={
                    "setting_key": ctx.plan.changes[0].entity_id,
                    "history_id": outcome.history_id,
                    "verified": True,
                }
            )
        if outcome.status is ExecuteStatus.ALREADY_APPLIED:
            # Intended value was already present without our write
            # (race with a manual edit): proven not our effect.
            raise CapabilityExecutorNotApplied("already_applied_not_assistant")
        if outcome.status in (ExecuteStatus.OCC_CONFLICT, ExecuteStatus.NOT_APPLIED):
            raise CapabilityExecutorNotApplied(
                outcome.reasons[0] if outcome.reasons else outcome.status.value
            )
        if outcome.status is ExecuteStatus.REFUSED:
            code = outcome.reasons[0] if outcome.reasons else "domain_refused"
            if code in ("flag_off", "shadow_prepare_only"):
                raise ExecutorRefused("settings_execute_off")
            raise CapabilityExecutorNotApplied(code)
        # UNKNOWN / VERIFY_MISMATCH: unproven -- probe, never retry.
        raise CapabilityExecutorTimeout()

    async def verify(self, ctx: ExecutionContext) -> ProbeOutcome:
        caller = await self._caller(ctx)
        if caller is None:
            return ProbeOutcome.INCONCLUSIVE
        handler = self._handler(ctx, read_only=True)
        try:
            result = await handler.verify(caller, ctx.plan)
        except Exception:  # noqa: BLE001 -- unproven verification is inconclusive
            logger.exception("ai.kernel.settings_adapter verify_failed plan=%s", ctx.plan.plan_id)
            return ProbeOutcome.INCONCLUSIVE
        if result.matches and (result.history_id or NO_HISTORY) != ctx.expected_data_version:
            return ProbeOutcome.FOUND
        return ProbeOutcome.INCONCLUSIVE

    async def probe(self, ctx: ExecutionContext) -> ProbeOutcome:
        caller = await self._caller(ctx)
        if caller is None:
            return ProbeOutcome.INCONCLUSIVE
        handler = self._handler(ctx, read_only=True)
        try:
            result = await handler.probe(caller, ctx.plan)
        except Exception:  # noqa: BLE001 -- a failing probe is inconclusive
            logger.exception("ai.kernel.settings_adapter probe_failed plan=%s", ctx.plan.plan_id)
            return ProbeOutcome.INCONCLUSIVE
        return result.outcome
