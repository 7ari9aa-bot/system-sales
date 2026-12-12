"""Fake provider for activation/bakeoff preparation. No network, ever.

Every result is labelled ``fake`` in its provenance so a fake draft can
never be mistaken for model output in a report. The fake does not
imitate model quality — it exercises plumbing: stage gating, quota
reservation, shadow recording, and bakeoff scoring. It is not a canned
answer path for production: when a real role is off/unconfigured the
service must say so honestly (workspace_service rule), never fall back
to this.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from app.modules.marketing.models.contracts import ModelRole, Usage


@dataclass(frozen=True)
class FakeResult:
    role: ModelRole
    output_ref: str  # hash reference, not publishable content
    usage: Usage
    provenance: str  # always starts with "fake:"


class FakeProvider:
    """Deterministic stand-in for every marketing model role."""

    def __init__(self) -> None:
        self.calls: list[tuple[ModelRole, str]] = []

    def run(self, role: ModelRole, *, tenant_id: uuid.UUID, input_ref: str) -> FakeResult:
        self.calls.append((role, input_ref))
        digest = hashlib.sha256(f"{role.value}:{tenant_id}:{input_ref}".encode()).hexdigest()
        usage = (
            Usage(images=1)
            if role in (ModelRole.BACKGROUND_IMAGE, ModelRole.PRODUCT_CUTOUT)
            else Usage(tokens_in=1000, tokens_out=200)
        )
        return FakeResult(
            role=role,
            output_ref=f"fake-{digest[:16]}",
            usage=usage,
            provenance=f"fake:{role.value}:no-network:no-model",
        )
