"""L3 settings execution core (FIHRIST v2 Phase 8, Team A).

The executor *infrastructure* for exactly one capability,
``settings.set_single`` (L3). This module owns the gate, the execution
record lifecycle, UNKNOWN verify-before-retry, idempotent replay,
concurrency/data_version checking, audit and the task step/verifier
adapters. It does NOT implement the settings domain write: Team B plugs
that in by registering a :class:`CapabilityExecutor` (see the protocol
below) in a :class:`CapabilityExecutorRegistry`. Until an executor is
registered, turning the flag ``on`` queues nothing -- the designed gate
is flag + registered executor + live hash-bound approval + L3 settings
plan, all re-checked in the worker before submit. ``on`` alone never
silently executes.

Flag ``AI_V2_SETTINGS_EXECUTOR`` (``Settings.ai_v2_settings_executor``),
default **off**, composing with ``AI_V2_DECIDE_SURFACE=shadow`` and
``AI_V2_APPROVAL_RUNTIME=shadow`` (the approval lifecycle it executes
from) AND with ``AI_V2_SETTINGS_EXECUTE`` (the settings handler's own
flag, Team B): execution requires BOTH settings flags ``on``. Either
flag off/shadow -- or the kill switch -- means no queue and no domain
write, whatever the other flag says (dual-flag gate, Phase 8
integration). The settings handler itself is wired in by
``settings_executor_adapter`` via the composition root
(``app.modules.ai.settings_execution``); registration alone enables
nothing while either flag is off.

- ``off``    -- zero behaviour change: approve records the decision and
  queues no job (Phase 7 behaviour), the worker handler is not
  registered, and a job row that outlives a flag flip no-ops.
- ``shadow`` -- approve records a would-execute audit event and queues
  nothing; executes nothing, by construction (no submit path).
- ``on``     -- approve queues ONE task-execution job iff the full gate
  passes; the worker re-checks the gate (flag, kill switch, capability,
  risk, registered executor, live approval, plan expiry) before submit.
- anything else raises (``app.core.v2_flags`` registry). The global
  kill switch forces ``off`` at resolution and is re-checked before
  submit and before the domain call.

Refusals are structural, not advisory: registering an executor for any
capability other than ``settings.set_single`` raises; a plan whose
capability is not ``settings.set_single`` or whose risk is not L3
(including every L4/L5 plan) is refused at enqueue and again in the
worker. No other capability executes in this phase.

Execution record: the live record is distinct from the shadow record
the approval runtime creates at park/decide. Shadow keeps the plan's
idempotency key; the live record (and the key handed to Team B's
executor) is ``<plan key>:exec`` -- stable across retries of the same
approved intent, never colliding with the shadow record, and unique
per tenant in the DB store. Lifecycle PREPARED -> APPROVED ->
SUBMITTED -> CONFIRMED | FAILED | UNKNOWN is the existing
``execution.py`` state machine; this module drives it, it does not
redefine it.

UNKNOWN: a timeout (or any executor exception that does not *prove*
the effect did not land) after submit marks the record UNKNOWN, never
FAILED. While UNKNOWN nobody re-executes: the next job claim probes
(Team B's ``probe``) through the kernel resolution machine
(``unknown.resolve``); only a conclusive not-found marks FAILED /
verified-not-applied, and only a found probe marks CONFIRMED. The
domain call runs in a savepoint when the session supports it, so a
failed call cannot commit a partial settings write alongside the
UNKNOWN record.

Concurrency: before submit the kernel asks the executor for the
current data_version (for settings, the history head the plan's
``expected_history_id``/``data_version`` was prepared against). A
mismatch refuses before submit (record FAILED, verified not applied,
reason ``data_version_mismatch``) -- the merchant re-prepares and
re-approves; the executor's own OCC check inside ``execute`` is the
second lock, and a proven OCC rejection raises
:class:`CapabilityExecutorNotApplied`.

Task wiring: approve exits WAITING_APPROVAL -> QUEUED (Phase 7) and,
only through the gate above, enqueues the task job. The worker claim
advances QUEUED -> RUNNING -> EXECUTING, then VERIFYING ->
COMPLETED | PARTIALLY_COMPLETED | FAILED via ``advance_task``; an
UNKNOWN outcome parks the task in VERIFYING with the step unconfirmed
and re-queues a probe job (bounded by the probe spec; escalated
UNKNOWN stops re-queueing and waits for ops/the merchant).

Deterministic kernel: no LLM, no templates/regex/canned answers, no
model change. Identity is server-injected (plan/request rows); nothing
here is built from model output. Caller owns the transaction; the
executor Team B registers must use the session it is handed and must
never commit -- record, task, audit and domain write commit or roll
back together.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Protocol

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .approval import ApprovalStatus
from .approval_runtime import ApprovalRequest, ApprovalShadowRuntime, RuntimeAuditRecord
from .contract import CapabilityContract, RiskLevel
from .execution import ExecutionRecord, ExecutionStatus
from .plan import Plan, PlanStatus
from .unknown import ProbeOutcome

logger = logging.getLogger(__name__)

#: The only capability this phase may execute. Everything else refuses.
SETTINGS_CAPABILITY = "settings.set_single"


class ExecutorMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # would-execute audit only; queues and executes nothing
    ON = "on"  # queues iff the full designed gate passes (see module docs)


def executor_mode(raw: str | None = None, *, kill_switch: bool | None = None) -> ExecutorMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``.
    """
    return ExecutorMode(resolve_mode("ai_v2_settings_executor", raw, kill_switch=kill_switch))


#: Refusal codes that mean "not now", never "failed": a flag flip or
#: kill switch after enqueue parks the task QUEUED (approval TTL still
#: bounds it) instead of false-failing it. No effect was submitted.
DEFERRED_REFUSAL_CODES = frozenset(
    {
        "executor_off",
        "executor_shadow",
        "settings_execute_off",
        "settings_execute_shadow",
        "executor_not_registered",
    }
)


def settings_execute_mode_value(raw: str | None = None) -> str:
    """The handler flag (``AI_V2_SETTINGS_EXECUTE``), kill switch included.

    Read through the v2_flags registry so this module needs no import
    of the handler module (no cycle); values are off|shadow|on.
    """
    return resolve_mode("ai_v2_settings_execute", raw)


class ExecutorRefused(ValueError):
    """Execution refused before (or proven without) an effect.

    ``code`` is the stable machine-readable reason recorded in audit
    reasons and surfaced on the task; nothing was executed.
    """

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class ExecutorDeferred(ExecutorRefused):
    """Gate closed (flag flip / kill switch): defer, never false-fail.

    Also a ``StepOutcomeDeferred`` for the task engine (mixed in at
    raise time via :func:`_deferred`), so advance_task parks the task
    QUEUED/VERIFYING instead of FAILED.
    """


def _deferred(code: str) -> Exception:
    from app.modules.ai.tasks.service import StepOutcomeDeferred

    class _Deferred(StepOutcomeDeferred, ExecutorDeferred):
        pass

    exc = _Deferred(code)
    exc.code = code
    return exc


class CapabilityExecutorTimeout(Exception):
    """Team B signal: the domain call timed out; outcome unproven.

    The kernel marks the record UNKNOWN and probes before any retry.
    Raising this never means FAILED.
    """


class CapabilityExecutorNotApplied(Exception):
    """Team B signal: the effect provably did not land (e.g. the domain
    OCC check rejected ``expected_history_id`` before writing).

    Only raise this when non-application is proven; anything ambiguous
    must raise :class:`CapabilityExecutorTimeout` (or any other
    exception, which the kernel also treats as UNKNOWN).
    """

    def __init__(self, code: str = "executor_not_applied") -> None:
        self.code = code
        super().__init__(code)


# ---------------------------------------------------------------------------
# Team B interface: the settings capability executor plug.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExecutionContext:
    """Everything the domain executor may use, server-injected.

    ``session`` is the caller's transaction: use it, never commit it.
    ``idempotency_key`` is the live kernel key for this approved
    intent; the domain write must be safe to replay under it.
    ``expected_data_version`` is the plan's data_version (settings:
    the history head at prepare time). Operand values live on
    ``plan.changes`` -- the exact approved operands, never a summary.
    """

    session: Any
    tenant_id: str
    workspace_id: str
    task_id: str
    step_id: str
    plan: Plan
    approval_id: str
    execution_record_id: str
    idempotency_key: str
    expected_data_version: str
    actor_user_id: str | None = None
    # The kernel's clock for this execution. The domain executor must
    # judge plan expiry against the same instant the kernel claimed
    # with, never a second wall-clock read.
    now: datetime | None = None


@dataclass(frozen=True)
class ConcurrencyCheck:
    """Pre-submit data_version verdict from the capability.

    ``ok=False`` refuses before submit. When ``current_data_version``
    is given the kernel also compares it to the plan's data_version
    itself, so an executor cannot wave through a drift it reported.
    """

    ok: bool
    current_data_version: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class CapabilityExecutionResult:
    """Domain result. ``output`` is stored on the task step; it must be
    JSON-serialisable and carry ids/hashes, not operand dumps."""

    output: dict[str, Any] = field(default_factory=dict)


class CapabilityExecutor(Protocol):
    """What Team B implements for ``settings.set_single`` -- and only it.

    - ``check_concurrency``: read the current data_version (settings
      history head) and compare with ``ctx.expected_data_version``.
      Read-only; runs before submit.
    - ``execute``: perform the one approved settings write through the
      approved domain service on ``ctx.session`` (never commit, never
      free SQL), honouring ``ctx.idempotency_key``. Raise
      :class:`CapabilityExecutorNotApplied` only when non-application
      is proven (OCC rejection); raise
      :class:`CapabilityExecutorTimeout` when the outcome is unproven.
    - ``verify``: read-back after execute. FOUND = the stored setting
      matches the plan's approved after-value; NOT_FOUND / INCONCLUSIVE
      send the record to UNKNOWN probing, never to a guessed verdict.
    - ``probe``: UNKNOWN resolution lookup (by idempotency key /
      history entry). FOUND / NOT_FOUND (conclusive for settings, per
      the contract probe) / INCONCLUSIVE.
    """

    capability: str

    async def check_concurrency(self, ctx: ExecutionContext) -> ConcurrencyCheck: ...
    async def execute(self, ctx: ExecutionContext) -> CapabilityExecutionResult: ...
    async def verify(self, ctx: ExecutionContext) -> ProbeOutcome: ...
    async def probe(self, ctx: ExecutionContext) -> ProbeOutcome: ...


class CapabilityExecutorRegistry:
    """Registered capability executors. Settings-only, fail-closed.

    Registration validates against the capability contract registry:
    the capability must be ``settings.set_single``, its contract must
    exist and be L3, and duplicates refuse. There is no way to
    register an L4/L5 or non-settings executor in this phase.
    """

    def __init__(self, contracts: Any | None = None) -> None:
        self._contracts = contracts  # CapabilityRegistry; seed default lazily
        self._executors: dict[str, CapabilityExecutor] = {}

    def _contract(self, capability: str) -> CapabilityContract | None:
        if self._contracts is None:
            from .seed import build_default_registry

            self._contracts = build_default_registry()
        return self._contracts.find(capability)

    def register(self, executor: CapabilityExecutor) -> CapabilityExecutor:
        capability = getattr(executor, "capability", None)
        if capability != SETTINGS_CAPABILITY:
            raise ExecutorRefused(
                "capability_not_settings",
                f"executor core executes {SETTINGS_CAPABILITY} only, not {capability!r}",
            )
        contract = self._contract(capability)
        if contract is None:
            raise ExecutorRefused("capability_unknown", f"no contract for {capability!r}")
        if contract.risk is not RiskLevel.L3_INTERNAL_WRITE:
            raise ExecutorRefused(
                "risk_not_l3", f"{capability} is {contract.risk.name}, executor core is L3 only"
            )
        if capability in self._executors:
            raise ExecutorRefused(
                "executor_duplicate", f"executor already registered: {capability}"
            )
        self._executors[capability] = executor
        return executor

    def get(self, capability: str) -> CapabilityExecutor | None:
        if capability != SETTINGS_CAPABILITY:
            return None
        return self._executors.get(capability)

    def contract(self, capability: str) -> CapabilityContract | None:
        return self._contract(capability)


#: Process-wide registry Team B registers into at startup. Empty by
#: default: flag ``on`` with no registered executor queues nothing.
_default_registry = CapabilityExecutorRegistry()


def default_executor_registry() -> CapabilityExecutorRegistry:
    return _default_registry


def register_capability_executor(executor: CapabilityExecutor) -> CapabilityExecutor:
    """Startup registration point for Team B's settings executor."""
    return _default_registry.register(executor)


def live_idempotency_key(plan: Plan) -> str:
    """Live-effect key, distinct from the shadow record's plan key."""
    return f"{plan.idempotency_key}:exec"


# ---------------------------------------------------------------------------
# Audit (hashes + reason codes only, same transaction as the effect)
# ---------------------------------------------------------------------------

AuditHook = Callable[[RuntimeAuditRecord], Awaitable[None]]


async def _audit(
    hook: AuditHook | None,
    *,
    event: str,
    plan: Plan,
    request: ApprovalRequest | None = None,
    approval_id: str | None = None,
    reasons: tuple[str, ...] = (),
    executed: bool = False,
) -> None:
    record = RuntimeAuditRecord(
        event=event,
        tenant_id=plan.tenant_id,
        user_id=request.decided_by_user_id if request else None,
        workspace_id=plan.workspace_id,
        capability=plan.capability,
        plan_id=plan.plan_id,
        changes_hash=plan.changes_hash,
        request_id=request.request_id if request else None,
        approval_id=approval_id or (request.approval_id if request else None),
        reasons=reasons,
        executed=executed,
    )
    if hook is not None:
        await hook(record)  # fail-closed: audit failure propagates
    else:
        logger.info(
            "ai.kernel.executor event=%s capability=%s tenant=%s plan=%s reasons=%s executed=%s",
            event,
            plan.capability,
            plan.tenant_id,
            plan.plan_id,
            ",".join(reasons) or "-",
            executed,
        )


def _runtime_audit_hook(runtime: ApprovalShadowRuntime) -> AuditHook | None:
    return runtime.async_audit_hook


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------


def _gate_reason(
    mode: ExecutorMode,
    plan: Plan,
    registry: CapabilityExecutorRegistry,
    *,
    execute_mode: str | None = None,
) -> str | None:
    """None iff the designed gate passes; else the refusal reason code.

    Approval liveness is checked separately (it needs the stores);
    this is the pure part: BOTH settings flags, kill switch,
    capability, risk, contract, registered executor.
    ``execute_mode`` is the handler flag value; None resolves it fresh
    from settings (kill switch included), tests pass it explicitly.
    """
    if mode is ExecutorMode.OFF or kill_switch_engaged():
        return "executor_off"
    if mode is ExecutorMode.SHADOW:
        return "executor_shadow"
    handler_mode = execute_mode if execute_mode is not None else settings_execute_mode_value()
    if handler_mode == "off":
        return "settings_execute_off"
    if handler_mode == "shadow":
        return "settings_execute_shadow"
    if handler_mode != "on":
        return "settings_execute_off"
    if plan.capability != SETTINGS_CAPABILITY:
        return "capability_not_settings"
    if plan.risk is not RiskLevel.L3_INTERNAL_WRITE:
        return "risk_not_l3"
    contract = registry.contract(plan.capability)
    if contract is None or contract.risk is not RiskLevel.L3_INTERNAL_WRITE:
        return "risk_not_l3"
    if registry.get(plan.capability) is None:
        return "executor_not_registered"
    return None


async def _live_approval_reason(
    runtime: ApprovalShadowRuntime,
    plan: Plan,
    approval_id: str | None,
    *,
    now: datetime,
    request: ApprovalRequest | None = None,
) -> str | None:
    """None iff a live approval covers this exact plan/hash right now.

    Hash binding at the execute boundary: plan content hash (validated
    by Plan itself), request hash, and approval hash must all agree,
    and tenant/workspace/task/capability/risk must match across plan,
    request and approval -- operands come only from the stored plan.
    """
    if not approval_id:
        return "approval_missing"
    if plan.status is not PlanStatus.APPROVED:
        return "plan_not_approved"
    if plan.is_expired(now):
        return "approval_expired"
    if request is not None:
        from .approval_runtime import ApprovalRequestStatus

        if (
            request.plan_id != plan.plan_id
            or request.changes_hash != plan.changes_hash
            or request.tenant_id != plan.tenant_id
            or request.workspace_id != plan.workspace_id
            or request.task_id != plan.task_id
            or request.capability != plan.capability
            or request.risk is not plan.risk
            or request.approval_id != approval_id
        ):
            return "approval_hash_mismatch"
        if request.status is not ApprovalRequestStatus.APPROVED:
            return f"approval_{request.status.value}"
    approval = await runtime.approvals.get(plan.tenant_id, approval_id)
    if approval is None:
        return "approval_missing"
    if (
        approval.plan_id != plan.plan_id
        or approval.changes_hash != plan.changes_hash
        or approval.tenant_id != plan.tenant_id
        or approval.task_id != plan.task_id
    ):
        return "approval_hash_mismatch"
    if approval.status is not ApprovalStatus.APPROVED:
        return f"approval_{approval.status.value}"
    if approval.expires_at <= now:
        return "approval_expired"
    return None


# ---------------------------------------------------------------------------
# Approve -> enqueue (only through the gate)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EnqueueOutcome:
    queued: bool
    reason: str  # "queued" or the refusal reason code
    execution_record_id: str | None = None
    job_id: str | None = None


#: (session, tenant_id, task_id) -> job_id. Injected in tests; the
#: default creates the JobRunner job for the task's lane and links it.
JobCreator = Callable[[Any, str, str], Awaitable[str]]


async def _create_task_job(session: Any, tenant_id: str, task_id: str) -> str:
    from app.modules.ai.tasks.service import JOB_KIND_BY_LANE, AssistantTaskService
    from app.modules.ai.tasks.states import TaskLane
    from app.modules.platform.services.jobs import JobService

    tenant_uuid = uuid.UUID(tenant_id)
    task = await AssistantTaskService.get_task(session, tenant_uuid, uuid.UUID(task_id))
    job = await JobService.create(
        session,
        tenant_uuid,
        kind=JOB_KIND_BY_LANE[TaskLane(task.lane)],
        actor_user_id=task.actor_user_id,
        correlation_id=str(task.id),
    )
    task.job_id = job.id
    await session.flush()
    return str(job.id)


async def maybe_enqueue_execution(
    session: Any,
    runtime: ApprovalShadowRuntime,
    *,
    request: ApprovalRequest,
    plan: Plan,
    registry: CapabilityExecutorRegistry | None = None,
    mode: ExecutorMode | None = None,
    execute_mode: str | None = None,
    job_creator: JobCreator | None = None,
    audit_hook: AuditHook | None = None,
    now: datetime | None = None,
) -> EnqueueOutcome:
    """Queue task execution for a just-approved plan, gate permitting.

    Called by the decide surface in the decide transaction, only on
    the deciding approve transition (never on replay: a shadow-era
    approval does not become executable by flipping the flag and
    replaying the decision). Off = no audit, no record, no job (zero
    behaviour change). Shadow = would-execute audit, no job. On +
    gate = live execution record PREPARED -> APPROVED and one task
    job, atomically with the decision; a replayed enqueue finds the
    record already APPROVED-or-beyond and queues no second job.
    """
    registry = registry or default_executor_registry()
    mode = mode if mode is not None else executor_mode()
    now = now or datetime.now(UTC)
    hook = audit_hook if audit_hook is not None else _runtime_audit_hook(runtime)

    reason = _gate_reason(mode, plan, registry, execute_mode=execute_mode)
    if reason == "executor_off":
        return EnqueueOutcome(queued=False, reason=reason)
    if reason is None:
        reason = await _live_approval_reason(
            runtime, plan, request.approval_id, now=now, request=request
        )
    if reason is not None:
        await _audit(
            hook,
            event="execution_refused",
            plan=plan,
            request=request,
            reasons=(reason,),
        )
        return EnqueueOutcome(queued=False, reason=reason)

    record = await runtime.executions.create(
        plan, shadow=False, idempotency_key=live_idempotency_key(plan)
    )
    if record.status is not ExecutionStatus.PREPARED:
        # Already queued/executing/terminal for this approved intent:
        # idempotent replay queues no duplicate job or effect.
        return EnqueueOutcome(
            queued=False, reason="already_queued", execution_record_id=record.record_id
        )
    record = await runtime.executions.mark_approved(
        plan.tenant_id, record.record_id, request.approval_id or "", now=now
    )
    job_id = await (job_creator or _create_task_job)(session, plan.tenant_id, plan.task_id)
    await _audit(
        hook,
        event="execution_queued",
        plan=plan,
        request=request,
        reasons=(f"execution_record:{record.record_id}",),
    )
    return EnqueueOutcome(
        queued=True, reason="queued", execution_record_id=record.record_id, job_id=job_id
    )


# ---------------------------------------------------------------------------
# Worker execution: submit -> verify, UNKNOWN -> probe (never re-execute)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _savepoint(session: Any):
    """Domain-call savepoint when the session supports it.

    A failed domain call rolls back to here, so a partial settings
    write can never commit alongside the UNKNOWN/FAILED record.
    """
    begin_nested = getattr(session, "begin_nested", None)
    if callable(begin_nested):
        async with begin_nested():
            yield
    else:
        yield


def _context(
    session: Any,
    plan: Plan,
    record: ExecutionRecord,
    request: ApprovalRequest | None,
    *,
    now: datetime | None = None,
) -> ExecutionContext:
    return ExecutionContext(
        session=session,
        tenant_id=plan.tenant_id,
        workspace_id=plan.workspace_id,
        task_id=plan.task_id,
        step_id=plan.step_id,
        plan=plan,
        approval_id=record.approval_id or (request.approval_id if request else "") or "",
        execution_record_id=record.record_id,
        idempotency_key=record.idempotency_key,
        expected_data_version=plan.data_version,
        actor_user_id=request.decided_by_user_id if request else None,
        now=now,
    )


async def _probe_unknown(
    session: Any,
    runtime: ApprovalShadowRuntime,
    *,
    plan: Plan,
    record: ExecutionRecord,
    request: ApprovalRequest | None,
    executor: CapabilityExecutor,
    contract: CapabilityContract,
    hook: AuditHook | None,
    now: datetime,
) -> dict[str, Any]:
    """One UNKNOWN probe step. Verify-before-retry, always: this is
    the only path an UNKNOWN (or crashed-SUBMITTED) record may take,
    and it never calls ``execute``."""
    from app.modules.ai.tasks.service import StepOutcomeUnknown

    if record.status is ExecutionStatus.SUBMITTED:
        # Crash after submit, before outcome: unproven, so UNKNOWN.
        record = await runtime.executions.mark_timeout_unknown(
            plan.tenant_id, record.record_id, now=now
        )
        await _audit(
            hook,
            event="execution_unknown",
            plan=plan,
            request=request,
            reasons=("submitted_outcome_unproven",),
        )
    ctx = _context(session, plan, record, request, now=now)
    try:
        outcome = await executor.probe(ctx)
    except Exception:  # noqa: BLE001 -- a failing probe is inconclusive, never a verdict
        logger.exception("ai.kernel.executor probe_failed plan=%s", plan.plan_id)
        outcome = ProbeOutcome.INCONCLUSIVE
    elapsed = max(0, int((now - record.updated_at).total_seconds()))
    updated = await runtime.executions.apply_probe(
        plan.tenant_id,
        record.record_id,
        contract.probe,
        outcome,
        elapsed_seconds=elapsed,
        now=now,
    )
    await _audit(
        hook,
        event="execution_probe",
        plan=plan,
        request=request,
        reasons=(outcome.value, updated.status.value),
        executed=updated.status is ExecutionStatus.CONFIRMED,
    )
    if updated.status is ExecutionStatus.CONFIRMED:
        return {
            "execution_record_id": updated.record_id,
            "capability": plan.capability,
            "verified": True,
            "probe_resolved": True,
            "idempotent_replay": True,
        }
    if updated.status is ExecutionStatus.FAILED:
        # Conclusive not-found: proven not applied. A fresh attempt is
        # a new plan + approval, never an automatic retry here.
        raise ExecutorRefused("probe_not_applied", "probe proved the effect did not land")
    raise StepOutcomeUnknown(
        record_id=updated.record_id,
        retry_probe=not updated.escalated and updated.probe_attempts < contract.probe.max_attempts,
    )


async def execute_approved_plan(
    session: Any,
    runtime: ApprovalShadowRuntime,
    *,
    tenant_id: str,
    plan_id: str,
    registry: CapabilityExecutorRegistry | None = None,
    mode: ExecutorMode | None = None,
    execute_mode: str | None = None,
    audit_hook: AuditHook | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute (or probe/replay) one approved settings plan.

    Returns the verified step output. Raises ``ExecutorRefused`` for
    gate/concurrency/proven-not-applied refusals (task FAILED /
    PARTIALLY_COMPLETED) and ``StepOutcomeUnknown`` while the outcome
    is unproven (task stays VERIFYING, probe re-queued). The gate is
    re-checked here, in the worker, immediately before submit -- a
    flag flip or kill switch after enqueue stops the effect.
    """
    from app.modules.ai.tasks.service import StepOutcomeUnknown

    registry = registry or default_executor_registry()
    mode = mode if mode is not None else executor_mode()
    now = now or datetime.now(UTC)
    hook = audit_hook if audit_hook is not None else _runtime_audit_hook(runtime)

    plan = await runtime.plans.get(tenant_id, plan_id)
    if plan is None:
        raise ExecutorRefused("plan_not_found", "plan not found for tenant")
    if plan.tenant_id != tenant_id:
        raise ExecutorRefused("plan_not_found", "plan not found for tenant")
    request = await runtime.requests.for_plan(tenant_id, plan_id)

    # Claim-time re-check of BOTH flags + kill switch: a queued job
    # that outlives a flip defers (task parks QUEUED), never executes
    # and never false-fails.
    reason = _gate_reason(mode, plan, registry, execute_mode=execute_mode)
    if reason is not None:
        await _audit(hook, event="execution_refused", plan=plan, request=request, reasons=(reason,))
        if reason in DEFERRED_REFUSAL_CODES:
            raise _deferred(reason)
        raise ExecutorRefused(reason)
    executor = registry.get(plan.capability)
    contract = registry.contract(plan.capability)
    assert executor is not None and contract is not None  # gate proved both

    record = await runtime.executions.get_by_idempotency_key(tenant_id, live_idempotency_key(plan))
    if record is not None and record.status is ExecutionStatus.CONFIRMED:
        # Idempotent replay: the effect is verified; never re-execute.
        return {
            "execution_record_id": record.record_id,
            "capability": plan.capability,
            "verified": True,
            "idempotent_replay": True,
        }
    if record is not None and record.status is ExecutionStatus.FAILED:
        raise ExecutorRefused(
            record.failure_reason or "execution_failed",
            "execution already failed; a fresh attempt needs a new plan and approval",
        )
    if record is not None and record.status in (
        ExecutionStatus.UNKNOWN,
        ExecutionStatus.SUBMITTED,
    ):
        return await _probe_unknown(
            session,
            runtime,
            plan=plan,
            record=record,
            request=request,
            executor=executor,
            contract=contract,
            hook=hook,
            now=now,
        )

    approval_id = request.approval_id if request else None
    reason = await _live_approval_reason(runtime, plan, approval_id, now=now, request=request)
    if reason is not None:
        await _audit(hook, event="execution_refused", plan=plan, request=request, reasons=(reason,))
        raise ExecutorRefused(reason)
    if record is None:
        # No live record = this approval was never queued through the
        # enqueue gate (e.g. a shadow-era approval, or a stray job
        # after a flag flip). The worker NEVER creates the live record
        # itself: shadow approvals cannot become executable
        # retroactively.
        await _audit(
            hook,
            event="execution_refused",
            plan=plan,
            request=request,
            reasons=("execution_not_queued",),
        )
        raise ExecutorRefused(
            "execution_not_queued", "no live execution record; approval was never queued"
        )
    if record.shadow:
        raise ExecutorRefused("shadow_record", "shadow record executes nothing")
    if record.status is ExecutionStatus.PREPARED:
        # Enqueue creates then approves in one transaction; a PREPARED
        # live record means that transaction did not complete -- defer
        # rather than submit on a half-queued intent.
        raise _deferred("execution_not_queued")

    ctx = _context(session, plan, record, request, now=now)
    # Concurrency / data_version hook, before submit: drift since
    # prepare refuses with proof of non-application.
    try:
        check = await executor.check_concurrency(ctx)
    except Exception as exc:  # noqa: BLE001 -- cannot prove freshness: refuse, never guess
        logger.exception("ai.kernel.executor concurrency_check_failed plan=%s", plan.plan_id)
        check = ConcurrencyCheck(ok=False, reason="concurrency_check_failed")
        _ = exc
    drift = (
        check.current_data_version is not None and check.current_data_version != plan.data_version
    )
    if not check.ok and check.reason in (
        "concurrency_check_failed",
        "settings_execute_off",
        "settings_execute_shadow",
    ):
        # Could not prove freshness / gate closed: defer, never
        # false-fail a plan that may still be perfectly valid.
        await _audit(
            hook, event="execution_refused", plan=plan, request=request, reasons=(check.reason,)
        )
        raise _deferred(check.reason)
    if not check.ok or drift:
        reason = "data_version_mismatch" if drift else (check.reason or "data_version_mismatch")
        await runtime.executions.mark_failed_before_submit(
            tenant_id, record.record_id, reason, now=now
        )
        await _audit(hook, event="execution_failed", plan=plan, request=request, reasons=(reason,))
        raise ExecutorRefused(reason, "data changed since prepare; re-prepare and re-approve")

    # Pre-submit re-check (second lock, immediately before submit):
    # kill switch is always read fresh; flag values are re-resolved
    # unless the caller pinned them explicitly (tests). A flip stops
    # the effect and defers -- record stays APPROVED, task parks
    # QUEUED, nothing false-fails.
    fresh_reason = _gate_reason(
        mode,
        plan,
        registry,
        execute_mode=execute_mode if execute_mode is not None else settings_execute_mode_value(),
    )
    if kill_switch_engaged() or fresh_reason is not None:
        reason = fresh_reason or "executor_off"
        await _audit(
            hook,
            event="execution_refused",
            plan=plan,
            request=request,
            reasons=(reason,),
        )
        if reason in DEFERRED_REFUSAL_CODES:
            raise _deferred(reason)
        raise ExecutorRefused(reason)

    record = await runtime.executions.mark_submitted(tenant_id, record.record_id, now=now)
    await _audit(hook, event="execution_submitted", plan=plan, request=request)
    ctx = _context(session, plan, record, request, now=now)
    try:
        async with _savepoint(session):
            result = await executor.execute(ctx)
    except ExecutorRefused as exc:
        # Domain executor refused before writing (proven no effect).
        # Deferred codes (flag flip mid-claim) park without failing
        # the record; anything else is a proven not-applied failure.
        if exc.code in DEFERRED_REFUSAL_CODES:
            # Record stays SUBMITTED: the next claim probes it
            # (verify-before-retry), it never re-executes.
            raise _deferred(exc.code) from exc
        await runtime.executions.mark_failed_not_applied(
            tenant_id, record.record_id, exc.code, now=now
        )
        await _audit(
            hook, event="execution_failed", plan=plan, request=request, reasons=(exc.code,)
        )
        raise
    except CapabilityExecutorNotApplied as exc:
        updated = await runtime.executions.mark_failed_not_applied(
            tenant_id, record.record_id, exc.code, now=now
        )
        await _audit(
            hook,
            event="execution_failed",
            plan=plan,
            request=request,
            reasons=(exc.code,),
        )
        _ = updated
        raise ExecutorRefused(exc.code, "executor proved the effect did not land") from exc
    except Exception as exc:  # noqa: BLE001 -- timeout or ambiguous: UNKNOWN, probe, never retry
        await runtime.executions.mark_timeout_unknown(tenant_id, record.record_id, now=now)
        await _audit(
            hook,
            event="execution_unknown",
            plan=plan,
            request=request,
            reasons=(type(exc).__name__.lower(),),
        )
        raise StepOutcomeUnknown(record_id=record.record_id, retry_probe=True) from exc

    # Read-back verification before any success claim.
    try:
        verdict = await executor.verify(ctx)
    except Exception:  # noqa: BLE001 -- unproven verification is UNKNOWN, not success
        logger.exception("ai.kernel.executor verify_failed plan=%s", plan.plan_id)
        verdict = ProbeOutcome.INCONCLUSIVE
    if verdict is not ProbeOutcome.FOUND:
        await runtime.executions.mark_timeout_unknown(tenant_id, record.record_id, now=now)
        await _audit(
            hook,
            event="execution_unknown",
            plan=plan,
            request=request,
            reasons=(f"verify_{verdict.value}",),
        )
        raise StepOutcomeUnknown(record_id=record.record_id, retry_probe=True)

    record = await runtime.executions.mark_confirmed(tenant_id, record.record_id, now=now)
    await _audit(hook, event="execution_confirmed", plan=plan, request=request, executed=True)
    return {
        "execution_record_id": record.record_id,
        "capability": plan.capability,
        "verified": True,
        "idempotent_replay": False,
        **result.output,
    }


async def verify_approved_plan(
    session: Any,
    runtime: ApprovalShadowRuntime,
    *,
    tenant_id: str,
    plan_id: str,
    registry: CapabilityExecutorRegistry | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Task VERIFYING phase: the record must be CONFIRMED and a fresh
    read-back must still find the approved effect. Anything else
    raises, so the task lands PARTIALLY_COMPLETED/FAILED, never a
    false COMPLETED."""
    registry = registry or default_executor_registry()
    plan = await runtime.plans.get(tenant_id, plan_id)
    if plan is None:
        raise ExecutorRefused("plan_not_found", "plan not found for tenant")
    if plan.capability != SETTINGS_CAPABILITY or plan.risk is not RiskLevel.L3_INTERNAL_WRITE:
        raise ExecutorRefused("capability_not_settings")
    record = await runtime.executions.get_by_idempotency_key(tenant_id, live_idempotency_key(plan))
    if record is None or record.status is not ExecutionStatus.CONFIRMED:
        raise ExecutorRefused("execution_not_confirmed")
    executor = registry.get(plan.capability)
    if executor is None:
        raise ExecutorRefused("executor_not_registered")
    request = await runtime.requests.for_plan(tenant_id, plan_id)
    verdict = await executor.verify(_context(session, plan, record, request, now=now))
    if verdict is not ProbeOutcome.FOUND:
        raise ExecutorRefused(f"verify_{verdict.value}")
    return {"execution_record_id": record.record_id, "verified": True}


# ---------------------------------------------------------------------------
# Task step / verifier adapters (advance_task plugs)
# ---------------------------------------------------------------------------


def make_step_executor(
    runtime: ApprovalShadowRuntime,
    *,
    registry: CapabilityExecutorRegistry | None = None,
    mode: ExecutorMode | None = None,
    execute_mode: str | None = None,
    now: datetime | None = None,
) -> Callable[[Any, Any, Any], Awaitable[dict[str, Any]]]:
    """``AssistantTaskService.advance_task`` step executor.

    The plan is the task's linked plan; a step naming another
    capability (or a task with no linked plan) refuses -- this worker
    executes the approved settings plan and nothing else.
    """

    async def _step(session: Any, task: Any, step: Any) -> dict[str, Any]:
        if step.capability not in (None, SETTINGS_CAPABILITY):
            raise ExecutorRefused("capability_not_settings")
        if not task.plan_id:
            raise ExecutorRefused("plan_not_linked", "task carries no approved plan")
        return await execute_approved_plan(
            session,
            runtime,
            tenant_id=str(task.tenant_id),
            plan_id=str(task.plan_id),
            registry=registry,
            mode=mode,
            execute_mode=execute_mode,
            now=now,
        )

    return _step


def make_task_verifier(
    runtime: ApprovalShadowRuntime,
    *,
    registry: CapabilityExecutorRegistry | None = None,
    now: datetime | None = None,
) -> Callable[[Any, Any, Any], Awaitable[dict[str, Any]]]:
    async def _verify(session: Any, task: Any, steps: Any) -> dict[str, Any]:
        if not task.plan_id:
            raise ExecutorRefused("plan_not_linked", "task carries no approved plan")
        return await verify_approved_plan(
            session,
            runtime,
            tenant_id=str(task.tenant_id),
            plan_id=str(task.plan_id),
            registry=registry,
            now=now,
        )

    return _verify
