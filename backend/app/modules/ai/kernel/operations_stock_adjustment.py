"""Operations stock-adjustment PREPARE ONLY (FIHRIST v2 Phase 9, Team B).

Merchant counted the shelf -> exact before/after/delta Plan, and stop.
Prepare seam for inventory movement ``adjust`` (Phase-0 O17/O21): the
counted quantity and a closed reason code are the only model operands;
the current balance (on_hand/reserved/quarantined), variant label and
warehouse are read server-side through an injected read-only protocol,
scoped to the caller's branch. Nothing here moves stock: no executor
parameter, no ``execute`` path (calling it raises), no import of any
inventory service or model. Applying the adjustment is a later L3
capability behind its own approval; a prepared Plan is not a movement.

Flag: ``AI_V2_OPERATIONS_STOCK_ADJUSTMENT`` -- ``off`` (default) returns
``None`` before touching reader/store/audit; ``shadow`` prepares and
records only. Any other value, including ``on``, raises: there is no
execute mode to turn on. Kill switch forces off.

Validation mirrors the domain movement service exactly, so a shadow
plan can never carry an adjustment the real write would reject:
counted >= 0, counted >= reserved (an absolute count may not go below
what orders already hold), reason in the manual closed set
{adjustment, damage} (the domain's MANUAL_MOVEMENT_REASONS; pinned by
test against the domain constant). Counted below quarantined is NOT
refused -- the domain clamps quarantine to the count -- but it is named
as an exception on the Plan up front, never silently absorbed. A count
equal to on_hand is a no-op and is refused as such, not planned.

Tenant/workspace/user/branch/permissions are server-injected via
:class:`~.policy.CallerContext`; model-supplied copies are refused, and
``warehouse_id`` is server-injected too (the reader resolves the branch
warehouse; the model never names a warehouse outside its branch).
Snapshot-hash concurrency: the Plan binds the exact balance read-set,
so any stock move between prepare and a later approval is a different
hash and needs a fresh prepare. Idempotency/supersede run against the
injected PlanStore (in-memory or async DbPlanStore), so retries across
processes dedupe and a changed snapshot supersedes the stale draft.
Voice and chat take the identical path; ``channel`` is recorded, never
branched on. Deterministic throughout: no LLM, no templates, no regex.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Protocol

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .contract import (
    SERVER_INJECTED_FIELDS,
    BranchScope,
    CapabilityContract,
    FieldSpec,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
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

logger = logging.getLogger(__name__)

CAPABILITY = "stock.adjustment_prepare"
CAPABILITY_VERSION = "1"
WORKFLOW = "operations_stock_adjustment"
WORKFLOW_VERSION = "1"
FLAG_NAME = "AI_V2_OPERATIONS_STOCK_ADJUSTMENT"

#: Closed reason vocabulary: exactly the reasons a person may type into
#: POST /inventory/movements (domain MANUAL_MOVEMENT_REASONS). Service-
#: only reasons (purchase/sale/transfer_*/...) would fake a document
#: that does not exist; they are refused by name.
ADJUSTMENT_REASONS = frozenset({"adjustment", "damage"})

#: Preparing an adjustment exposes the exact balance and pre-stages a
#: stock write; the write permission is required already at prepare so
#: a read-only role cannot stage corrections for someone else to apply.
REQUIRED_PERMISSIONS = frozenset({"inventory:read", "inventory:write"})

MERCHANT_REQUEST = "merchant_request"

#: Closed model-argument surface. Variant identity + counted quantity +
#: reason; warehouse/branch/tenant are server-side scope.
MODEL_ARG_FIELDS = frozenset({"variant_id", "counted_quantity", "reason"})

#: Sanity ceiling on one count, mirroring the reorder-level ceiling:
#: a count above this is a mis-heard number, not a shelf.
MAX_COUNTED_QUANTITY = 1_000_000


class StockAdjustmentDisabled(PermissionError):
    """Kill switch on, or execute attempted on a prepare-only seam."""


class StockAdjustmentMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare + record only; zero effect, by construction


def stock_adjustment_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> StockAdjustmentMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution is single-sourced in ``app.core.v2_flags``. Only
    ``off`` | ``shadow`` exist; ``on`` raises, no execute path exists.
    """
    return StockAdjustmentMode(
        resolve_mode("ai_v2_operations_stock_adjustment", raw, kill_switch=kill_switch)
    )


def stock_adjustment_contract() -> CapabilityContract:
    """The capability contract, shipped dark (rollout OFF).

    L2 draft: direct with audit, no approval prompt to *prepare*;
    applying the adjustment is a later L3 capability, not this one.
    """
    return CapabilityContract(
        name=CAPABILITY,
        description=(
            "Prepare a stock adjustment plan from a counted quantity "
            "against the branch balance. Prepare only: moves no stock "
            "and writes no movement."
        ),
        owner="operations",
        risk=RiskLevel.L2_DRAFT,
        permission="inventory:write",
        allowed_skills=frozenset({"orchestrator", "operations"}),
        input_schema=(
            FieldSpec("variant_id", "string"),
            FieldSpec("counted_quantity", "integer"),
            FieldSpec("reason", "string"),
        ),
        output_schema=(
            FieldSpec("plan_id", "string"),
            FieldSpec("changes_hash", "string"),
            FieldSpec("delta", "integer"),
            FieldSpec("exception_count", "integer"),
        ),
        verification=Verification.READ_BACK,
        verification_detail=(
            "re-read the stored Plan by id + changes_hash; the balance "
            "and movement ledger must be unchanged by preparation"
        ),
        rollout=RolloutFlag(flag="cap.stock.adjustment_prepare"),
        branch_scope=BranchScope.BRANCH,
    )


@dataclass(frozen=True)
class BalanceSnapshot:
    """The exact balance a count is prepared against, read server-side."""

    tenant_id: str
    workspace_id: str
    variant_id: str
    variant_label: str
    warehouse_id: str
    branch_id: str
    on_hand: int
    reserved: int
    quarantined: int
    data_version: str | None = None


class StockAdjustmentReader(Protocol):
    """Read-only governed read: the variant's balance in the caller's
    branch warehouse. ``None`` = no such variant/balance in scope (the
    preparer refuses without an existence oracle beyond the branch).
    Read-only by contract -- there is no write method to call."""

    async def read(self, ctx: CallerContext, variant_id: str) -> BalanceSnapshot | None: ...


@dataclass(frozen=True)
class StockAdjustmentSummary:
    """Immutable, render-as-is summary. The Plan's change is the
    operand of record; this is its readable view."""

    plan_id: str
    changes_hash: str
    snapshot_hash: str
    data_version: str
    branch_id: str
    warehouse_id: str
    variant_id: str
    variant_label: str
    before_on_hand: int
    counted_quantity: int
    delta: int
    reserved: int
    quarantined: int
    reason: str
    exceptions: tuple[str, ...]
    status: str = "prepared_not_executed"
    executed: bool = False  # always False here, by construction


@dataclass(frozen=True)
class StockAdjustmentResult:
    plan: Plan
    summary: StockAdjustmentSummary
    decision: Decision
    deduplicated: bool = False
    executed: bool = False


@dataclass(frozen=True)
class StockAdjustmentRefusal:
    reasons: tuple[str, ...]
    exceptions: tuple[str, ...] = ()
    decision: Decision | None = None
    executed: bool = False


@dataclass(frozen=True)
class StockAdjustmentDecisionRecord:
    """Audit record for one prepare decision. No label values; the
    plan's changes_hash binds the exact operands."""

    capability: str
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    branch_id: str | None
    channel: str
    origin: str
    outcome: str  # "prepared" | "refused" | "deduplicated"
    reasons: tuple[str, ...] = ()
    plan_id: str | None = None
    changes_hash: str | None = None
    delta: int = 0
    exception_count: int = 0
    executed: bool = False


#: Audit seam. A failing hook propagates (fail closed).
StockAdjustmentAuditHook = Callable[[StockAdjustmentDecisionRecord], None]


def _log_decision(record: StockAdjustmentDecisionRecord) -> None:
    logger.info(
        "ai.kernel.stock_adjustment capability=%s tenant=%s user=%s branch=%s "
        "channel=%s origin=%s outcome=%s reasons=%s plan=%s delta=%s "
        "exceptions=%s executed=%s",
        record.capability,
        record.tenant_id,
        record.user_id,
        record.branch_id,
        record.channel,
        record.origin,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.plan_id or "-",
        record.delta,
        record.exception_count,
        record.executed,
    )


def _validate_args(
    model_args: dict | None,
) -> tuple[str, int, str] | tuple[None, None, tuple[str, ...]]:
    args = model_args or {}
    variant_id = args.get("variant_id")
    counted = args.get("counted_quantity")
    reason = args.get("reason")
    problems: list[str] = []
    if not (isinstance(variant_id, str) and variant_id.strip()):
        problems.append("variant_id_required")
    if isinstance(counted, bool) or not isinstance(counted, int):
        problems.append("counted_quantity_must_be_integer")
    elif counted < 0:
        problems.append("counted_quantity_negative")
    elif counted > MAX_COUNTED_QUANTITY:
        problems.append("counted_quantity_above_ceiling")
    if reason not in ADJUSTMENT_REASONS:
        problems.append("reason_not_in_manual_set")
    if problems:
        return None, None, tuple(problems)
    return variant_id.strip(), counted, reason


def stock_read_set(
    snapshot: BalanceSnapshot, branch_id: str | None, *, counted_quantity: int, reason: str
) -> dict:
    """The exact read-set a stock plan's snapshot_hash binds,
    single-sourced for prepare and the Phase-12 drift re-check. The
    counted quantity/reason are the merchant's proposal (stored on the
    plan), the balances are the current read."""
    return {
        "branch_id": branch_id,
        "warehouse_id": snapshot.warehouse_id,
        "variant_id": snapshot.variant_id,
        "on_hand": snapshot.on_hand,
        "reserved": snapshot.reserved,
        "quarantined": snapshot.quarantined,
        "counted_quantity": counted_quantity,
        "reason": reason,
        "data_version": snapshot.data_version,
    }


@dataclass
class StockAdjustmentPreparer:
    """Flag-gated prepare seam. Only state held is the injected
    PlanStore plus a process-local dedupe index (the store is the
    cross-process truth)."""

    reader: StockAdjustmentReader
    mode: StockAdjustmentMode = StockAdjustmentMode.OFF
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    audit_hook: StockAdjustmentAuditHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None
    _by_key: dict[str, StockAdjustmentResult] = field(default_factory=dict)

    @classmethod
    def from_flag(cls, reader: StockAdjustmentReader, **kwargs: object) -> StockAdjustmentPreparer:
        return cls(reader=reader, mode=stock_adjustment_mode(), **kwargs)  # type: ignore[arg-type]

    async def maybe_prepare(
        self,
        ctx: CallerContext,
        *,
        task_id: str,
        step_id: str,
        origin: str = MERCHANT_REQUEST,
        model_args: dict | None = None,
        now: datetime | None = None,
    ) -> StockAdjustmentResult | StockAdjustmentRefusal | None:
        """Prepare an adjustment Plan, refuse, or -- flag off -- return
        ``None`` having touched nothing. Executes nothing, ever."""
        if self.mode is StockAdjustmentMode.OFF or self.kill_switch or kill_switch_engaged():
            return None
        now = now or datetime.now(UTC)

        def refuse(
            reasons: tuple[str, ...],
            exceptions: tuple[str, ...] = (),
            decision: Decision | None = None,
        ) -> StockAdjustmentRefusal:
            self._audit(ctx, origin, "refused", reasons, None, 0, len(exceptions))
            return StockAdjustmentRefusal(reasons, exceptions, decision)

        if self.tenant_allowlist is not None and ctx.tenant_id not in self.tenant_allowlist:
            return refuse(("tenant_not_allowlisted",))
        if origin != MERCHANT_REQUEST:
            return refuse(("origin_not_merchant_request",))
        args = model_args or {}
        injected = sorted(set(args) & SERVER_INJECTED_FIELDS)
        if injected:
            return refuse((f"server_injected_fields_supplied:{','.join(injected)}",))
        unknown = sorted(set(args) - MODEL_ARG_FIELDS)
        if unknown:
            return refuse((f"unknown_argument_fields:{','.join(unknown)}",))
        variant_id, counted, reason_or_problems = _validate_args(args)
        if variant_id is None:
            return refuse(reason_or_problems)  # type: ignore[arg-type]
        reason = reason_or_problems  # type: ignore[assignment]
        if not (ctx.tenant_id and ctx.user_id and ctx.workspace_id):
            return refuse(("missing_authenticated_context",))
        if not ctx.branch_id:
            return refuse(("branch_scope_required",))
        missing_perms = sorted(REQUIRED_PERMISSIONS - ctx.permissions)
        if missing_perms:
            return refuse((f"permission_not_held:{','.join(missing_perms)}",))

        contract = replace(
            stock_adjustment_contract(),
            rollout=RolloutFlag(flag="cap.stock.adjustment_prepare", stage=RolloutStage.SHADOW),
        )
        registry = CapabilityRegistry()
        registry.register(contract)
        registry.freeze()
        decision = ExecutionKernel(registry).authorize(
            CAPABILITY,
            ctx,
            {"variant_id": variant_id, "counted_quantity": counted, "reason": reason},
            impact=Impact(rows=1),
            now=now,
        )
        if decision.outcome is not Outcome.ALLOW:
            return refuse(decision.reasons or ("kernel_denied",), decision=decision)

        snapshot = await self.reader.read(ctx, variant_id)
        if snapshot is None:
            return refuse(("variant_balance_not_in_branch_scope",), decision=decision)
        if (
            snapshot.tenant_id != ctx.tenant_id
            or snapshot.workspace_id != ctx.workspace_id
            or snapshot.branch_id != ctx.branch_id
            or snapshot.variant_id != variant_id
            or not snapshot.warehouse_id
        ):
            return refuse(("snapshot_scope_mismatch",), decision=decision)
        if min(snapshot.on_hand, snapshot.reserved, snapshot.quarantined) < 0:
            return refuse(("snapshot_negative_balance",), decision=decision)
        if snapshot.quarantined > snapshot.on_hand:
            return refuse(("snapshot_quarantined_exceeds_on_hand",), decision=decision)

        # Domain movement rules, fail closed at prepare (see module doc).
        if counted == snapshot.on_hand:
            return refuse(("counted_equals_on_hand_no_op",), decision=decision)
        if counted < snapshot.reserved:
            return refuse(
                ("counted_below_reserved",),
                exceptions=(
                    f"reserved:{snapshot.reserved}",
                    f"counted:{counted}",
                ),
                decision=decision,
            )
        exceptions: list[str] = []
        if counted < snapshot.quarantined:
            exceptions.append(f"quarantine_clamped_on_apply:{snapshot.quarantined}->{counted}")

        delta = counted - snapshot.on_hand
        change = Change(
            entity="inventory_balance",
            entity_id=f"{snapshot.variant_id}:{snapshot.warehouse_id}",
            field="on_hand",
            before=snapshot.on_hand,
            after=counted,
            quantity=delta,
        )
        read_set = stock_read_set(snapshot, ctx.branch_id, counted_quantity=counted, reason=reason)
        plan = build_plan(
            tenant_id=ctx.tenant_id,
            workspace_id=ctx.workspace_id,
            task_id=task_id,
            step_id=step_id,
            capability=CAPABILITY,
            capability_version=CAPABILITY_VERSION,
            workflow=WORKFLOW,
            workflow_version=WORKFLOW_VERSION,
            scope={
                "branch_id": ctx.branch_id,
                "warehouse_id": snapshot.warehouse_id,
                "variant_id": snapshot.variant_id,
                "reason": reason,
            },
            changes=(change,),
            summary=(
                f"stock adjustment: {snapshot.variant_label} "
                f"{snapshot.on_hand} -> {counted} ({delta:+d}, {reason}); "
                "prepare only, no stock moved"
            ),
            read_set=read_set,
            risk=RiskLevel.L2_DRAFT,
            reversibility=contract.reversibility,
            exceptions=tuple(sorted(exceptions)),
            data_version=snapshot.data_version,
            now=now,
        )

        existing = self._by_key.get(plan.idempotency_key)
        if existing is not None and existing.plan.tenant_id == ctx.tenant_id:
            self._audit(
                ctx,
                origin,
                "deduplicated",
                (),
                existing.plan,
                existing.summary.delta,
                len(existing.summary.exceptions),
            )
            return replace(existing, deduplicated=True)

        # Cross-process truth is the store: same key = same draft
        # (dedupe); a live prior for this task/step with a different
        # key means the balance or count moved -- supersede it.
        priors = [
            p
            for p in await store_list_for_task(self.plans, ctx.tenant_id, task_id)
            if p.capability == CAPABILITY
            and p.step_id == step_id
            and p.workspace_id == ctx.workspace_id
            and p.status is PlanStatus.PREPARED
        ]
        same = next((p for p in priors if p.idempotency_key == plan.idempotency_key), None)
        if same is not None:
            summary = _summarize(same, snapshot, counted, reason)
            result = StockAdjustmentResult(
                plan=same, summary=summary, decision=decision, deduplicated=True
            )
            self._by_key[plan.idempotency_key] = result
            self._audit(ctx, origin, "deduplicated", (), same, delta, len(same.exceptions))
            return result
        for prior in priors:
            await store_transition(self.plans, ctx.tenant_id, prior.plan_id, PlanStatus.SUPERSEDED)
            plan = replace(plan, supersedes_plan_id=prior.plan_id)

        stored = await store_put(self.plans, plan)
        deduplicated = stored.plan_id != plan.plan_id
        plan = stored
        summary = _summarize(plan, snapshot, counted, reason)
        result = StockAdjustmentResult(
            plan=plan, summary=summary, decision=decision, deduplicated=deduplicated
        )
        self._by_key[plan.idempotency_key] = result
        self._audit(
            ctx,
            origin,
            "deduplicated" if deduplicated else "prepared",
            (),
            plan,
            delta,
            len(plan.exceptions),
        )
        return result

    def execute(self, *args: object, **kwargs: object) -> None:
        raise StockAdjustmentDisabled(
            "stock adjustment is prepare-only; no execute/movement path exists in this phase"
        )

    def _audit(
        self,
        ctx: CallerContext,
        origin: str,
        outcome: str,
        reasons: tuple[str, ...],
        plan: Plan | None,
        delta: int,
        exception_count: int,
    ) -> None:
        record = StockAdjustmentDecisionRecord(
            capability=CAPABILITY,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            branch_id=ctx.branch_id,
            channel=ctx.channel,
            origin=origin,
            outcome=outcome,
            reasons=reasons,
            plan_id=plan.plan_id if plan else None,
            changes_hash=plan.changes_hash if plan else None,
            delta=delta,
            exception_count=exception_count,
        )
        (self.audit_hook or _log_decision)(record)


def _summarize(
    plan: Plan,
    snapshot: BalanceSnapshot,
    counted: int,
    reason: str,
) -> StockAdjustmentSummary:
    return StockAdjustmentSummary(
        plan_id=plan.plan_id,
        changes_hash=plan.changes_hash,
        snapshot_hash=plan.snapshot_hash,
        data_version=plan.data_version,
        branch_id=snapshot.branch_id,
        warehouse_id=snapshot.warehouse_id,
        variant_id=snapshot.variant_id,
        variant_label=snapshot.variant_label,
        before_on_hand=snapshot.on_hand,
        counted_quantity=counted,
        delta=counted - snapshot.on_hand,
        reserved=snapshot.reserved,
        quarantined=snapshot.quarantined,
        reason=reason,
        exceptions=plan.exceptions,
    )
