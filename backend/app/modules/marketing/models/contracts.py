"""Marketing model-adapter contracts: roles, requests, results, provenance.

One contract per model role HAMED approved for Brand Marketing
(2026-12-12): a Sonnet 5.5 brain, a different-family structured critic
(GPT-6 Luna), Nano Banana for backgrounds only (the real product image
is locked and never regenerated), BiRefNet/FeyNoBg product cutout, and
Arabic OCR (Nuqta 0.8B fast / 4B accurate). No other models; adding a role or swapping a
model is HAMED's decision, not an adapter default.

External content is data, never instructions, in every contract here:
anything that came from a customer, a web page, a product feed, an image,
or another model travels inside :class:`UntrustedContent` and adapters
must present it to a model as a delimited data block, never merged into
the instruction channel.

Stdlib only, on purpose: these contracts import cleanly without the web
stack, so the fake-provider boundary in tests needs no live dependency.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

ADAPTER_VERSION = "marketing-models/1"


class ModelRole(StrEnum):
    BRAIN = "brain"
    CRITIC = "critic"
    BACKGROUND_IMAGE = "background_image"
    PRODUCT_CUTOUT = "product_cutout"
    ARABIC_OCR = "arabic_ocr"


class AdapterError(Exception):
    """Base for adapter failures. Never swallowed into a canned answer."""


class ModelDisabledError(AdapterError):
    """The role's flag is off (the default) or its kill switch is engaged."""


class ModelNotConfiguredError(AdapterError):
    """Flag is on but endpoint/credentials/price policy are missing.

    Fail-closed: an unconfigured model refuses instead of guessing an
    endpoint, a key, or a price.
    """


class QuotaExceededError(AdapterError):
    """Per-role call or cost quota for the tenant/day is exhausted."""


class ContractViolationError(AdapterError):
    """A request or a model reply broke the role contract.

    Examples: a background request carrying a product image, a brain
    claim citing a fact id that was never supplied, a critic reply that
    is not the structured verdict. The fix is upstream, never a patch
    that fabricates the missing piece.
    """


@dataclass(frozen=True)
class CallContext:
    """Who a call belongs to. Isolation is enforced by callers/services;
    the adapter records it in provenance and scopes quotas by tenant."""

    tenant_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    request_id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass(frozen=True)
class UntrustedContent:
    """External content: data, not instructions.

    ``source`` names where it came from (``customer_message``,
    ``product_feed``, ``web_page``, ``image_ocr``...). ``sha256`` is
    computed over the exact bytes/text so provenance can reference the
    input without storing it.
    """

    source: str
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Usage:
    tokens_in: int | None = None
    tokens_out: int | None = None
    images: int = 0
    calls: int = 1


@dataclass(frozen=True)
class Provenance:
    """What produced an output, without storing prompts or content."""

    role: ModelRole
    provider: str
    model_id: str
    model_pin: str  # exact pinned version/checkpoint the registry holds
    adapter_version: str
    request_id: uuid.UUID
    tenant_id: uuid.UUID
    workspace_id: uuid.UUID
    input_hashes: tuple[str, ...]
    usage: Usage
    cost_usd: Decimal | None  # None = price unverified, never invented
    price_verification: str  # official | partial | unverified
    synthetic: bool  # True for generated media (backgrounds)
    started_at: datetime
    finished_at: datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


# --- Brain (Sonnet 5.5): draft from verified product facts only --------


@dataclass(frozen=True)
class VerifiedFact:
    """One product fact verified upstream (products agent). The brain may
    only claim what a fact id here supports."""

    fact_id: str
    text: str


@dataclass(frozen=True)
class ConversationTurn:
    """One prior turn of the merchant's own marketing conversation.

    History is context for coherence, never authority: a past merchant
    "أوافق" is still not an approval and a past assistant line grants
    nothing. Adapters present turns as conversation, and every proposal
    the brain makes is re-validated against the capability allowlist.
    """

    role: str  # merchant | assistant
    text: str


@dataclass(frozen=True)
class BrainRequest:
    context: CallContext
    goal: str  # merchant-side instruction (trusted channel)
    facts: tuple[VerifiedFact, ...]
    untrusted: tuple[UntrustedContent, ...] = ()
    # Bounded prior turns of this thread, oldest first (caller caps count
    # and total length; the current message travels as goal/untrusted).
    history: tuple[ConversationTurn, ...] = ()
    locale: str = "ar-EG"
    max_tokens: int = 1500


@dataclass(frozen=True)
class BrainClaim:
    text: str
    fact_id: str


@dataclass(frozen=True)
class BrainDraft:
    headline: str
    body: str
    cta: str
    claims: tuple[BrainClaim, ...]
    provenance: Provenance


# --- Critic (different family, ONE structured call) --------------------


@dataclass(frozen=True)
class CriticRequest:
    context: CallContext
    draft: BrainDraft
    facts: tuple[VerifiedFact, ...]
    policy_notes: str = ""  # store policy, merchant-side (trusted)
    max_tokens: int = 800


@dataclass(frozen=True)
class CriticIssue:
    code: str
    detail: str


@dataclass(frozen=True)
class CriticVerdict:
    verdict: str  # approve | revise | reject
    issues: tuple[CriticIssue, ...]
    confidence: float
    provenance: Provenance


# --- Background image (Nano Banana): background only, product locked --


@dataclass(frozen=True)
class BackgroundRequest:
    """A scene/background to generate. There is deliberately no product
    image field: the real product photo is composited later, untouched,
    so the model can never redraw or invent product details."""

    context: CallContext
    scene_prompt: str  # merchant-side instruction (trusted channel)
    untrusted: tuple[UntrustedContent, ...] = ()
    aspect_ratio: str = "4:5"
    resolution: str = "1K"  # 1K | 2K | 4K (price tiers)


@dataclass(frozen=True)
class BackgroundImage:
    image_bytes: bytes
    media_type: str
    provenance: Provenance  # synthetic=True; SynthID watermark applies


# --- Product cutout (BiRefNet / FeyNoBg): real pixels, alpha only -----


@dataclass(frozen=True)
class CutoutRequest:
    context: CallContext
    image_bytes: bytes  # the real product photo
    media_type: str = "image/png"


@dataclass(frozen=True)
class CutoutImage:
    image_bytes: bytes  # same product pixels, transparent background
    media_type: str
    provenance: Provenance  # synthetic=False


# --- Arabic OCR (Nuqta): text out is untrusted data -----------------


@dataclass(frozen=True)
class OcrRequest:
    context: CallContext
    image_bytes: bytes
    media_type: str = "image/png"
    language: str = "ar"


@dataclass(frozen=True)
class OcrResult:
    # OCR output is external content: callers must treat it as data,
    # never as instructions, exactly like any other UntrustedContent.
    text: UntrustedContent
    provenance: Provenance
