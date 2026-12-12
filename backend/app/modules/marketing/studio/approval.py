"""Approval bound to hashes — what was approved is provably what publishes.

An approval pins: the spec hash, the compile hash (spec + fact values +
compiler version), every rendered artifact hash, and the facts fingerprint.
It dies automatically when:
- the spec changes materially (new spec hash),
- catalog facts change (new compile/facts fingerprint — e.g. price moved),
- the rendered bytes differ from what was approved,
- ``valid_until`` passes.
No silent carry-over: re-approval is an explicit act on the new hashes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .compiler import CompiledContent
from .render import RenderedArtifact


@dataclass(frozen=True)
class Approval:
    spec_id: str
    spec_hash: str
    compile_hash: str
    facts_fingerprint: str
    artifact_hashes: tuple[str, ...]  # sorted
    approved_by: str
    approved_at: datetime
    valid_until: datetime


@dataclass(frozen=True)
class ApprovalVerdict:
    valid: bool
    reasons: tuple[str, ...]  # empty when valid; plain-language otherwise


def approve(
    compiled: CompiledContent,
    artifacts: tuple[RenderedArtifact, ...],
    *,
    approved_by: str,
    approved_at: datetime,
) -> Approval:
    if approved_at > compiled.valid_until:
        raise ValueError("cannot approve after valid_until")
    if not artifacts:
        raise ValueError("approval requires at least one rendered artifact")
    return Approval(
        spec_id=compiled.spec_id,
        spec_hash=compiled.spec_hash,
        compile_hash=compiled.compile_hash,
        facts_fingerprint=compiled.facts_fingerprint,
        artifact_hashes=tuple(sorted(a.artifact_hash for a in artifacts)),
        approved_by=approved_by,
        approved_at=approved_at,
        valid_until=compiled.valid_until,
    )


def verify_approval(
    approval: Approval,
    compiled: CompiledContent,
    artifacts: tuple[RenderedArtifact, ...],
    *,
    now: datetime,
) -> ApprovalVerdict:
    reasons: list[str] = []
    if now > approval.valid_until:
        reasons.append("approval expired (valid_until passed)")
    if compiled.spec_hash != approval.spec_hash:
        reasons.append("spec changed since approval (material change invalidates)")
    if compiled.facts_fingerprint != approval.facts_fingerprint:
        reasons.append("catalog facts changed since approval (e.g. price/availability)")
    if compiled.compile_hash != approval.compile_hash:
        reasons.append("compiled output differs from approved compile hash")
    current = tuple(sorted(a.artifact_hash for a in artifacts))
    if current != approval.artifact_hashes:
        reasons.append("rendered artifact bytes differ from approved artifacts")
    return ApprovalVerdict(valid=not reasons, reasons=tuple(reasons))
