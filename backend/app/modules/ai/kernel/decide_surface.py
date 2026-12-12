"""Plan-approval decide surface (FIHRIST v2 Phase 7, Team A).

The merchant-facing half of the Phase-4/6 approval runtime: list the
pending plan approvals, render one card (the immutable plan's real
operands), and record approve/reject -- plus the task wiring that parks
an assistant task in WAITING_APPROVAL when its plan is parked and
releases it on decide/expire. The HTTP router
(``routers/plan_approvals.py``) and the expiry worker
(``workers/plan_approval_expiry.py``) are thin edges over this module;
the lifecycle itself stays in ``approval_runtime`` (one truth, no
parallel approval state here).

Behind ``AI_V2_DECIDE_SURFACE`` (``Settings.ai_v2_decide_surface``),
default **off**, composing with ``AI_V2_APPROVAL_RUNTIME``: BOTH must
be ``shadow`` before anything is listed, decided, parked or expired.
Off (or the global kill switch) = the routes answer 404, the worker is
not registered, and every function here refuses/no-ops before touching
a store. ``on`` raises for THIS flag: execution is a separate gate,
``AI_V2_SETTINGS_EXECUTOR`` (Phase 8, ``executor_core``). With that
flag off (default) an approval covers a shadow record only and the
approved task queues without a job, exactly as Phase 7; with it
``shadow`` approve records a would-execute audit event and queues
nothing; only with it ``on`` AND the full executor gate (L3
``settings.set_single``, live approval, registered executor) does
approve queue one task-execution job. ``executed`` stays False on
every decide payload: queuing is not executing.

Identity is server-injected: tenant/user/permissions come from the
authenticated request context, workspace from the stored request row
(never the client), capability permission from the capability registry
(unknown capability fails closed -- hidden from lists, undecidable).
The decision is hash-bound: the client echoes the ``changes_hash`` the
card rendered and the runtime refuses any mismatch. L4 approve needs
``screen_confirmed`` (never voice-only); this surface is the screen.
Expiry is enforced at decide time by the runtime (an expired decide
expires the request and refuses) and by the expiry sweep; list/get
report ``is_expired``/``decidable`` honestly instead of presenting a
lapsed card as decidable. Decide is idempotent: replaying the same
decision by the same approver returns the stored approval and the
already-exited task; a conflicting decision raises.

Audit: the runtime's DB audit hook (Phase 6) records
parked/approved/rejected/expired in the caller's transaction, and the
task service emits its waiting/decided events in the same transaction.
Caller owns commit/rollback, as everywhere in the kernel.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from functools import lru_cache
from typing import Any

from app.core.v2_flags import kill_switch_engaged, resolve_mode

from .approval import PlanApproval
from .approval_runtime import (
    ApprovalRequest,
    ApprovalRequestStatus,
    ApprovalShadowRuntime,
    build_db_approval_runtime,
)
from .plan import Plan
from .policy import CallerContext

logger = logging.getLogger(__name__)


class DecideSurfaceMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # surface live over shadow records; executes nothing


def decide_surface_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> DecideSurfaceMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Resolution (allowed values, OFF default, global kill switch) is
    single-sourced in ``app.core.v2_flags``. Only ``off`` | ``shadow``
    exist; ``on`` raises -- no execute mode to turn on.
    """
    return DecideSurfaceMode(resolve_mode("ai_v2_decide_surface", raw, kill_switch=kill_switch))


class DecideSurfaceError(ValueError):
    """Surface refused; nothing was changed. ``code`` is the stable
    machine-readable reason the router maps to an HTTP status."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


@lru_cache(maxsize=1)
def _registry() -> Any:
    from .seed import build_default_registry

    return build_default_registry()


def capability_permission(capability: str) -> str | None:
    """Capability -> permission the approver must hold, from the one
    registry. Unknown capability returns None and fails closed."""
    contract = _registry().find(capability)
    return contract.permission if contract is not None else None


def _no_probe(capability: str) -> None:
    """Decide/expire never resolve UNKNOWN; no probe is wired here."""
    return None


@dataclass(frozen=True)
class Decider:
    """Server-injected identity of the human deciding (from auth)."""

    tenant_id: str
    user_id: str
    permissions: frozenset[str]
    role_code: str | None = None
    # Workspace scope resolved for the request, when the client pinned
    # one. None = tenant-wide scope; the plan's own workspace (from the
    # stored row) is then the binding. A pinned workspace that differs
    # from the plan's reads as not-found, never as an oracle.
    workspace_id: str | None = None
    # Branch/location the session is pinned to (grant-validated by the
    # auth layer). None = tenant-wide scope. A pinned decider only
    # sees/decides plans scoped to that branch (Phase 7 C).
    branch_id: str | None = None
    # Tenant trading currency (server-injected) so money operands on
    # the card are labelled with the real currency, never guessed.
    currency: str | None = None

    def holds(self, capability: str) -> bool:
        permission = capability_permission(capability)
        if permission is None:
            return False
        # The tenant owner decides without the code seeded on their role
        # (same rule as the ai:approve gate); everyone else must hold
        # the capability's own permission.
        return permission in self.permissions or self.role_code == "owner"

    def caller_context(self, request: ApprovalRequest) -> CallerContext:
        permissions = set(self.permissions)
        permission = capability_permission(request.capability)
        if permission is not None and self.role_code == "owner":
            permissions.add(permission)
        return CallerContext(
            user_id=self.user_id,
            tenant_id=self.tenant_id,
            workspace_id=request.workspace_id,
            skill="orchestrator",
            permissions=frozenset(permissions),
            branch_id=self.branch_id,
            channel="screen",
        )


def build_runtime(session: Any) -> ApprovalShadowRuntime:
    """DB runtime for this surface; refuses unless BOTH flags shadow.

    The decide flag is checked here (not only in the router) so the
    worker and any future caller get the same gate. The approval
    runtime flag is resolved by the factory; ``off`` there means the
    runtime would no-op, which this surface treats as off too -- a
    decide endpoint that silently records nothing is worse than 404.
    """
    if decide_surface_mode() is not DecideSurfaceMode.SHADOW:
        raise DecideSurfaceError("decide_surface_off", "plan approval surface is off")
    runtime = build_db_approval_runtime(session, capability_permission, _no_probe)
    if runtime.mode.value != "shadow":
        raise DecideSurfaceError("decide_surface_off", "approval runtime is off")
    return runtime


def _require_shadow(runtime: ApprovalShadowRuntime) -> None:
    if runtime.mode.value != "shadow" or kill_switch_engaged():
        raise DecideSurfaceError("decide_surface_off", "plan approval surface is off")


# ---------------------------------------------------------------------------
# Card rendering: request + its immutable plan, operands verbatim.
# ---------------------------------------------------------------------------


def card_out(
    request: ApprovalRequest,
    plan: Plan | None,
    *,
    now: datetime | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    """The approval card payload. ``changes`` are the plan's real
    operands (before/after), never a model summary; ``summary`` is the
    human line and ``changes_hash`` is what decide must echo back."""
    now = now or datetime.now(UTC)
    is_expired = request.expires_at <= now
    return {
        "request_id": request.request_id,
        "status": request.status.value,
        "tenant_id": request.tenant_id,
        "workspace_id": request.workspace_id,
        "task_id": request.task_id,
        "plan_id": request.plan_id,
        "changes_hash": request.changes_hash,
        "capability": request.capability,
        "risk": request.risk.value,
        "approval_kind": request.kind.value,
        "requested_by_user_id": request.requested_by_user_id,
        "channel": request.channel,
        "created_at": request.created_at.isoformat(),
        "expires_at": request.expires_at.isoformat(),
        "is_expired": is_expired,
        "decidable": request.status is ApprovalRequestStatus.PENDING
        and not is_expired
        and plan is not None,
        "approval_id": request.approval_id,
        "decided_by_user_id": request.decided_by_user_id,
        "decided_at": request.decided_at.isoformat() if request.decided_at else None,
        "currency": currency,
        "executed": False,
        "plan": None
        if plan is None
        else {
            "plan_id": plan.plan_id,
            "status": plan.status.value,
            "summary": plan.summary,
            "changes": [change.as_dict() for change in plan.changes],
            "changes_hash": plan.changes_hash,
            "snapshot_hash": plan.snapshot_hash,
            "data_version": plan.data_version,
            "scope": plan.scope,
            "exceptions": list(plan.exceptions),
            "risk": plan.risk.value,
            "reversibility": plan.reversibility.value,
            "capability": plan.capability,
            "capability_version": plan.capability_version,
            "workflow": plan.workflow,
            "workflow_version": plan.workflow_version,
            "step_id": plan.step_id,
            "created_at": plan.created_at.isoformat(),
            "expires_at": plan.expires_at.isoformat(),
            "supersedes_plan_id": plan.supersedes_plan_id,
        },
    }


async def _card(
    runtime: ApprovalShadowRuntime,
    request: ApprovalRequest,
    *,
    now: datetime,
    currency: str | None = None,
) -> dict[str, Any]:
    plan = await runtime.plans.get(request.tenant_id, request.plan_id)
    if plan is None:
        logger.warning(
            "ai.v2.decide_surface plan_missing tenant=%s request=%s plan=%s",
            request.tenant_id,
            request.request_id,
            request.plan_id,
        )
    return card_out(request, plan, now=now, currency=currency)


def _visible(decider: Decider, request: ApprovalRequest) -> bool:
    """Tenant is enforced by the store; here: workspace pin + the
    capability permission. Anything else reads as not-found."""
    if decider.workspace_id is not None and decider.workspace_id != request.workspace_id:
        return False
    return decider.holds(request.capability)


def _branch_visible(decider: Decider, plan: Plan | None) -> bool:
    """Pinned-branch decider vs the plan's stored scope (Phase 7 C).
    Unpinned = tenant-wide; unscoped plan = not branch-scoped."""
    if not decider.branch_id or plan is None:
        return True
    plan_branch = (plan.scope or {}).get("branch_id") or (plan.scope or {}).get("location_id")
    return not plan_branch or str(plan_branch) == str(decider.branch_id)


# ---------------------------------------------------------------------------
# List / get
# ---------------------------------------------------------------------------


async def list_pending(
    runtime: ApprovalShadowRuntime,
    decider: Decider,
    *,
    limit: int = 50,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Pending approvals this decider may decide, soonest expiry first.

    Bounded (``limit`` clamped 1..100, fetched one row deep so
    ``truncated`` tells the truth); permission-filtered after the
    bound, so a truncated page is reported, never silently complete.
    Expired-but-unswept requests stay listed with ``is_expired`` true
    and ``decidable`` false until the sweep/decide expires them.
    """
    _require_shadow(runtime)
    now = now or datetime.now(UTC)
    limit = max(1, min(limit, 100))
    # One row deep past the page (and past the store's own bound
    # semantics): if the store returns a full fetch, more may exist
    # beyond it, so truncated must say so rather than claim complete.
    fetch = limit + 1
    open_requests = await runtime.requests.list_open(decider.tenant_id, limit=fetch)
    pending = [
        request
        for request in open_requests
        if request.status is ApprovalRequestStatus.PENDING and _visible(decider, request)
    ]
    pending.sort(key=lambda request: (request.expires_at, request.request_id))
    truncated = len(pending) > limit or len(open_requests) >= fetch
    items = []
    for request in pending:
        if len(items) >= limit:
            break
        plan = await runtime.plans.get(request.tenant_id, request.plan_id)
        if not _branch_visible(decider, plan):
            continue
        items.append(card_out(request, plan, now=now, currency=decider.currency))
    return {"items": items, "truncated": truncated, "executed": False}


async def get_pending(
    runtime: ApprovalShadowRuntime,
    decider: Decider,
    request_id: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """One card, any status (the decide response re-reads through
    here). Cross-tenant, wrong-workspace and no-permission all return
    None: not-found, never an oracle."""
    _require_shadow(runtime)
    now = now or datetime.now(UTC)
    request = await runtime.requests.get(decider.tenant_id, request_id)
    if request is None or not _visible(decider, request):
        return None
    plan = await runtime.plans.get(request.tenant_id, request.plan_id)
    if not _branch_visible(decider, plan):
        return None
    return card_out(request, plan, now=now, currency=decider.currency)


# ---------------------------------------------------------------------------
# Task WAITING_APPROVAL wiring (enter on park, exit on decide/expire)
# ---------------------------------------------------------------------------

#: (session, tenant_id, task_id, waiting) -> task; injected in tests.
TaskPark = Callable[[Any, uuid.UUID, uuid.UUID, dict[str, Any]], Awaitable[Any]]
#: (session, tenant_id, task_id, outcome, decision) -> task.
TaskExit = Callable[[Any, uuid.UUID, uuid.UUID, str, dict[str, Any]], Awaitable[Any]]


async def _park_task(
    session: Any, tenant_id: uuid.UUID, task_id: uuid.UUID, waiting: dict[str, Any]
) -> Any:
    from app.modules.ai.tasks.service import AssistantTaskService

    return await AssistantTaskService.park_waiting_approval(
        session, tenant_id, task_id, waiting=waiting
    )


async def _exit_task(
    session: Any,
    tenant_id: uuid.UUID,
    task_id: uuid.UUID,
    outcome: str,
    decision: dict[str, Any],
) -> Any:
    from app.modules.ai.tasks.service import AssistantTaskService

    return await AssistantTaskService.exit_waiting_approval(
        session, tenant_id, task_id, outcome=outcome, decision=decision
    )


def _waiting_payload(request: ApprovalRequest) -> dict[str, Any]:
    return {
        "kind": "plan_approval",
        "request_id": request.request_id,
        "plan_id": request.plan_id,
        "changes_hash": request.changes_hash,
        "capability": request.capability,
        "risk": request.risk.value,
        "expires_at": request.expires_at.isoformat(),
    }


def _decision_payload(
    request: ApprovalRequest, outcome: str, approval: PlanApproval | None
) -> dict[str, Any]:
    return {
        "kind": "plan_approval",
        "request_id": request.request_id,
        "plan_id": request.plan_id,
        "changes_hash": request.changes_hash,
        "outcome": outcome,
        "approval_id": approval.approval_id if approval else request.approval_id,
        "decided_by_user_id": approval.approver_user_id if approval else request.decided_by_user_id,
        "decided_at": approval.decided_at.isoformat()
        if approval
        else (request.decided_at.isoformat() if request.decided_at else None),
        "executed": False,
    }


async def park_plan_for_approval(
    session: Any,
    runtime: ApprovalShadowRuntime,
    ctx: CallerContext,
    plan: Plan,
    *,
    now: datetime | None = None,
    task_park: TaskPark | None = None,
) -> ApprovalRequest:
    """Park a prepared plan AND move its task to WAITING_APPROVAL, one
    caller transaction: if the task cannot park, the request rolls
    back with it -- a pending card whose task never waited (or a
    waiting task with no card) cannot be committed. Idempotent per
    plan/request on both halves."""
    _require_shadow(runtime)
    request = await runtime.request_approval(ctx, plan, now=now)
    if request is None:  # runtime off despite the guard: fail closed
        raise DecideSurfaceError("decide_surface_off", "approval runtime is off")
    waiting = _waiting_payload(request)
    waiting["step_key"] = plan.step_id
    await (task_park or _park_task)(
        session, uuid.UUID(request.tenant_id), uuid.UUID(request.task_id), waiting
    )
    return request


async def _exit_for_request(
    session: Any,
    request: ApprovalRequest,
    outcome: str,
    approval: PlanApproval | None,
    *,
    task_exit: TaskExit | None = None,
) -> str | None:
    """Release the task for a decided/expired request. Returns the
    task status, or None when there is no task row to release (the
    decision still stands; the absence is logged, not hidden)."""
    try:
        task = await (task_exit or _exit_task)(
            session,
            uuid.UUID(request.tenant_id),
            uuid.UUID(request.task_id),
            outcome,
            _decision_payload(request, outcome, approval),
        )
    except (LookupError, ValueError):
        # ValueError: a plan whose task_id is not a task UUID (e.g. an
        # assistant-run prepare) has no task row to release; the
        # decision stands, exactly like a missing task.
        logger.warning(
            "ai.v2.decide_surface task_missing tenant=%s request=%s task=%s outcome=%s",
            request.tenant_id,
            request.request_id,
            request.task_id,
            outcome,
        )
        return None
    return str(task.status)


# ---------------------------------------------------------------------------
# Decide
# ---------------------------------------------------------------------------


async def decide(
    session: Any,
    runtime: ApprovalShadowRuntime,
    decider: Decider,
    request_id: str,
    *,
    decision: str,
    expected_changes_hash: str,
    screen_confirmed: bool = False,
    now: datetime | None = None,
    task_exit: TaskExit | None = None,
    executor_registry: Any | None = None,
    executor_mode: Any | None = None,
    execute_mode: str | None = None,
    job_creator: Any | None = None,
) -> dict[str, Any]:
    """Approve/reject one pending plan, hash-bound, then exit the task.

    Phase 8: a deciding (non-replay) approve then passes through the
    executor gate (``executor_core.maybe_enqueue_execution``) in the
    same transaction; the response reports ``execution_queued`` /
    ``execution_reason`` honestly and ``executed`` remains False.

    Runtime refusals (hash mismatch, expired, L4 without screen
    confirm, conflicting decision, missing permission) propagate as
    ``ApprovalRuntimeError`` for the router to map; an expired decide
    has already expired the request in the runtime, so the task exit
    runs before re-raising -- the merchant hears "expired" and the
    task is not left waiting on a dead card.
    """
    _require_shadow(runtime)
    if decision not in ("approve", "reject"):
        raise DecideSurfaceError("invalid_decision", "decision must be approve or reject")
    now = now or datetime.now(UTC)
    request = await runtime.requests.get(decider.tenant_id, request_id)
    if request is None or (
        decider.workspace_id is not None and decider.workspace_id != request.workspace_id
    ):
        raise DecideSurfaceError("not_found", "approval request not found")
    plan = await runtime.plans.get(decider.tenant_id, request.plan_id)
    if not _branch_visible(decider, plan):
        raise DecideSurfaceError("not_found", "approval request not found")
    replay = request.status is not ApprovalRequestStatus.PENDING
    try:
        approval = await runtime.decide(
            decider.caller_context(request),
            request_id,
            approve=decision == "approve",
            expected_changes_hash=expected_changes_hash,
            screen_confirmed=screen_confirmed,
            now=now,
        )
    except Exception as exc:
        # Cross-process double-decide race (Phase 7 C): if the request
        # became terminal with THIS decision by THIS approver while we
        # raced, re-read once and return the stored replay instead of
        # surfacing the loser's conflict. Hash/permission/expiry
        # refusals are never retried into a different outcome.
        message = str(exc)
        if "hash_mismatch" not in message and "expired" not in message:
            current = await runtime.requests.get(decider.tenant_id, request_id)
            wanted = (
                ApprovalRequestStatus.APPROVED
                if decision == "approve"
                else ApprovalRequestStatus.REJECTED
            )
            if (
                current is not None
                and current.status is wanted
                and current.decided_by_user_id == decider.user_id
            ):
                approval = await runtime.decide(
                    decider.caller_context(current),
                    request_id,
                    approve=decision == "approve",
                    expected_changes_hash=expected_changes_hash,
                    screen_confirmed=screen_confirmed,
                    now=now,
                )
                replay = True
                decided = current
                task_status = await _exit_for_request(
                    session,
                    decided,
                    "approved" if decision == "approve" else "rejected",
                    approval,
                    task_exit=task_exit,
                )
                card = await _card(runtime, decided, now=now, currency=decider.currency)
                return {
                    **card,
                    "decision": decision,
                    "approval": {
                        "approval_id": approval.approval_id,
                        "status": approval.status.value,
                        "changes_hash": approval.changes_hash,
                        "kind": approval.kind.value,
                        "approver_user_id": approval.approver_user_id,
                        "channel": approval.channel,
                        "screen_confirmed": approval.screen_confirmed,
                        "decided_at": approval.decided_at.isoformat(),
                        "expires_at": approval.expires_at.isoformat(),
                    },
                    "task_status": task_status,
                    "idempotent_replay": True,
                    "executed": False,
                    "execution_queued": False,
                    "execution_reason": "idempotent_replay",
                    "execution_record_id": None,
                    "job_id": None,
                }
        # The runtime expires an overdue request before refusing; mirror
        # that on the task so it never waits on a dead card. Only the
        # expiry refusal does this -- other refusals change nothing.
        if "expired" in str(exc):
            expired = await runtime.requests.get(decider.tenant_id, request_id)
            if expired is not None and expired.status is ApprovalRequestStatus.EXPIRED:
                await _exit_for_request(session, expired, "expired", None, task_exit=task_exit)
        raise
    if approval is None:  # runtime off despite the guard: fail closed
        raise DecideSurfaceError("decide_surface_off", "approval runtime is off")
    outcome = "approved" if decision == "approve" else "rejected"
    decided = await runtime.requests.get(decider.tenant_id, request_id) or request
    task_status = await _exit_for_request(session, decided, outcome, approval, task_exit=task_exit)
    execution: dict[str, Any] = {
        "execution_queued": False,
        "execution_reason": "not_approved" if outcome != "approved" else "idempotent_replay",
        "execution_record_id": None,
        "job_id": None,
    }
    if outcome == "approved" and not replay:
        if task_status is None:
            execution["execution_reason"] = "task_missing"
        else:
            from .executor_core import maybe_enqueue_execution

            fresh_plan = await runtime.plans.get(decider.tenant_id, decided.plan_id)
            if fresh_plan is None:
                execution["execution_reason"] = "plan_not_found"
            else:
                queued = await maybe_enqueue_execution(
                    session,
                    runtime,
                    request=decided,
                    plan=fresh_plan,
                    registry=executor_registry,
                    mode=executor_mode,
                    execute_mode=execute_mode,
                    job_creator=job_creator,
                    now=now,
                )
                execution = {
                    "execution_queued": queued.queued,
                    "execution_reason": queued.reason,
                    "execution_record_id": queued.execution_record_id,
                    "job_id": queued.job_id,
                }
    card = await _card(runtime, decided, now=now, currency=decider.currency)
    return {
        **card,
        "decision": decision,
        "approval": {
            "approval_id": approval.approval_id,
            "status": approval.status.value,
            "changes_hash": approval.changes_hash,
            "kind": approval.kind.value,
            "approver_user_id": approval.approver_user_id,
            "channel": approval.channel,
            "screen_confirmed": approval.screen_confirmed,
            "decided_at": approval.decided_at.isoformat(),
            "expires_at": approval.expires_at.isoformat(),
        },
        "task_status": task_status,
        "idempotent_replay": replay,
        "executed": False,
        **execution,
    }


# ---------------------------------------------------------------------------
# Expiry sweep (worker entry point)
# ---------------------------------------------------------------------------


async def expire_due_for_tenant(
    session: Any,
    tenant_id: str,
    *,
    limit: int = 100,
    now: datetime | None = None,
    runtime: ApprovalShadowRuntime | None = None,
    task_exit: TaskExit | None = None,
) -> tuple[ApprovalRequest, ...]:
    """Expire one tenant's overdue open requests + release their tasks.

    Safe no-op when either flag is off (returns ``()`` before touching
    a store): the worker may be registered only behind the flag, but
    this guard is the second lock if a job row outlives a flag flip.
    Bounded by ``limit`` (clamped 1..500); the scheduler loops tenants.
    """
    if runtime is None:
        try:
            runtime = build_runtime(session)
        except DecideSurfaceError:
            return ()
    if runtime.mode.value != "shadow" or kill_switch_engaged():
        return ()
    limit = max(1, min(limit, 500))
    expired = await runtime.expire_due(tenant_id, now=now, limit=limit)
    for request in expired:
        try:
            await _exit_for_request(session, request, "expired", None, task_exit=task_exit)
        except Exception:
            # One task-exit conflict must not block other expiries in
            # the batch (Phase 7 C); the request is already expired
            # and the next sweep / decide re-read surfaces the task.
            logger.exception(
                "ai.v2.decide_surface expire_task_exit_skip tenant=%s request=%s",
                tenant_id,
                request.request_id,
            )
    return expired
