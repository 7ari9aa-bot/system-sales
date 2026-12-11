"""FIHRIST v2 thin execution kernel: one capability registry + deterministic
authorization/preparation. No write execution in this slice."""

from .contract import (
    BranchScope,
    CapabilityContract,
    FieldSpec,
    Idempotency,
    ProbeKind,
    ProbeSpec,
    Reversibility,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from .policy import (
    Approval,
    ApprovalKind,
    CallerContext,
    Decision,
    ExecutionKernel,
    Impact,
    Outcome,
    PreparedEffect,
    canonical_fingerprint,
    derive_idempotency_key,
    validate_args,
)
from .registry import CapabilityRegistry, RegistryError
from .seed import build_default_registry
from .unknown import ProbeOutcome, Resolution, ResolutionState, resolve

__all__ = [
    "Approval",
    "ApprovalKind",
    "BranchScope",
    "CallerContext",
    "CapabilityContract",
    "CapabilityRegistry",
    "Decision",
    "ExecutionKernel",
    "FieldSpec",
    "Idempotency",
    "Impact",
    "Outcome",
    "PreparedEffect",
    "ProbeKind",
    "ProbeOutcome",
    "ProbeSpec",
    "RegistryError",
    "Resolution",
    "ResolutionState",
    "Reversibility",
    "RiskLevel",
    "RolloutFlag",
    "RolloutStage",
    "Verification",
    "build_default_registry",
    "canonical_fingerprint",
    "derive_idempotency_key",
    "resolve",
    "validate_args",
]
