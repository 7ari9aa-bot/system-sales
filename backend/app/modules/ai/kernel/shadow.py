"""Shadow Mode prepare path (Phase 2): real Plans, zero execution.

Shadow is the default for write capabilities: the preparer authorizes through
the deterministic kernel (permission, skill, closed-schema args), builds the
exact immutable Plan a merchant would approve, stores it with a shadow
Execution Record, and stops. There is no executor parameter and no execute
method -- executing nothing is structural, not a flag someone can forget.

Flags are per capability and per tenant, with a global kill switch that stops
even shadow preparation. First shadow capability: ``settings.set_single``
(prepare-only; its OCC expected_history_id becomes the snapshot operand).
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field, replace
from datetime import datetime

from app.core.v2_flags import kill_switch_engaged

from .contract import CapabilityContract, RolloutFlag, RolloutStage
from .execution import ExecutionRecord, ExecutionStore, InMemoryExecutionStore
from .plan import (
    Change,
    InMemoryPlanStore,
    Plan,
    PlanStatus,
    PlanStore,
    build_plan,
    store_list_for_task,
    store_put,
    store_transition,
)
from .policy import CallerContext, Decision, ExecutionKernel, Impact, Outcome
from .registry import CapabilityRegistry


class ShadowDisabled(PermissionError):
    """Kill switch on, or capability/tenant not shadow-enabled."""


@dataclass(frozen=True)
class ShadowConfig:
    """Default OFF: no capability shadow-prepares until a caller opts it
    in explicitly (Phase 5C -- a default-on shadow surface bypassed
    every ``AI_V2_*`` flag for anyone constructing a preparer directly).
    Executes nothing regardless. ``tenant_allowlist=None`` means every
    tenant may shadow-prepare an opted-in capability (zero effect); a
    set restricts shadow to those tenants."""

    shadow_capabilities: frozenset[str] = frozenset()
    tenant_allowlist: frozenset[str] | None = None
    kill_switch: bool = False

    def allows(self, capability: str, tenant_id: str) -> bool:
        if self.kill_switch or kill_switch_engaged() or capability not in self.shadow_capabilities:
            return False
        return self.tenant_allowlist is None or tenant_id in self.tenant_allowlist


@dataclass(frozen=True)
class ShadowResult:
    plan: Plan
    record: ExecutionRecord
    decision: Decision
    executed: bool = False  # always False in shadow, by construction
    deduplicated: bool = False  # store returned the existing live plan


@dataclass
class ShadowPreparer:
    registry: CapabilityRegistry
    # Injected store protocols (DB implementations plug in here; the
    # in-memory defaults are for tests/local shadow drills).
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    executions: ExecutionStore = field(default_factory=InMemoryExecutionStore)
    config: ShadowConfig = field(default_factory=ShadowConfig)

    def prepare(
        self,
        capability: str,
        ctx: CallerContext,
        args: dict,
        *,
        task_id: str,
        step_id: str,
        changes: tuple[Change, ...],
        summary: str,
        read_set: dict,
        scope: dict | None = None,
        exceptions: tuple[str, ...] = (),
        capability_version: str = "1",
        workflow: str = "assistant_write",
        workflow_version: str = "1",
        impact: Impact | None = None,
        data_version: str | None = None,
        now: datetime | None = None,
    ) -> ShadowResult:
        plan, decision = self._authorize_and_build(
            capability,
            ctx,
            args,
            task_id=task_id,
            step_id=step_id,
            changes=changes,
            summary=summary,
            read_set=read_set,
            scope=scope,
            exceptions=exceptions,
            capability_version=capability_version,
            workflow=workflow,
            workflow_version=workflow_version,
            impact=impact,
            data_version=data_version,
            now=now,
        )
        plan = self._supersede_priors_sync(plan)
        stored = self.plans.put(plan)
        record = self.executions.create(stored, shadow=True)
        return ShadowResult(
            plan=stored,
            record=record,
            decision=decision,
            deduplicated=stored.plan_id != plan.plan_id,
        )

    async def prepare_async(
        self,
        capability: str,
        ctx: CallerContext,
        args: dict,
        *,
        task_id: str,
        step_id: str,
        changes: tuple[Change, ...],
        summary: str,
        read_set: dict,
        scope: dict | None = None,
        exceptions: tuple[str, ...] = (),
        capability_version: str = "1",
        workflow: str = "assistant_write",
        workflow_version: str = "1",
        impact: Impact | None = None,
        data_version: str | None = None,
        now: datetime | None = None,
    ) -> ShadowResult:
        """DB-store shape of :meth:`prepare` (Phase 10 caller wiring):
        same authorize/build, but plan + shadow execution record go
        through the async DbPlanStore/DbExecutionStore when injected.
        The stored plan (idempotent live-key replay returns the stored
        one) is what the record binds. Executes nothing."""
        plan, decision = self._authorize_and_build(
            capability,
            ctx,
            args,
            task_id=task_id,
            step_id=step_id,
            changes=changes,
            summary=summary,
            read_set=read_set,
            scope=scope,
            exceptions=exceptions,
            capability_version=capability_version,
            workflow=workflow,
            workflow_version=workflow_version,
            impact=impact,
            data_version=data_version,
            now=now,
        )
        plan = await self._supersede_priors(plan)
        stored = await store_put(self.plans, plan)
        record = self.executions.create(stored, shadow=True)
        if inspect.isawaitable(record):
            record = await record
        return ShadowResult(
            plan=stored,
            record=record,
            decision=decision,
            deduplicated=stored.plan_id != plan.plan_id,
        )

    def _priors(self, plan: Plan, stored: tuple[Plan, ...]) -> list[Plan]:
        # Same task/step/capability/workspace, still PREPARED, different
        # content: the stale plan is superseded so an approval can never
        # land on old operands (the ops/product preparer pattern; the
        # settings path was missing it). A same-key prior is the dedupe
        # case and is left for the store's live-key return. An APPROVED
        # prior is never superseded here -- that intent is in flight.
        return [
            prior
            for prior in stored
            if prior.capability == plan.capability
            and prior.step_id == plan.step_id
            and prior.workspace_id == plan.workspace_id
            and prior.status is PlanStatus.PREPARED
            and prior.idempotency_key != plan.idempotency_key
        ]

    def _supersede_priors_sync(self, plan: Plan) -> Plan:
        for prior in self._priors(plan, self.plans.list_for_task(plan.tenant_id, plan.task_id)):
            self.plans.transition(plan.tenant_id, prior.plan_id, PlanStatus.SUPERSEDED)
            plan = replace(plan, supersedes_plan_id=prior.plan_id)
        return plan

    async def _supersede_priors(self, plan: Plan) -> Plan:
        stored = await store_list_for_task(self.plans, plan.tenant_id, plan.task_id)
        for prior in self._priors(plan, stored):
            await store_transition(self.plans, plan.tenant_id, prior.plan_id, PlanStatus.SUPERSEDED)
            plan = replace(plan, supersedes_plan_id=prior.plan_id)
        return plan

    def _authorize_and_build(
        self,
        capability: str,
        ctx: CallerContext,
        args: dict,
        *,
        task_id: str,
        step_id: str,
        changes: tuple[Change, ...],
        summary: str,
        read_set: dict,
        scope: dict | None = None,
        exceptions: tuple[str, ...] = (),
        capability_version: str = "1",
        workflow: str = "assistant_write",
        workflow_version: str = "1",
        impact: Impact | None = None,
        data_version: str | None = None,
        now: datetime | None = None,
    ) -> tuple[Plan, Decision]:
        if not self.config.allows(capability, ctx.tenant_id):
            raise ShadowDisabled(f"shadow not enabled for {capability} / tenant")
        contract = self.registry.get(capability)
        kernel = ExecutionKernel(self._shadow_registry(contract))
        decision = kernel.authorize(capability, ctx, args, impact=impact or Impact(), now=now)
        if decision.outcome is not Outcome.PREPARE_ONLY:
            raise ShadowDisabled(
                f"shadow prepare refused: {decision.outcome.value} {decision.reasons}"
            )
        plan = build_plan(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            task_id=task_id,
            step_id=step_id,
            capability=capability,
            capability_version=capability_version,
            workflow=workflow,
            workflow_version=workflow_version,
            scope=scope or {},
            changes=changes,
            summary=summary,
            read_set=read_set,
            risk=contract.risk,
            reversibility=contract.reversibility,
            exceptions=exceptions,
            data_version=data_version,
            now=now,
        )
        return plan, decision

    def prepare_settings_set_single(
        self,
        ctx: CallerContext,
        *,
        key: str,
        value: dict,
        expected_history_id: str,
        current_value: object,
        task_id: str,
        step_id: str,
        now: datetime | None = None,
    ) -> ShadowResult:
        """The one safe prepare capability wired end-to-end in Phase 2."""
        return self.prepare(
            "settings.set_single",
            ctx,
            {"key": key, "value": value, "expected_history_id": expected_history_id},
            task_id=task_id,
            step_id=step_id,
            changes=(
                Change(
                    entity="workspace_setting",
                    entity_id=key,
                    field="value",
                    before=current_value,
                    after=value,
                ),
            ),
            summary=f"settings.set_single {key}",
            read_set={"key": key, "value": current_value, "history_id": expected_history_id},
            scope={"setting_key": key},
            now=now,
        )

    def execute(self, *args: object, **kwargs: object) -> None:
        raise ShadowDisabled("shadow mode executes nothing; no execute path exists")

    @staticmethod
    def _shadow_registry(contract: CapabilityContract) -> CapabilityRegistry:
        """Same contract, rollout forced to SHADOW: the kernel then returns
        PREPARE_ONLY for writes and can never ALLOW an effect here."""
        registry = CapabilityRegistry()
        registry.register(
            replace(
                contract,
                rollout=RolloutFlag(flag=contract.rollout.flag, stage=RolloutStage.SHADOW),
            )
        )
        registry.freeze()
        return registry
