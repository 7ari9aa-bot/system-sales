"""Capability contract: the one registry record every assistant effect must carry.

Thin v2 spine (Phase 1). A contract is data, validated deterministically at
registration time -- no LLM anywhere in this package. Nothing here executes a
write; the kernel only authorizes and prepares (see ``policy.py``).

Risk levels (L1-L5), per the Phase-0 architecture review:
  L1 read            -- direct, permission only, never an approval prompt.
  L2 draft / prepare -- direct with audit, never an approval prompt.
  L3 internal write  -- grouped approval per change type, 60m approval TTL.
  L4 external/money  -- explicit individual approval (+ screen confirm on
                        voice), 15m approval TTL.
  L5 forbidden       -- recorded so refusal is explicit; never executable,
                        never enableable by a rollout flag.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RiskLevel(Enum):
    L1_READ = 1
    L2_DRAFT = 2
    L3_INTERNAL_WRITE = 3
    L4_EXTERNAL_OR_MONEY = 4
    L5_FORBIDDEN = 5

    @property
    def is_write(self) -> bool:
        return self in (RiskLevel.L3_INTERNAL_WRITE, RiskLevel.L4_EXTERNAL_OR_MONEY)


class Reversibility(Enum):
    NOT_APPLICABLE = "not_applicable"  # L1/L2: no effect to undo
    REVERSIBLE = "reversible"  # undo restores the prior state exactly
    COMPENSATABLE = "compensatable"  # a named compensating capability exists
    IRREVERSIBLE = "irreversible"  # point of no return must be declared


class Idempotency(Enum):
    NOT_REQUIRED = "not_required"  # L1/L2 only
    KERNEL_KEY = "kernel_key"  # kernel-derived task+step key, checked in-process
    PROVIDER_KEY = "provider_key"  # external provider honours our key
    NONE_EXTERNAL = "none_external"  # external, no provider idempotency: L4 only


class Verification(Enum):
    NONE = "none"  # L1 only
    READ_BACK = "read_back"  # re-read from the source system and compare
    PROBE = "probe"  # deterministic probe (see ProbeSpec)


class ProbeKind(Enum):
    NONE = "none"
    BY_IDEMPOTENCY_KEY = "by_idempotency_key"
    BY_EXTERNAL_ID = "by_external_id"
    READ_BACK_STATE = "read_back_state"


class RolloutStage(Enum):
    OFF = "off"
    SHADOW = "shadow"  # prepare + compare only; zero effect, proven by design
    PILOT = "pilot"  # allowlisted tenants only
    GA = "ga"


class BranchScope(Enum):
    TENANT = "tenant"
    BRANCH = "branch"  # caller context must carry a branch the user may act in
    ANY = "any"


# Fields the server injects from the authenticated context. A model-supplied
# argument carrying any of these is an injection attempt, never data.
SERVER_INJECTED_FIELDS = frozenset(
    {
        "tenant_id",
        "workspace_id",
        "user_id",
        "branch_id",
        "warehouse_id",
        "permissions",
        "role",
        "actor",
        "approval_id",
        "idempotency_key",
    }
)

_FIELD_TYPES = frozenset({"string", "integer", "number", "boolean", "object", "array"})


@dataclass(frozen=True)
class FieldSpec:
    """One field of a closed input/output schema."""

    name: str
    type: str
    required: bool = True

    def validate(self) -> list[str]:
        errors = []
        if not self.name or self.name != self.name.strip().lower():
            errors.append(f"field name {self.name!r} must be non-empty lowercase")
        if self.type not in _FIELD_TYPES:
            errors.append(f"field {self.name!r} type {self.type!r} not in {sorted(_FIELD_TYPES)}")
        if self.name in SERVER_INJECTED_FIELDS:
            errors.append(f"field {self.name!r} is server-injected, never model-supplied")
        return errors


@dataclass(frozen=True)
class ProbeSpec:
    """How UNKNOWN is resolved for this capability. The capability defines the
    probe; the kernel owns the resolution machine; the task layer schedules.
    The model never retries an effect and never guesses the outcome."""

    kind: ProbeKind = ProbeKind.NONE
    description: str = ""
    # True only when "not found" proves the effect did not happen (e.g. lookup
    # by our own idempotency key in our own store). External systems without
    # provider idempotency can never claim this.
    conclusive_not_found: bool = False
    max_attempts: int = 8
    initial_backoff_seconds: int = 5
    max_backoff_seconds: int = 300
    deadline_seconds: int = 3600

    def validate(self) -> list[str]:
        errors = []
        if self.kind is not ProbeKind.NONE and not self.description.strip():
            errors.append("probe description is required when a probe kind is set")
        if self.max_attempts < 1 or self.deadline_seconds < 1:
            errors.append("probe max_attempts and deadline_seconds must be >= 1")
        if not (0 < self.initial_backoff_seconds <= self.max_backoff_seconds):
            errors.append("probe backoff must satisfy 0 < initial <= max")
        return errors


@dataclass(frozen=True)
class RolloutFlag:
    """Every capability ships dark. Activation is a flag flip, never a publish,
    and the kill switch is the same flag set back to OFF (<=60s drill gate)."""

    flag: str
    stage: RolloutStage = RolloutStage.OFF
    pilot_tenant_ids: frozenset[str] = frozenset()

    def validate(self) -> list[str]:
        errors = []
        if not self.flag.strip():
            errors.append("rollout flag name is required")
        if self.stage is RolloutStage.PILOT and not self.pilot_tenant_ids:
            errors.append("PILOT rollout requires a non-empty tenant allowlist")
        return errors


@dataclass(frozen=True)
class CapabilityContract:
    """The full contract. ``validate()`` enforces cross-field invariants so a
    misclassified capability cannot be registered at all (fail closed)."""

    name: str  # dotted: "<domain>.<action>", e.g. "settings.set_single"
    description: str
    owner: str  # entity-owning domain/skill; shared reads, single write owner
    risk: RiskLevel
    # e.g. "finance:read"; checked against the caller's grants. None means
    # "no extra grant beyond an authenticated tenant context" and is only
    # registrable for L1 reads (the existing si_* ungated reads); every
    # draft/write must name its permission.
    permission: str | None
    allowed_skills: frozenset[str]
    input_schema: tuple[FieldSpec, ...] = ()
    output_schema: tuple[FieldSpec, ...] = ()
    reversibility: Reversibility = Reversibility.NOT_APPLICABLE
    idempotency: Idempotency = Idempotency.NOT_REQUIRED
    verification: Verification = Verification.NONE
    verification_detail: str = ""
    probe: ProbeSpec = field(default_factory=ProbeSpec)
    rollout: RolloutFlag = field(default_factory=lambda: RolloutFlag(flag=""))
    branch_scope: BranchScope = BranchScope.TENANT
    external: bool = False  # effect leaves FIHRIST (publish/send/provider)
    moves_money: bool = False  # refund/payment/payout, not a price edit
    compensation_capability: str | None = None
    point_of_no_return: str = ""
    # Quantitative escalation inside a level: above these, an L3 needs
    # L4-style explicit approval. None = no threshold declared.
    bulk_row_threshold: int | None = None
    bulk_amount_threshold_minor: int | None = None

    @property
    def approval_ttl_seconds(self) -> int | None:
        if self.risk is RiskLevel.L3_INTERNAL_WRITE:
            return 60 * 60
        if self.risk is RiskLevel.L4_EXTERNAL_OR_MONEY:
            return 15 * 60
        return None

    def validate(self) -> list[str]:
        errors: list[str] = []
        parts = self.name.split(".")
        if len(parts) < 2 or any(not p or p != p.lower() or " " in p for p in parts):
            errors.append(f"name {self.name!r} must be dotted lowercase '<domain>.<action>'")
        if not self.description.strip():
            errors.append("description is required")
        if not self.owner.strip():
            errors.append("owner (entity-owning domain) is required")
        if not self.allowed_skills:
            errors.append("allowed_skills must name at least one skill")
        if self.permission is None:
            if self.risk is not RiskLevel.L1_READ:
                errors.append("permission=None (ungated) is only allowed for L1 reads")
        else:
            perm = self.permission.split(":")
            if len(perm) != 2 or not all(perm):
                errors.append(f"permission {self.permission!r} must be '<resource>:<action>'")
        for spec in (*self.input_schema, *self.output_schema):
            errors.extend(spec.validate())
        names = [s.name for s in self.input_schema]
        if len(names) != len(set(names)):
            errors.append("input_schema has duplicate field names")
        errors.extend(self.probe.validate())
        errors.extend(self.rollout.validate())
        errors.extend(self._risk_invariants())
        return errors

    def _risk_invariants(self) -> list[str]:
        errors: list[str] = []
        risk = self.risk
        if risk is RiskLevel.L5_FORBIDDEN:
            if self.rollout.stage is not RolloutStage.OFF:
                errors.append("L5 capabilities can never be rolled out")
            return errors
        if risk in (RiskLevel.L1_READ, RiskLevel.L2_DRAFT):
            if self.idempotency is not Idempotency.NOT_REQUIRED:
                errors.append("L1/L2 must declare idempotency NOT_REQUIRED")
            if self.reversibility is not Reversibility.NOT_APPLICABLE:
                errors.append("L1/L2 have no effect: reversibility NOT_APPLICABLE")
        if risk is RiskLevel.L2_DRAFT and self.verification is Verification.NONE:
            errors.append("L2 draft must be verifiable by read-back")
        if risk.is_write:
            if self.idempotency is Idempotency.NOT_REQUIRED:
                errors.append("writes require kernel- or provider-level idempotency")
            if self.verification is Verification.NONE or not self.verification_detail.strip():
                errors.append("writes require a named verification (read-back or probe)")
            if self.probe.kind is ProbeKind.NONE:
                errors.append("writes require an UNKNOWN probe")
            if self.reversibility is Reversibility.NOT_APPLICABLE:
                errors.append("writes must declare reversibility")
        if risk is RiskLevel.L3_INTERNAL_WRITE:
            if self.external or self.moves_money:
                errors.append("external or money-moving effects are L4, never L3")
            if self.reversibility is Reversibility.IRREVERSIBLE:
                errors.append("irreversible effects are L4, never L3")
            if self.idempotency is Idempotency.NONE_EXTERNAL:
                errors.append("NONE_EXTERNAL idempotency is L4 only")
        if self.idempotency is Idempotency.NONE_EXTERNAL:
            if risk is not RiskLevel.L4_EXTERNAL_OR_MONEY:
                errors.append("external without provider idempotency auto-classifies L4")
            if self.probe.conclusive_not_found:
                errors.append("no provider idempotency => probe cannot prove not-found")
        if self.reversibility is Reversibility.COMPENSATABLE and not self.compensation_capability:
            errors.append("COMPENSATABLE requires a named compensation capability")
        if self.reversibility is Reversibility.IRREVERSIBLE and not self.point_of_no_return:
            errors.append("IRREVERSIBLE requires a declared point of no return")
        for label, value in (
            ("bulk_row_threshold", self.bulk_row_threshold),
            ("bulk_amount_threshold_minor", self.bulk_amount_threshold_minor),
        ):
            if value is not None and value < 1:
                errors.append(f"{label} must be >= 1 when declared")
        return errors
