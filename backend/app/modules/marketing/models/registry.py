"""Marketing model registry: pinned models, prices, licences, quotas.

Pattern follows ``app.core.v2_flags`` (one registry, OFF defaults, a
kill switch consulted at call time) but is self-contained in this
package: registering these flags in ``Settings``/``v2_flags`` is a
wiring step for whoever connects the adapters to a live surface, and
this branch's ownership is the adapters package only.

Verification status is part of the data, checked 2026-12-12:

- Brain ``openai/gpt-6-luna`` via WaveSpeedAI ($0.10/$0.50 per MTok,
  HAMED 2026-12-16; WaveSpeed account trial balance $1) and critic
  ``alibaba/qwen3.8-flash`` via the existing Vercel AI Gateway
  ($0.15/$0.47 per MTok, vercel.com listing checked 2026-12-16).
  Sonnet 5.5 remains the planned later brain/critic upgrade once its
  key exists; it is not silently substituted.
- Background ``gemini-nano-banana-2.1``: model id verified on Google's
  official Gemini API image-generation doc, which recommends 2.1 for
  new projects; Nano Banana 3 exists (DeepMind model card, 2026-12-08)
  but its API id/pricing were only seen in third-party write-ups, so
  the pin stays on 2.1 until HAMED decides otherwise. Per-image prices
  below are third-party figures citing Google's pricing page
  (``partial``), not read on the official page itself.
- Cutout (BiRefNet MIT weights / FeyNoBg Apache-2.0): licence verified
  from the model card; NO hosted API price verified -- open weights
  with no first-party hosted API found, and HAMED's rule is
  APIs/serverless, no local running by default. Its price is ``None``
  (unverified, never invented) and the adapter stays fail-closed
  until a hosted endpoint + price are configured.
- Arabic OCR: HAMED chose Nuqta (0.8B ``fast`` / 4B ``accurate``,
  Apache-2.0) served by the Nuqta Lightning API (multipart
  ``POST /ocr``, ``X-API-Key`` header, protected ``GET /health``).
  The role stays behind ``MARKETING_MODEL_ARABIC_OCR`` (default off)
  and fail-closed without ``MARKETING_OCR_ENDPOINT`` +
  ``MARKETING_OCR_API_KEY``; ``MARKETING_OCR_MODE`` defaults to
  ``fast``. No hosted price is verified, so cost stays ``None``.
  Qari-OCR-0.4.0 remains a named alternate only, not a fallback.

Nothing here was live-tested against a provider; no credentials were
used. Prices are list prices at check time and must be re-verified
before any flag is turned on.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal

from app.modules.marketing.models.contracts import ModelRole, Usage

OFF = "off"
ON = "on"

GLOBAL_KILL_ENV = "MARKETING_MODELS_KILL_SWITCH"

# Trial image provider (HAMED, 2026-12-16): Cloudflare Workers AI FLUX
# while Nano Banana 3 remains the intended production provider. The
# provider is selected explicitly; an unknown value fails closed in the
# transport builder instead of silently swapping models.
IMAGE_PROVIDER_ENV = "MARKETING_IMAGE_PROVIDER"
IMAGE_PROVIDER_CLOUDFLARE_FLUX = "cloudflare-flux"
IMAGE_PROVIDER_NANO_BANANA = "nano-banana"
CLOUDFLARE_ACCOUNT_ID_ENV = "CLOUDFLARE_ACCOUNT_ID"
CLOUDFLARE_WORKERS_AI_API_TOKEN_ENV = "CLOUDFLARE_WORKERS_AI_API_TOKEN"
FLUX_PRIMARY_MODEL_ID = "@cf/black-forest-labs/flux-2-klein-4b"
FLUX_BACKGROUND_MODEL_ID = "@cf/black-forest-labs/flux-1-schnell"


@dataclass(frozen=True)
class PriceSpec:
    """List price. ``None`` fields mean unverified -- cost stays unknown."""

    usd_per_mtok_in: Decimal | None = None
    usd_per_mtok_out: Decimal | None = None
    usd_per_image: Decimal | None = None
    verification: str = "unverified"  # official | partial | unverified
    source: str = ""
    checked_on: str = "2026-12-12"

    def estimate(self, usage: Usage) -> Decimal | None:
        total = Decimal("0")
        if usage.tokens_in or usage.tokens_out:
            if self.usd_per_mtok_in is None or self.usd_per_mtok_out is None:
                return None
            total += Decimal(usage.tokens_in or 0) * self.usd_per_mtok_in / Decimal(1_000_000)
            total += Decimal(usage.tokens_out or 0) * self.usd_per_mtok_out / Decimal(1_000_000)
        if usage.images:
            if self.usd_per_image is None:
                return None
            total += Decimal(usage.images) * self.usd_per_image
        if not (usage.tokens_in or usage.tokens_out or usage.images):
            return None
        return total


@dataclass(frozen=True)
class QuotaPolicy:
    """Per-tenant daily ceilings, enforced before the provider call."""

    max_calls_per_day: int
    max_cost_usd_per_day: Decimal | None  # None = no cost ceiling set


@dataclass(frozen=True)
class ModelSpec:
    role: ModelRole
    family: str  # anthropic | openai | google | open-weights
    provider: str
    model_id: str  # id sent to the provider/gateway
    pin: str  # exact pinned version or checkpoint
    licence: str
    data_policy: str
    price: PriceSpec
    quota: QuotaPolicy
    flag_env: str
    kill_env: str
    alternates: tuple[str, ...] = ()  # named by HAMED, not auto-fallbacks


SPECS: dict[ModelRole, ModelSpec] = {
    ModelRole.BRAIN: ModelSpec(
        role=ModelRole.BRAIN,
        family="openai",
        provider="wavespeedai",
        model_id="openai/gpt-6-luna",
        pin="openai/gpt-6-luna",
        licence="proprietary API terms (OpenAI via WaveSpeedAI)",
        data_policy=(
            "Merchant facts + delimited untrusted data only; no customer "
            "PII. WaveSpeed ZDR/no-training must be confirmed on the "
            "account before enabling beyond shadow -- not verified here."
        ),
        price=PriceSpec(
            usd_per_mtok_in=Decimal("0.10"),
            usd_per_mtok_out=Decimal("0.50"),
            verification="official",
            source="developers.openai.com GPT-6 Luna; HAMED WaveSpeed pricing 2026-12-16",
            checked_on="2026-12-16",
        ),
        # $1 WaveSpeed trial balance: at Luna prices a typical draft is
        # well under a cent, so 100 calls / $0.25 per tenant-day is a
        # real trial without one tenant draining the whole balance.
        quota=QuotaPolicy(max_calls_per_day=100, max_cost_usd_per_day=Decimal("0.25")),
        flag_env="MARKETING_MODEL_BRAIN",
        kill_env="MARKETING_MODEL_KILL_BRAIN",
        alternates=("anthropic/claude-sonnet-5.5 (planned once its key exists)",),
    ),
    ModelRole.CRITIC: ModelSpec(
        role=ModelRole.CRITIC,
        family="alibaba",
        provider="vercel-ai-gateway",
        model_id="alibaba/qwen3.8-flash",
        pin="alibaba/qwen3.8-flash",
        licence="proprietary API terms (Alibaba via Vercel AI Gateway)",
        data_policy=(
            "Draft + verified facts + store policy only. Different "
            "family from the brain by construction; one structured "
            "call, no debate loop. Temporary critic until Sonnet 5.5."
        ),
        price=PriceSpec(
            usd_per_mtok_in=Decimal("0.15"),
            usd_per_mtok_out=Decimal("0.47"),
            verification="official",
            source="vercel.com AI Gateway Qwen 3.8 Flash listing",
            checked_on="2026-12-16",
        ),
        quota=QuotaPolicy(max_calls_per_day=100, max_cost_usd_per_day=Decimal("0.25")),
        flag_env="MARKETING_MODEL_CRITIC",
        kill_env="MARKETING_MODEL_KILL_CRITIC",
        alternates=("anthropic/claude-sonnet-5.5 (planned once its key exists)",),
    ),
    ModelRole.BACKGROUND_IMAGE: ModelSpec(
        role=ModelRole.BACKGROUND_IMAGE,
        family="google",
        provider="google-gemini-api",
        model_id="gemini-nano-banana-2.1",
        pin="gemini-nano-banana-2.1",
        licence="proprietary API terms (Google); outputs carry SynthID",
        data_policy=(
            "Scene prompt only -- no product image, no customer image "
            "ever enters this role. Generated background is synthetic "
            "and labelled as such in provenance."
        ),
        price=PriceSpec(
            usd_per_image=Decimal("0.0336"),  # 1K tier
            verification="partial",
            source="third-party write-ups citing Google Gemini API pricing page",
        ),
        # Shadow trial ceiling: FLUX free-tier / Nano Banana later.
        # 20 images and $1 per tenant-day is a real trial; raising it
        # is an operator decision, not a code default drift.
        quota=QuotaPolicy(max_calls_per_day=20, max_cost_usd_per_day=Decimal("1")),
        flag_env="MARKETING_MODEL_BACKGROUND_IMAGE",
        kill_env="MARKETING_MODEL_KILL_BACKGROUND_IMAGE",
        alternates=(
            "gemini-nano-banana-3 (intended production; API id/price unverified)",
            "cloudflare-flux trial: flux-2-klein-4b primary, flux-1-schnell backgrounds",
        ),
    ),
    ModelRole.PRODUCT_CUTOUT: ModelSpec(
        role=ModelRole.PRODUCT_CUTOUT,
        family="open-weights",
        provider="hosted-endpoint-required",
        model_id="birefnet-general",
        pin="birefnet-general",
        licence="MIT (BiRefNet weights); alternate FeyNoBg Apache-2.0",
        data_policy=(
            "Real product photo leaves only to the configured hosted "
            "endpoint; no local running by default (HAMED). Endpoint "
            "data terms must be recorded before enabling."
        ),
        price=PriceSpec(
            verification="unverified",
            source="open weights; hosted per-image price not verified",
        ),
        quota=QuotaPolicy(max_calls_per_day=500, max_cost_usd_per_day=None),
        flag_env="MARKETING_MODEL_PRODUCT_CUTOUT",
        kill_env="MARKETING_MODEL_KILL_PRODUCT_CUTOUT",
        alternates=("FeyNoBg (Apache-2.0; hosted endpoint/price unverified)",),
    ),
    ModelRole.ARABIC_OCR: ModelSpec(
        role=ModelRole.ARABIC_OCR,
        family="open-weights",
        provider="nuqta-lightning",
        # Mode selects the served weights (HAMED: 0.8B fast / 4B
        # accurate); the API takes mode=fast|accurate, not a model id.
        model_id="nuqta-arabic-ocr",
        pin="nuqta-arabic-ocr-0.8b-fast/4b-accurate",
        licence="Apache-2.0 (Nuqta model card)",
        data_policy=(
            "Image leaves only to the configured Nuqta Lightning "
            "endpoint (MARKETING_OCR_ENDPOINT, X-API-Key auth); OCR "
            "output returns as untrusted data, never instructions. "
            "Product labels need eval before reliance."
        ),
        price=PriceSpec(
            verification="unverified",
            source="Nuqta Lightning hosted price not verified",
        ),
        quota=QuotaPolicy(max_calls_per_day=500, max_cost_usd_per_day=None),
        flag_env="MARKETING_MODEL_ARABIC_OCR",
        kill_env="MARKETING_MODEL_KILL_ARABIC_OCR",
        alternates=("NAMAA-Space/Qari-OCR-0.4.0-VL-4B-Instruct (Apache-2.0)",),
    ),
}


def spec_for(role: ModelRole) -> ModelSpec:
    return SPECS[role]


def validate_registry() -> None:
    """Structural invariants; raises AssertionError on any drift."""
    assert set(SPECS) == set(ModelRole), "every role needs exactly one spec"
    brain, critic = SPECS[ModelRole.BRAIN], SPECS[ModelRole.CRITIC]
    assert brain.family != critic.family, "critic must be a different family"
    envs = [s.flag_env for s in SPECS.values()] + [s.kill_env for s in SPECS.values()]
    assert len(envs) == len(set(envs)), "flag/kill env names must be unique"
    for spec in SPECS.values():
        assert spec.pin and spec.model_id, f"{spec.role}: unpinned model"
        assert spec.quota.max_calls_per_day > 0, f"{spec.role}: quota must be positive"


def kill_switch_engaged(role: ModelRole, env: dict[str, str] | None = None) -> bool:
    """Global or per-model kill switch, consulted at call time."""
    environ = os.environ if env is None else env
    if environ.get(GLOBAL_KILL_ENV, "").strip().lower() in ("1", "true", "on"):
        return True
    return environ.get(spec_for(role).kill_env, "").strip().lower() in ("1", "true", "on")


def role_enabled(role: ModelRole, env: dict[str, str] | None = None) -> bool:
    """Default OFF. Only an explicit ``on`` enables; kill switch wins.

    An unrecognised value raises instead of silently meaning off while
    an operator believes the role is live (the v2_flags rule).
    """
    environ = os.environ if env is None else env
    if environ.get("AI_KILL_SWITCH", "").strip().lower() in ("1", "true", "on"):
        return False
    if env is None:
        # The v1 and v2 global kill switches stop every governed AI
        # surface; marketing models must not be the one surface they miss.
        try:
            from app.core.config import get_settings
            from app.core.v2_flags import kill_switch_engaged as _v2_kill

            if get_settings().ai_kill_switch or _v2_kill():
                return False
        except Exception:  # settings unavailable in pure unit contexts
            pass
    if kill_switch_engaged(role, environ):
        return False
    raw = environ.get(spec_for(role).flag_env, OFF).strip().lower()
    if raw not in (OFF, ON):
        raise ValueError(f"{spec_for(role).flag_env}={raw!r} is not one of off|on")
    return raw == ON
