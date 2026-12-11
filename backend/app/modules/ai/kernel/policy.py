"""Deterministic authorization + preparation. No LLM, no execution.

Order is fail-closed and blocking (never a parallel guardrail that could let
an effect slip through): known capability -> not L5 -> rollout flag ->
authenticated tenant/user context -> skill allowlist -> permission -> branch
scope -> closed-schema argument validation -> approval (L3/L4).

This thin kernel deliberately has NO execute path. ``prepare`` returns the
exact effect that *would* run -- fingerprint, idempotency key, verification,
probe and compensation plan -- so Phase 2 shadow can compare it with zero
effect. Write execution arrives only with Plan store + Task checkpoint +
test environment (Phase 0 verdict).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum

from .contract import (
    SERVER_INJECTED_FIELDS,
    BranchScope,
    CapabilityContract,
    FieldSpec,
    RiskLevel,
    RolloutStage,
)
from .registry import CapabilityRegistry


class Outcome(Enum):
    ALLOW = "allow"  # L1/L2, or L3/L4 with a valid approval (still not executed here)
    PREPARE_ONLY = "prepare_only"  # shadow rollout: prepare + compare, zero effect
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class ApprovalKind(Enum):
    NONE = "none"
    GROUPED = "grouped"  # L3: one card per change type, real operands rendered
    EXPLICIT = "explicit"  # L4 / escalated bulk: individual, screen confirm on voice


@dataclass(frozen=True)
class CallerContext:
    """Server-injected identity. Never built from model output."""

    # None = unknown asker / unbound workspace. Only L1 reads may run that
    # way (the existing ungated si_* reads, whose inner per-read checks
    # still fail closed); drafts and writes require a known user+workspace.
    user_id: str | None
    tenant_id: str
    workspace_id: str | None
    skill: str
    permissions: frozenset[str]
    branch_id: str | None = None
    channel: str = "chat"  # "chat" | "voice" -- same brain, same policy


@dataclass(frozen=True)
class Impact:
    """Deterministic size of the prepared effect, from the preparer -- the
    model does not get to understate its own blast radius."""

    rows: int = 1
    amount_minor: int = 0


@dataclass(frozen=True)
class Approval:
    """Bound to one operation and its argument fingerprint, with expiry.
    A general/open approval does not exist."""

    capability: str
    fingerprint: str
    approver_user_id: str
    tenant_id: str
    expires_at: datetime
    kind: ApprovalKind
    screen_confirmed: bool = False  # required for L4 when channel is voice


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    capability: str
    reasons: tuple[str, ...] = ()
    approval_kind: ApprovalKind = ApprovalKind.NONE
    fingerprint: str = ""

    @property
    def allowed(self) -> bool:
        return self.outcome is Outcome.ALLOW


@dataclass(frozen=True)
class PreparedEffect:
    """What would run, exactly. Status is always PREPARED_NOT_EXECUTED here."""

    capability: str
    fingerprint: str
    idempotency_key: str
    approval_kind: ApprovalKind
    approval_ttl_seconds: int | None
    verification: str
    verification_detail: str
    probe_kind: str
    compensation_capability: str | None
    status: str = "prepared_not_executed"


def canonical_fingerprint(capability: str, tenant_id: str, args: dict) -> str:
    """SHA-256 over canonical JSON: capability + tenant + sorted arguments.
    Any material argument change is a different fingerprint => re-approval."""
    payload = json.dumps(
        {"capability": capability, "tenant_id": tenant_id, "args": args},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def derive_idempotency_key(task_id: str, step_id: str, fingerprint: str) -> str:
    """Stable per intent (task + step + exact arguments), not per attempt:
    a retry of the same intent reuses the key and cannot duplicate the effect."""
    raw = f"{task_id}\x00{step_id}\x00{fingerprint}"
    return "kernel_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def validate_args(contract: CapabilityContract, args: dict) -> list[str]:
    """Closed schema: unknown keys, missing required, wrong types, and any
    server-injected field supplied by the model are all rejected."""
    errors: list[str] = []
    if not isinstance(args, dict):
        return ["arguments must be an object"]
    injected = sorted(set(args) & SERVER_INJECTED_FIELDS)
    if injected:
        errors.append(f"server-injected fields supplied by caller: {injected}")
    specs: dict[str, FieldSpec] = {s.name: s for s in contract.input_schema}
    unknown = sorted(set(args) - set(specs) - SERVER_INJECTED_FIELDS)
    if unknown:
        errors.append(f"unknown argument fields: {unknown}")
    for spec in contract.input_schema:
        if spec.name not in args:
            if spec.required:
                errors.append(f"missing required field {spec.name!r}")
            continue
        if args[spec.name] is None and not spec.required:
            continue  # an optional field explicitly unset (pydantic default)
        if not _type_ok(spec.type, args[spec.name]):
            errors.append(f"field {spec.name!r} must be {spec.type}")
    return errors


def _type_ok(type_name: str, value: object) -> bool:
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "object":
        return isinstance(value, dict)
    if type_name == "array":
        return isinstance(value, list)
    return False


class ExecutionKernel:
    """Authorizes and prepares. Intentionally has no ``execute`` method."""

    def __init__(self, registry: CapabilityRegistry) -> None:
        self._registry = registry

    def authorize(
        self,
        capability_name: str,
        ctx: CallerContext,
        args: dict,
        *,
        impact: Impact | None = None,
        approval: Approval | None = None,
        now: datetime | None = None,
    ) -> Decision:
        now = now or datetime.now(UTC)
        impact = impact or Impact()
        contract = self._registry.find(capability_name)
        if contract is None:
            return Decision(Outcome.DENY, capability_name, ("unknown_capability",))
        if contract.risk is RiskLevel.L5_FORBIDDEN:
            return Decision(Outcome.DENY, capability_name, ("l5_forbidden",))

        fingerprint = canonical_fingerprint(capability_name, ctx.tenant_id, args)
        kind = self._approval_kind(contract, impact)

        deny = self._gate(contract, ctx, args)
        if deny:
            return Decision(Outcome.DENY, capability_name, deny, kind, fingerprint)

        if contract.rollout.stage is RolloutStage.SHADOW and contract.risk.is_write:
            return Decision(
                Outcome.PREPARE_ONLY, capability_name, ("shadow_rollout",), kind, fingerprint
            )

        if kind is ApprovalKind.NONE:
            return Decision(Outcome.ALLOW, capability_name, (), kind, fingerprint)

        problem = self._approval_problem(contract, ctx, approval, kind, fingerprint, now)
        if problem:
            return Decision(
                Outcome.REQUIRE_APPROVAL, capability_name, (problem,), kind, fingerprint
            )
        return Decision(Outcome.ALLOW, capability_name, (), kind, fingerprint)

    def prepare(
        self,
        capability_name: str,
        ctx: CallerContext,
        args: dict,
        *,
        task_id: str,
        step_id: str,
        impact: Impact | None = None,
    ) -> PreparedEffect:
        """Build the exact would-be effect for approval cards / shadow.
        Raises on any denial; never executes."""
        decision = self.authorize(capability_name, ctx, args, impact=impact or Impact())
        if decision.outcome is Outcome.DENY:
            raise PermissionError(f"{capability_name}: {', '.join(decision.reasons)}")
        contract = self._registry.get(capability_name)
        return PreparedEffect(
            capability=capability_name,
            fingerprint=decision.fingerprint,
            idempotency_key=derive_idempotency_key(task_id, step_id, decision.fingerprint),
            approval_kind=decision.approval_kind,
            approval_ttl_seconds=contract.approval_ttl_seconds,
            verification=contract.verification.value,
            verification_detail=contract.verification_detail,
            probe_kind=contract.probe.kind.value,
            compensation_capability=contract.compensation_capability,
        )

    # -- internals ---------------------------------------------------------

    def _approval_kind(self, contract: CapabilityContract, impact: Impact) -> ApprovalKind:
        if contract.risk in (RiskLevel.L1_READ, RiskLevel.L2_DRAFT):
            return ApprovalKind.NONE
        if contract.risk is RiskLevel.L4_EXTERNAL_OR_MONEY:
            return ApprovalKind.EXPLICIT
        # L3, with quantitative escalation: bulk is not one small edit.
        if contract.bulk_row_threshold is not None and impact.rows > contract.bulk_row_threshold:
            return ApprovalKind.EXPLICIT
        if (
            contract.bulk_amount_threshold_minor is not None
            and impact.amount_minor > contract.bulk_amount_threshold_minor
        ):
            return ApprovalKind.EXPLICIT
        return ApprovalKind.GROUPED

    def _gate(
        self, contract: CapabilityContract, ctx: CallerContext, args: dict
    ) -> tuple[str, ...]:
        reasons: list[str] = []
        stage = contract.rollout.stage
        if stage is RolloutStage.OFF:
            reasons.append("rollout_flag_off")
        elif stage is RolloutStage.PILOT and ctx.tenant_id not in contract.rollout.pilot_tenant_ids:
            reasons.append("tenant_not_in_pilot")
        if not ctx.tenant_id:
            reasons.append("missing_authenticated_context")
        elif contract.risk is not RiskLevel.L1_READ and not (ctx.user_id and ctx.workspace_id):
            reasons.append("missing_authenticated_context")
        if ctx.skill not in contract.allowed_skills:
            reasons.append("skill_not_allowed")
        if contract.permission is not None and contract.permission not in ctx.permissions:
            reasons.append("permission_not_held")
        if contract.branch_scope is BranchScope.BRANCH and not ctx.branch_id:
            reasons.append("branch_scope_required")
        reasons.extend(f"invalid_args:{e}" for e in validate_args(contract, args))
        return tuple(reasons)

    def _approval_problem(
        self,
        contract: CapabilityContract,
        ctx: CallerContext,
        approval: Approval | None,
        kind: ApprovalKind,
        fingerprint: str,
        now: datetime,
    ) -> str | None:
        if approval is None:
            return "approval_required"
        if approval.capability != contract.name or approval.fingerprint != fingerprint:
            return "approval_fingerprint_mismatch"
        if approval.tenant_id != ctx.tenant_id:
            return "approval_tenant_mismatch"
        if approval.expires_at <= now:
            return "approval_expired"
        ttl = contract.approval_ttl_seconds
        if ttl is not None and approval.expires_at > now + timedelta(seconds=ttl):
            return "approval_ttl_exceeded"
        if kind is ApprovalKind.EXPLICIT and approval.kind is not ApprovalKind.EXPLICIT:
            return "explicit_approval_required"
        if (
            contract.risk is RiskLevel.L4_EXTERNAL_OR_MONEY
            and ctx.channel == "voice"
            and not approval.screen_confirmed
        ):
            return "l4_voice_requires_screen_confirm"
        return None
