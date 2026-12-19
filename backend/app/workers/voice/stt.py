"""Deepgram streaming speech-to-text for the Pipecat unit.

HAMED chose Deepgram for live-call ears on 2026-12-18. This module is
only the reviewed configuration and the lazy construction of Pipecat's
official ``DeepgramSTTService``; it deliberately does not implement a
second WebSocket client.

The privacy posture is fixed in code, not left to an operator toggle:

* Nova-3 with Egyptian Arabic (``ar-EG``) is the only model/language
  this runtime may open.
* The EU endpoint is the only endpoint. Deepgram documents that the
  global endpoint has no data-residency guarantee, while requests to
  ``api.eu.deepgram.com`` are processed/stored in the EU and do not
  fall back outside it.
* ``mip_opt_out=True`` is hard-coded on every connection. Without it,
  Deepgram's Model Improvement Program retains audio/transcripts for
  model improvement; with it, retention is limited to processing.
  Request metadata/usage logs still exist under Deepgram's terms, and
  no DPA is recorded in the egress policy, so this remains a
  merchant-assistant trial basis — not approval to widen to customer
  PII or payment data.

No key, or a model/language/endpoint outside that record, refuses the
call before it opens. Voice notes keep their separate ``AI_STT_*``
path; only the Pipecat live runtime stops falling back to it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

#: Deepgram receives the pipeline's 16 kHz PCM16 mono caller audio.
SAMPLE_RATE = 16000
DEEPGRAM_EU_BASE_URL = "https://api.eu.deepgram.com"
DEEPGRAM_MODEL = "nova-3"
DEEPGRAM_LANGUAGE = "ar-EG"
#: Deepgram endpointing sensitivity. Pipecat decides the turn boundary
#: (Silero VAD + Smart Turn, which then triggers Deepgram's Finalize);
#: 300 ms lets Deepgram finalise chunks inside a pause without cutting
#: Egyptian mid-sentence pauses short. ``utterance_end_ms`` is
#: deliberately NOT set: Pipecat 1.18's Deepgram service ignores
#: UtteranceEnd messages, so it would be dead configuration, not a
#: safety net — the safety net is the brain's finalize timeout after
#: the VAD stop reaches it.
ENDPOINTING_MS = 300
#: Keyterm prompting (Nova-3): the apparel/shop vocabulary a merchant
#: actually says, boosted at inference time so «مقاس لارج» and «مرتجع»
#: survive Egyptian pronunciation instead of landing as near-sounding
#: words. Domain words only — no names, no customer data, nothing
#: tenant-specific travels in the connection parameters.
KEYTERMS = (
    "ملابس",
    "فستان",
    "قميص",
    "بنطلون",
    "جاكيت",
    "تيشيرت",
    "بلوزة",
    "جيبة",
    "عباية",
    "مقاس",
    "مقاسات",
    "لارج",
    "ميديم",
    "سمول",
    "إكس لارج",
    "كاشير",
    "فاتورة",
    "مخزون",
    "مورد",
    "خصم",
    "مرتجع",
    "مرتجعات",
    "استبدال",
    "مبيعات",
    "إيرادات",
    "أرباح",
    "فرع",
    "فروع",
    "جنيه",
    "قطعة",
    "قطع",
    "صنف",
    "أصناف",
    "طلبية",
    "شحنة",
)


class DeepgramUnavailable(Exception):
    """Deepgram cannot be constructed; the reason carries no secret."""


@dataclass(frozen=True)
class DeepgramConfig:
    """Reviewed Deepgram settings; the key never appears in a repr."""

    api_key: str = field(default="", repr=False)
    base_url: str = DEEPGRAM_EU_BASE_URL
    model: str = DEEPGRAM_MODEL
    language: str = DEEPGRAM_LANGUAGE

    @classmethod
    def from_settings(cls, settings) -> DeepgramConfig:
        return cls(
            api_key=str(getattr(settings, "deepgram_api_key", "") or "").strip(),
            base_url=str(getattr(settings, "deepgram_base_url", "") or DEEPGRAM_EU_BASE_URL)
            .strip()
            .rstrip("/"),
            model=str(getattr(settings, "deepgram_model", "") or DEEPGRAM_MODEL).strip(),
            language=str(getattr(settings, "deepgram_language", "") or DEEPGRAM_LANGUAGE).strip(),
        )

    def refusal(self) -> str | None:
        """Why this config may not open a call, or None when it may."""
        if not self.api_key:
            return "DEEPGRAM_API_KEY is not set (secret store); Pipecat voice is refused"
        if self.model != DEEPGRAM_MODEL:
            return (
                f"DEEPGRAM_MODEL={self.model!r} is not on the Deepgram egress "
                "allowlist; Pipecat voice is refused"
            )
        if self.language != DEEPGRAM_LANGUAGE:
            return (
                f"DEEPGRAM_LANGUAGE={self.language!r} is not the reviewed "
                "Egyptian Arabic setting; Pipecat voice is refused"
            )
        if self.base_url.rstrip("/") != DEEPGRAM_EU_BASE_URL:
            return (
                "DEEPGRAM_BASE_URL must be the Deepgram EU endpoint "
                f"({DEEPGRAM_EU_BASE_URL}); Pipecat voice is refused"
            )
        from app.modules.voice.security.data_egress import DataClass, decide

        verdict = decide(
            provider="deepgram",
            data_class=DataClass.INTERNAL,
            region="eu",
            model=self.model,
        )
        if not verdict.allowed:
            return f"Deepgram egress refused: {verdict.reason}; Pipecat voice is refused"
        return None


def build_deepgram_stt_service(config: DeepgramConfig, *, service_factory=None):
    """Build Pipecat's official Deepgram STT service (lazy import).

    ``service_factory`` is the test seam: CI injects a fake processor
    and never opens a Deepgram connection. Production passes None and
    gets ``pipecat.services.deepgram.stt.DeepgramSTTService``.

    Interim results are on (first-transcript latency is observable and
    the brain's barge-in word count reads them), punctuation and
    numerals are on (prices, quantities and invoice numbers are the
    merchant's questions), keyterms boost the apparel/shop vocabulary,
    smart formatting stays off so spoken words are not rewritten, and
    caller audio is not passed downstream — nothing after STT needs it.
    """
    refusal = config.refusal()
    if refusal:
        raise DeepgramUnavailable(refusal)

    if service_factory is None:
        from pipecat.services.deepgram.stt import DeepgramSTTService as service_factory

    settings = service_factory.Settings(
        model=config.model,
        language=config.language,
        interim_results=True,
        endpointing=ENDPOINTING_MS,
        keyterm=list(KEYTERMS),
        punctuate=True,
        numerals=True,
        smart_format=False,
    )
    service = service_factory(
        api_key=config.api_key,
        base_url=config.base_url.rstrip("/"),
        sample_rate=SAMPLE_RATE,
        mip_opt_out=True,
        audio_passthrough=False,
        settings=settings,
    )
    if service_factory.__module__.startswith("pipecat."):
        _verify_eu_client(service)
    logger.info(
        "voice.pipecat_stt_config provider=deepgram model=%s language=%s region=eu "
        "mip_opt_out=true endpointing_ms=%s keyterms=%s",
        config.model,
        config.language,
        ENDPOINTING_MS,
        len(KEYTERMS),
    )
    return service


def _verify_eu_client(service) -> None:
    """Fail closed if Pipecat fell back to Deepgram's global endpoint.

    Pipecat's Deepgram service catches custom-base-url construction
    failures and silently falls back to the default (global) client.
    That would break the EU-only egress record while looking healthy,
    so the constructed client's environment is checked here and any
    non-EU or unverifiable endpoint refuses the call before audio
    flows. The check reads only endpoint URLs, never the key.
    """
    client = getattr(service, "_client", None)
    wrapper = getattr(client, "_client_wrapper", None)
    get_environment = getattr(wrapper, "get_environment", None)
    environment = get_environment() if callable(get_environment) else None
    base = getattr(environment, "base", None)
    production = getattr(environment, "production", None)
    if base != DEEPGRAM_EU_BASE_URL or production != "wss://api.eu.deepgram.com":
        raise DeepgramUnavailable(
            f"Deepgram client is not on the EU endpoint (base={base!r}); Pipecat voice is refused"
        )
