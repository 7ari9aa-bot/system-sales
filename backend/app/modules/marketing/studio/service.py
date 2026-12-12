"""Studio service — flag-gated orchestration of compile/render/approve.

Flag: ``marketing_studio`` in the platform feature-flag system
(app.modules.platform.flags), default OFF (absence = not rolled out).
The checker is injected so this core stays DB-free and testable; the API
layer wires it to FeatureFlagService.is_enabled. Default here is deny:
constructing the service without a checker compiles nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from .approval import Approval, ApprovalVerdict, approve, verify_approval
from .compiler import CompiledContent, compile_spec
from .facts import FactsProvider
from .render import PillowRenderer, RenderedArtifact, Renderer
from .spec import ContentSpec

FEATURE_FLAG = "marketing_studio"


class StudioDisabled(RuntimeError):
    """The marketing_studio flag is off for this tenant."""


class StudioService:
    def __init__(
        self,
        *,
        facts_provider: FactsProvider,
        flag_checker: Callable[[str], bool] | None = None,
        renderer: Renderer | None = None,
    ):
        self._facts = facts_provider
        self._flag_checker = flag_checker or (lambda tenant_id: False)
        self._renderer = renderer or PillowRenderer()

    def _require_enabled(self, tenant_id: str) -> None:
        if not self._flag_checker(tenant_id):
            raise StudioDisabled(
                f"feature flag {FEATURE_FLAG!r} is off for tenant {tenant_id}"
            )

    def compile(
        self, spec: ContentSpec, *, tenant_id: str, now: datetime
    ) -> CompiledContent:
        self._require_enabled(tenant_id)
        return compile_spec(spec, tenant_id=tenant_id, provider=self._facts, now=now)

    def compile_and_render(
        self,
        spec: ContentSpec,
        *,
        tenant_id: str,
        now: datetime,
        product_image_bytes: dict[str, bytes],
    ) -> tuple[CompiledContent, tuple[RenderedArtifact, ...]]:
        compiled = self.compile(spec, tenant_id=tenant_id, now=now)
        artifacts = self._renderer.render(
            spec, compiled, product_image_bytes=product_image_bytes
        )
        return compiled, artifacts

    def approve(
        self,
        compiled: CompiledContent,
        artifacts: tuple[RenderedArtifact, ...],
        *,
        tenant_id: str,
        approved_by: str,
        approved_at: datetime,
    ) -> Approval:
        self._require_enabled(tenant_id)
        return approve(
            compiled, artifacts, approved_by=approved_by, approved_at=approved_at
        )

    def verify(
        self,
        approval: Approval,
        compiled: CompiledContent,
        artifacts: tuple[RenderedArtifact, ...],
        *,
        tenant_id: str,
        now: datetime,
    ) -> ApprovalVerdict:
        self._require_enabled(tenant_id)
        return verify_approval(approval, compiled, artifacts, now=now)
