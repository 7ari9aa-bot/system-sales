"""Brand Marketing studio: Content Spec + deterministic compiler.

Contract in one line: the model authors intent and copy with fact
placeholders; the catalog supplies every price/availability/offer value at
compile time; approval is bound to spec+compile+artifact hashes and dies on
material change. Behind the ``marketing_studio`` flag (default OFF).
"""

from .approval import Approval, ApprovalVerdict, approve, verify_approval
from .compiler import COMPILER_VERSION, CompiledContent, compile_spec, spec_hash
from .facts import (
    FactsBlocked,
    FactsHoldAndAsk,
    FactsProvider,
    FactsSnapshot,
    FactValue,
)
from .render import PillowRenderer, RenderedArtifact, RenderUnavailable
from .revisions import Revision, SpecDiff, diff_specs, make_revision
from .service import FEATURE_FLAG, StudioDisabled, StudioService
from .spec import (
    FACT_KEYS,
    BackdropLayer,
    BadgeLayer,
    CarouselSlide,
    ContentSpec,
    FactBinding,
    FactPolicy,
    Intent,
    ProductLayer,
    Provenance,
    SpecError,
    Target,
    TemplateRef,
    TextLayer,
)

__all__ = [
    "COMPILER_VERSION",
    "FACT_KEYS",
    "FEATURE_FLAG",
    "Approval",
    "ApprovalVerdict",
    "BackdropLayer",
    "BadgeLayer",
    "CarouselSlide",
    "CompiledContent",
    "ContentSpec",
    "FactBinding",
    "FactPolicy",
    "FactValue",
    "FactsBlocked",
    "FactsHoldAndAsk",
    "FactsProvider",
    "FactsSnapshot",
    "Intent",
    "PillowRenderer",
    "ProductLayer",
    "Provenance",
    "RenderedArtifact",
    "RenderUnavailable",
    "Revision",
    "SpecDiff",
    "SpecError",
    "StudioDisabled",
    "StudioService",
    "Target",
    "TemplateRef",
    "TextLayer",
    "approve",
    "compile_spec",
    "diff_specs",
    "make_revision",
    "spec_hash",
    "verify_approval",
]
