"""Operations purchase-draft PREPARE ONLY (FIHRIST v2 Phase 4, Team C).

Low stock -> suggested quantities -> supplier-grouped draft Plan, and stop.
Prepare seam for scenario O-01 (Phase-0 scenarios doc): reads a server-side
snapshot through an injected read-only protocol, applies the SAME
deterministic replenishment arithmetic the inventory domain already uses
(``inventory/services/replenishment.py``: projected stock vs target, MOQ
floor, order-multiple ceiling), links each line to its supplier, and stores
one immutable L2 Plan with an immutable summary/exception list.

Structural no-write guarantee, not a flag someone can forget:

- No executor parameter, no ``execute`` path (calling it raises), and no
  import of any purchasing/inventory service or model. Creating a purchase
  order, approving a reorder suggestion, or moving stock is a later phase
  behind its own approval; nothing here can do it.
- The only store touched is the injected :class:`~.plan.PlanStore` protocol
  (in-memory by default; DB implementation plugs in at runtime wiring).
  A draft Plan is not a purchase order and changes no stock, supplier
  balance, or money.

Flag: ``AI_V2_OPERATIONS_PURCHASE_DRAFT`` -- ``off`` (default) returns
``None`` before touching reader/store/audit (zero behaviour change, and the
kill switch); ``shadow`` prepares and records only. Any other value,
including ``on``, raises: there is no execute mode to turn on. The
Settings field (``ai_v2_operations_purchase_draft``, default off) and the
shared-registry registration landed at Phase-4 integration; the runtime
reader wiring remains a hook (module tail).

Supplier period rule (binding): when the merchant named no period, supplier
history scope is ALL RECORDED -- never an assumed window (no silent 30
days). An explicit period must name both bounds; a snapshot whose declared
period differs from the requested one is refused fail-closed, because it
means the reader assumed a period for us.

Tenant/workspace/user/branch/permissions are server-injected via
:class:`~.policy.CallerContext`; model-supplied copies are refused. Branch
scope is enforced twice: the context must carry a branch, and every
snapshot row must belong to it -- a row outside it is a reader leak and
refuses the whole prepare, never a silent filter. Voice and chat take the
identical path; ``channel`` is recorded, never branched on. Deterministic
throughout: no LLM, no templates, no regex.
"""

from __future__ import annotations

import logging
import math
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

CAPABILITY = "purchase.plan_draft"
CAPABILITY_VERSION = "1"
WORKFLOW = "operations_purchase_draft"
WORKFLOW_VERSION = "1"
FLAG_NAME = "AI_V2_OPERATIONS_PURCHASE_DRAFT"

#: The deterministic rule sizing every suggested quantity. Named so a draft
#: line's evidence cites exactly which arithmetic produced it; it is the
#: inventory domain's replenishment rule re-stated, not a model impression
#: and not a second sizing policy.
QUANTITY_RULE = "replenishment.projected_target_moq_multiple.v1"

#: Both grants required: stock visibility alone (frontline
#: ``inventory:read``) must not expose supplier/cost linkage, and
#: ``purchasing:read`` alone must not expose branch balances. Mirrors the
#: purchasing router's money gate, tightened for a draft joining the two.
REQUIRED_PERMISSIONS = frozenset({"inventory:read", "purchasing:read"})

#: Only intent origin that may prepare a draft. Server-set from where the
#: request actually came from -- never by the model. Attachment/customer
#: content is data, never an instruction to buy.
MERCHANT_REQUEST = "merchant_request"

#: Closed model-argument surface: an explicit supplier-history period
#: (both bounds) and nothing else. Branch/warehouse/tenant/supplier
#: selection are server-side scope.
MODEL_ARG_FIELDS = frozenset({"period_start", "period_end"})

ALL_RECORDED = "all_recorded"


class PurchaseDraftDisabled(PermissionError):
    """Kill switch on, or execute attempted on a prepare-only seam."""


class PurchaseDraftMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare + record only; zero effect, by construction


def purchase_draft_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> PurchaseDraftMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    Only ``off`` | ``shadow`` exist; ``on`` raises, no execute path exists.
    """
    return PurchaseDraftMode(
        resolve_mode("ai_v2_operations_purchase_draft", raw, kill_switch=kill_switch)
    )


def purchase_draft_contract() -> CapabilityContract:
    """The capability contract, shipped dark (rollout OFF).

    L2 draft: direct with audit, no approval prompt to *prepare*; approving
    the draft into a real order is a later L3/L4 capability, not this one.
    Registered dark (rollout OFF) in the shared seed registry at Phase-4
    integration.
    """
    return CapabilityContract(
        name=CAPABILITY,
        description=(
            "Prepare a supplier-grouped purchase draft from low-stock "
            "balances with deterministic suggested quantities. Prepare "
            "only: creates no purchase order and moves no stock."
        ),
        owner="operations",
        risk=RiskLevel.L2_DRAFT,
        permission="purchasing:read",
        allowed_skills=frozenset({"orchestrator", "operations"}),
        input_schema=(
            FieldSpec("period_start", "string", required=False),
            FieldSpec("period_end", "string", required=False),
        ),
        output_schema=(
            FieldSpec("plan_id", "string"),
            FieldSpec("changes_hash", "string"),
            FieldSpec("line_count", "integer"),
            FieldSpec("exception_count", "integer"),
        ),
        verification=Verification.READ_BACK,
        verification_detail=(
            "re-read the stored Plan by id + changes_hash; stock and "
            "purchase orders must be unchanged by preparation"
        ),
        rollout=RolloutFlag(flag="cap.purchase.plan_draft"),
        branch_scope=BranchScope.BRANCH,
    )


@dataclass(frozen=True)
class LowStockRow:
    """One low-stock balance, read server-side. All operands are real
    system values; the model never supplies or edits them."""

    variant_id: str
    variant_label: str
    warehouse_id: str
    branch_id: str
    on_hand: int
    quarantined: int
    reserved: int
    incoming: int  # already on order / in transit toward this warehouse
    reorder_level: int  # effective level (variant setting or shop default)
    target_stock: int | None = None  # policy max_stock; None = level+safety
    safety_stock: int = 0
    moq: int = 1
    order_multiple: int = 1
    lead_time_days: int | None = None
    # Supplier linkage: policy preferred supplier (or catalog relation).
    # None means genuinely unlinked -- an exception, never a guess.
    supplier_id: str | None = None
    supplier_name: str | None = None
    supplier_status: str | None = None  # "active" | "inactive"
    supplier_source: str | None = None  # e.g. "policy_preferred"
    unit_cost_minor: int | None = None  # None = no trusted cost on record


@dataclass(frozen=True)
class PurchaseDraftSnapshot:
    """The exact read-set a draft is prepared against.

    ``period`` is what the reader actually scoped supplier history to:
    ``"all_recorded"`` or an explicit ``(start, end)`` pair. It must equal
    the requested period or preparation refuses (assumed-period guard).
    ``data_version`` is the reader's version token when entities expose
    one; otherwise the plan binds the snapshot hash.
    """

    tenant_id: str
    workspace_id: str
    rows: tuple[LowStockRow, ...]
    period: str | tuple[str, str] = ALL_RECORDED
    data_version: str | None = None


class PurchaseDraftReader(Protocol):
    """Read-only governed reads: low-stock balances for the caller's branch
    + supplier linkage. DB implementation plugs in at runtime wiring
    (low_stock_alerts + replenishment policy preferred supplier + supplier
    lookup, proving warehouse in branch scope); tests inject a fake.
    Read-only by contract -- there is no write method to call."""

    async def read(
        self, ctx: CallerContext, period: str | tuple[str, str]
    ) -> PurchaseDraftSnapshot: ...


@dataclass(frozen=True)
class DraftLine:
    variant_id: str
    variant_label: str
    warehouse_id: str
    supplier_id: str
    supplier_name: str | None
    suggested_quantity: int
    unit_cost_minor: int | None
    amount_minor: int | None  # None when cost unknown; never invented
    evidence: tuple[tuple[str, object], ...]  # ordered operand record

    def evidence_dict(self) -> dict:
        return dict(self.evidence)


@dataclass(frozen=True)
class SupplierGroup:
    supplier_id: str
    supplier_name: str | None
    lines: tuple[DraftLine, ...]
    total_quantity: int
    # Sum over lines WITH a trusted cost; ``cost_complete`` says whether
    # that sum is the whole group or only the costed part of it.
    total_amount_minor: int
    cost_complete: bool


@dataclass(frozen=True)
class PurchaseDraftSummary:
    """Immutable, render-as-is summary. The Plan's changes are the
    operands of record; this is their grouped view."""

    plan_id: str
    changes_hash: str
    snapshot_hash: str
    data_version: str
    branch_id: str
    period: str | tuple[str, str]
    groups: tuple[SupplierGroup, ...]
    exceptions: tuple[str, ...]
    line_count: int
    total_quantity: int
    total_amount_minor: int
    cost_complete: bool
    quantity_rule: str = QUANTITY_RULE
    status: str = "prepared_not_executed"
    executed: bool = False  # always False here, by construction


@dataclass(frozen=True)
class PurchaseDraftResult:
    plan: Plan
    summary: PurchaseDraftSummary
    decision: Decision
    deduplicated: bool = False  # identical retry returned the stored draft
    executed: bool = False


@dataclass(frozen=True)
class PurchaseDraftRefusal:
    """Recorded refusal: understood, deterministically refused before any
    plan existed. ``executed`` is always False."""

    reasons: tuple[str, ...]
    exceptions: tuple[str, ...] = ()
    decision: Decision | None = None
    executed: bool = False


@dataclass(frozen=True)
class PurchaseDraftDecisionRecord:
    """Audit record for one prepare decision. No operand values; the
    plan's changes_hash binds the exact lines."""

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
    line_count: int = 0
    exception_count: int = 0
    executed: bool = False


#: Audit seam. A failing hook propagates (fail closed): a draft decision
#: that cannot be recorded must not silently proceed.
PurchaseDraftAuditHook = Callable[[PurchaseDraftDecisionRecord], None]


def _log_decision(record: PurchaseDraftDecisionRecord) -> None:
    logger.info(
        "ai.kernel.purchase_draft capability=%s tenant=%s user=%s branch=%s "
        "channel=%s origin=%s outcome=%s reasons=%s plan=%s lines=%s "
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
        record.line_count,
        record.exception_count,
        record.executed,
    )


def suggested_quantity(row: LowStockRow) -> tuple[int, dict]:
    """Deterministic sizing rule + evidence operands.

    Mirrors ``ReplenishmentService.evaluate_variant`` exactly:
    projected = on_hand - quarantined - reserved + incoming;
    target = max_stock, else reorder_level + safety_stock;
    qty = max(target - projected, moq), ceiled to order_multiple.
    Returns 0 when projected already covers target (no purchase needed;
    caller records an exception, it does not order anyway).
    """
    projected = row.on_hand - row.quarantined - row.reserved + row.incoming
    target = (
        row.target_stock if row.target_stock is not None else (row.reorder_level + row.safety_stock)
    )
    gross = target - projected
    evidence = {
        "rule": QUANTITY_RULE,
        "on_hand": row.on_hand,
        "quarantined": row.quarantined,
        "reserved": row.reserved,
        "incoming": row.incoming,
        "projected_stock": projected,
        "reorder_level": row.reorder_level,
        "target_stock": target,
        "target_source": (
            "policy_max_stock"
            if row.target_stock is not None
            else "reorder_level_plus_safety_stock"
        ),
        "safety_stock": row.safety_stock,
        "gross_requirement": gross,
        "moq": row.moq,
        "order_multiple": row.order_multiple,
        "lead_time_days": row.lead_time_days,
        "supplier_source": row.supplier_source,
    }
    if gross <= 0:
        evidence["suggested_quantity"] = 0
        return 0, evidence
    qty = max(gross, row.moq)
    if row.order_multiple > 1:
        qty = math.ceil(qty / row.order_multiple) * row.order_multiple
    evidence["suggested_quantity"] = qty
    return qty, evidence


def _row_problem(row: LowStockRow) -> str | None:
    """Operand sanity, fail closed: a corrupt balance must never size a
    purchase. Returns a reason code or None."""
    if not (row.variant_id and row.warehouse_id and row.branch_id):
        return "row_missing_identity"
    if min(row.on_hand, row.quarantined, row.reserved, row.incoming) < 0:
        return "row_negative_balance"
    if row.quarantined > row.on_hand:
        return "row_quarantined_exceeds_on_hand"
    if row.reorder_level < 0 or row.safety_stock < 0:
        return "row_negative_level"
    if row.target_stock is not None and row.target_stock < 0:
        return "row_negative_target"
    if row.moq < 1 or row.order_multiple < 1:
        return "row_invalid_moq_or_multiple"
    if row.unit_cost_minor is not None and row.unit_cost_minor < 0:
        return "row_negative_unit_cost"
    return None


def _requested_period(
    model_args: dict | None,
) -> tuple[str | tuple[str, str] | None, tuple[str, ...]]:
    """Resolve supplier-history period. None named = ALL RECORDED, never
    an assumed window. Half a period is refused."""
    args = model_args or {}
    start, end = args.get("period_start"), args.get("period_end")
    if start is None and end is None:
        return ALL_RECORDED, ()
    if not (isinstance(start, str) and start.strip()) or not (isinstance(end, str) and end.strip()):
        return None, ("period_requires_both_bounds",)
    if end < start:
        return None, ("period_end_before_start",)
    return (start, end), ()


def purchase_read_set(
    snapshot: PurchaseDraftSnapshot, branch_id: str | None, period: str | tuple[str, str]
) -> dict:
    """The exact read-set a purchase plan's snapshot_hash binds,
    single-sourced for prepare and the Phase-12 drift re-check."""
    return {
        "branch_id": branch_id,
        "period": list(period) if isinstance(period, tuple) else period,
        "rows": [
            {
                "variant_id": r.variant_id,
                "warehouse_id": r.warehouse_id,
                "branch_id": r.branch_id,
                "on_hand": r.on_hand,
                "quarantined": r.quarantined,
                "reserved": r.reserved,
                "incoming": r.incoming,
                "reorder_level": r.reorder_level,
                "target_stock": r.target_stock,
                "safety_stock": r.safety_stock,
                "moq": r.moq,
                "order_multiple": r.order_multiple,
                "lead_time_days": r.lead_time_days,
                "supplier_id": r.supplier_id,
                "supplier_status": r.supplier_status,
                "unit_cost_minor": r.unit_cost_minor,
            }
            for r in sorted(snapshot.rows, key=lambda r: (r.variant_id, r.warehouse_id))
        ],
        "data_version": snapshot.data_version,
    }


def purchase_draft_lines(
    snapshot: PurchaseDraftSnapshot,
) -> tuple[list[DraftLine], list[str]]:
    """Lines + exceptions a snapshot drafts, exactly as prepare does.

    Single-sourced so the drift re-check can name which stored lines
    moved without a second copy of the eligibility rules.
    """
    lines: list[DraftLine] = []
    exceptions: list[str] = []
    for row in sorted(snapshot.rows, key=lambda r: (r.variant_id, r.warehouse_id)):
        tag = f"{row.variant_id}@{row.warehouse_id}"
        qty, evidence = suggested_quantity(row)
        if qty <= 0:
            exceptions.append(f"no_purchase_needed_projected_covers_target:{tag}")
            continue
        if not row.supplier_id:
            # Flagged and excluded; rest of draft still prepares
            # (Phase-0 O-01 failure branch). Never guess a supplier.
            exceptions.append(f"missing_supplier:{tag}")
            continue
        if row.supplier_status != "active":
            exceptions.append(f"supplier_not_active:{tag}:{row.supplier_id}")
            continue
        if row.unit_cost_minor is None:
            exceptions.append(f"missing_unit_cost:{tag}:{row.supplier_id}")
        lines.append(
            DraftLine(
                variant_id=row.variant_id,
                variant_label=row.variant_label,
                warehouse_id=row.warehouse_id,
                supplier_id=row.supplier_id,
                supplier_name=row.supplier_name,
                suggested_quantity=qty,
                unit_cost_minor=row.unit_cost_minor,
                amount_minor=(
                    qty * row.unit_cost_minor if row.unit_cost_minor is not None else None
                ),
                evidence=tuple(evidence.items()),
            )
        )
    lines.sort(key=lambda line: (line.supplier_id, line.variant_id, line.warehouse_id))
    return lines, exceptions


@dataclass
class PurchaseDraftPreparer:
    """Flag-gated prepare seam. Construct once per process (or per test);
    only state held is the injected PlanStore plus the idempotency index
    of drafts this process prepared."""

    reader: PurchaseDraftReader
    mode: PurchaseDraftMode = PurchaseDraftMode.OFF
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    audit_hook: PurchaseDraftAuditHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None
    _by_key: dict[str, PurchaseDraftResult] = field(default_factory=dict)
    _latest_by_step: dict[tuple[str, str, str], str] = field(default_factory=dict)

    @classmethod
    def from_flag(cls, reader: PurchaseDraftReader, **kwargs: object) -> PurchaseDraftPreparer:
        return cls(reader=reader, mode=purchase_draft_mode(), **kwargs)  # type: ignore[arg-type]

    async def maybe_prepare(
        self,
        ctx: CallerContext,
        *,
        task_id: str,
        step_id: str,
        origin: str = MERCHANT_REQUEST,
        model_args: dict | None = None,
        now: datetime | None = None,
    ) -> PurchaseDraftResult | PurchaseDraftRefusal | None:
        """Prepare a draft Plan, refuse, or -- flag off -- return ``None``
        having touched nothing (no reader, no store, no audit).

        ``ctx``/``origin``/``task_id``/``step_id`` are server-side;
        ``model_args`` may carry only an explicit period. Executes
        nothing, ever.
        """
        if self.mode is PurchaseDraftMode.OFF or self.kill_switch or kill_switch_engaged():
            return None
        now = now or datetime.now(UTC)

        def refuse(
            reasons: tuple[str, ...],
            exceptions: tuple[str, ...] = (),
            decision: Decision | None = None,
        ) -> PurchaseDraftRefusal:
            self._audit(ctx, origin, "refused", reasons, None, len(exceptions))
            return PurchaseDraftRefusal(reasons, exceptions, decision)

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
        period, period_problems = _requested_period(args)
        if period is None:
            return refuse(period_problems)
        if not (ctx.tenant_id and ctx.user_id and ctx.workspace_id):
            return refuse(("missing_authenticated_context",))
        if not ctx.branch_id:
            return refuse(("branch_scope_required",))
        missing_perms = sorted(REQUIRED_PERMISSIONS - ctx.permissions)
        if missing_perms:
            return refuse((f"permission_not_held:{','.join(missing_perms)}",))

        # Kernel authorization on the closed schema. Contract ships OFF;
        # this seam's shadow flag lifts it to SHADOW for this call only --
        # L2 prepare, never execute.
        contract = replace(
            purchase_draft_contract(),
            rollout=RolloutFlag(flag="cap.purchase.plan_draft", stage=RolloutStage.SHADOW),
        )
        registry = CapabilityRegistry()
        registry.register(contract)
        registry.freeze()
        kernel_args = {k: v for k, v in args.items() if v is not None}
        decision = ExecutionKernel(registry).authorize(
            CAPABILITY, ctx, kernel_args, impact=Impact(rows=1), now=now
        )
        if decision.outcome is not Outcome.ALLOW:
            return refuse(decision.reasons or ("kernel_denied",), decision=decision)

        snapshot = await self.reader.read(ctx, period)
        if snapshot.tenant_id != ctx.tenant_id or snapshot.workspace_id != ctx.workspace_id:
            return refuse(("snapshot_scope_mismatch",), decision=decision)
        if snapshot.period != period:
            # Reader scoped supplier history to a period nobody asked
            # for. Refuse rather than draft on an assumed window.
            return refuse(("snapshot_period_mismatch_assumed_period",), decision=decision)

        seen: set[tuple[str, str]] = set()
        for row in snapshot.rows:
            if row.branch_id != ctx.branch_id:
                return refuse(("snapshot_row_outside_branch_scope",), decision=decision)
            key = (row.variant_id, row.warehouse_id)
            if key in seen:
                return refuse(("snapshot_duplicate_variant_warehouse",), decision=decision)
            seen.add(key)
            problem = _row_problem(row)
            if problem:
                return refuse((problem,), decision=decision)

        lines, exceptions = purchase_draft_lines(snapshot)

        if not lines:
            return refuse(
                ("no_draftable_lines",),
                exceptions=tuple(sorted(exceptions)),
                decision=decision,
            )

        changes = tuple(
            Change(
                entity="purchase_draft_line",
                entity_id=f"{line.supplier_id}:{line.variant_id}:{line.warehouse_id}",
                field="suggested_quantity",
                before=None,
                after=line.suggested_quantity,
                amount_minor=line.amount_minor,
                quantity=line.suggested_quantity,
            )
            for line in lines
        )
        read_set = purchase_read_set(snapshot, ctx.branch_id, period)
        supplier_ids = sorted({line.supplier_id for line in lines})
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
                "supplier_ids": supplier_ids,
                "warehouse_ids": sorted({line.warehouse_id for line in lines}),
                "period": list(period) if isinstance(period, tuple) else period,
                "quantity_rule": QUANTITY_RULE,
            },
            changes=changes,
            summary=(
                f"purchase draft: {len(lines)} line(s), "
                f"{sum(line.suggested_quantity for line in lines)} unit(s), "
                f"{len(supplier_ids)} supplier(s), "
                f"{len(exceptions)} exception(s); prepare only, no order created"
            ),
            read_set=read_set,
            risk=RiskLevel.L2_DRAFT,
            reversibility=contract.reversibility,
            exceptions=tuple(sorted(exceptions)),
            data_version=snapshot.data_version,
            now=now,
        )

        # Idempotency: plan key derives from task+step+exact content
        # hash, so a retry of the same intent against the same snapshot
        # returns the stored draft instead of preparing a second one.
        existing = self._by_key.get(plan.idempotency_key)
        if existing is not None and existing.plan.tenant_id == ctx.tenant_id:
            self._audit(
                ctx, origin, "deduplicated", (), existing.plan, len(existing.summary.exceptions)
            )
            return replace(existing, deduplicated=True)

        # Cross-process truth is the store, not this process's index
        # (Phase 9 wiring: DbPlanStore). A live plan for this task/step/
        # capability with the same key is the same draft (dedupe); with a
        # different key the snapshot moved, so the still-prepared prior
        # draft is superseded -- approval can never cover stale lines.
        # Snapshot-hash concurrency: the hash is in the key, so any
        # balance/supplier/cost change is a different key by construction.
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
            summary = _summarize(same, lines, same.exceptions, ctx.branch_id, period)
            result = PurchaseDraftResult(
                plan=same, summary=summary, decision=decision, deduplicated=True
            )
            self._by_key[plan.idempotency_key] = result
            self._latest_by_step[(ctx.tenant_id, task_id, step_id)] = plan.idempotency_key
            self._audit(ctx, origin, "deduplicated", (), same, len(same.exceptions))
            return result
        for prior in priors:
            await store_transition(self.plans, ctx.tenant_id, prior.plan_id, PlanStatus.SUPERSEDED)
            cached = self._by_key.get(prior.idempotency_key)
            if cached is not None:
                self._by_key[prior.idempotency_key] = replace(
                    cached, plan=replace(prior, status=PlanStatus.SUPERSEDED)
                )
            plan = replace(plan, supersedes_plan_id=prior.plan_id)

        stored = await store_put(self.plans, plan)
        deduplicated = stored.plan_id != plan.plan_id
        plan = stored
        summary = _summarize(
            plan,
            lines,
            plan.exceptions if deduplicated else tuple(sorted(exceptions)),
            ctx.branch_id,
            period,
        )
        result = PurchaseDraftResult(
            plan=plan, summary=summary, decision=decision, deduplicated=deduplicated
        )
        self._by_key[plan.idempotency_key] = result
        self._latest_by_step[(ctx.tenant_id, task_id, step_id)] = plan.idempotency_key
        self._audit(
            ctx,
            origin,
            "deduplicated" if deduplicated else "prepared",
            (),
            plan,
            len(plan.exceptions),
        )
        return result

    def execute(self, *args: object, **kwargs: object) -> None:
        raise PurchaseDraftDisabled(
            "purchase draft is prepare-only; no execute/order path exists in this phase"
        )

    def _audit(
        self,
        ctx: CallerContext,
        origin: str,
        outcome: str,
        reasons: tuple[str, ...],
        plan: Plan | None,
        exception_count: int,
    ) -> None:
        record = PurchaseDraftDecisionRecord(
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
            line_count=len(plan.changes) if plan else 0,
            exception_count=exception_count,
        )
        (self.audit_hook or _log_decision)(record)


def _summarize(
    plan: Plan,
    lines: list[DraftLine],
    exceptions: tuple[str, ...],
    branch_id: str,
    period: str | tuple[str, str],
) -> PurchaseDraftSummary:
    groups: list[SupplierGroup] = []
    for supplier_id in sorted({line.supplier_id for line in lines}):
        group_lines = tuple(line for line in lines if line.supplier_id == supplier_id)
        groups.append(
            SupplierGroup(
                supplier_id=supplier_id,
                supplier_name=group_lines[0].supplier_name,
                lines=group_lines,
                total_quantity=sum(line.suggested_quantity for line in group_lines),
                total_amount_minor=sum(
                    line.amount_minor for line in group_lines if line.amount_minor is not None
                ),
                cost_complete=all(line.amount_minor is not None for line in group_lines),
            )
        )
    return PurchaseDraftSummary(
        plan_id=plan.plan_id,
        changes_hash=plan.changes_hash,
        snapshot_hash=plan.snapshot_hash,
        data_version=plan.data_version,
        branch_id=branch_id,
        period=period,
        groups=tuple(groups),
        exceptions=exceptions,
        line_count=len(lines),
        total_quantity=sum(line.suggested_quantity for line in lines),
        total_amount_minor=sum(g.total_amount_minor for g in groups),
        cost_complete=all(g.cost_complete for g in groups),
    )


# Phase 9 (Team B) wiring: the runtime reader + DB PlanStore composition
# live in ``app.workers.operations_prepare`` (branch-scoped warehouses,
# low-stock definition from inventory.stock_view, InventoryPolicy +
# Supplier + variant avg cost + open-PO/transfer incoming; period = all
# recorded unless the merchant named both bounds). Remaining hook: the
# assistant tool surface (chat+voice, one path) behind the same flag --
# until it lands the flag stays ``wired=False`` in the registry, honestly.
# Approval -> purchase order creation is a separate later capability with
# its own Plan/approval; nothing here executes.
