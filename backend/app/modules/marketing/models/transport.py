"""Real model transports (APIs/serverless only, no local running).

Brain (Sonnet 5.5) and critic (GPT Luna 6, different family) go through
the Vercel AI Gateway the system already uses, OpenAI-compatible chat.
Background (Nano Banana) goes to the Gemini API. Cutout/OCR go to a
configured hosted endpoint only — unconfigured means fail-closed.

Every builder returns None when its flag is off or its credential is
absent, so callers say "not configured" honestly instead of faking a
reply. No model is ever swapped: ids come from the pinned registry.
"""

from __future__ import annotations

import os

import httpx

from app.modules.marketing.models.adapters import (
    ArabicOcrAdapter,
    BackgroundImageAdapter,
    BrainAdapter,
    ChatReply,
    CriticAdapter,
    CutoutAdapter,
    QuotaTracker,
)
from app.modules.marketing.models.contracts import ModelRole, Usage
from app.modules.marketing.models.registry import role_enabled

_GATEWAY_BASE = "https://ai-gateway.vercel.sh/v1"

# One quota tracker per role for the process. Builders run per request
# (chat route), so a fresh tracker per adapter meant the daily
# call/cost ceilings were never enforced in production wiring.
_QUOTAS: dict[ModelRole, QuotaTracker] = {role: QuotaTracker() for role in ModelRole}


class GatewayChatTransport:
    def __init__(self, *, api_key: str, base_url: str = _GATEWAY_BASE, timeout: float = 60.0):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def complete(self, *, model_id: str, messages: list[dict], max_tokens: int) -> ChatReply:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": model_id, "messages": messages, "max_tokens": max_tokens},
            )
            response.raise_for_status()
            payload = response.json()
        text = payload["choices"][0]["message"]["content"]
        usage = payload.get("usage") or {}
        return ChatReply(
            text=text,
            usage=Usage(
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
            ),
        )


class GeminiMediaTransport:
    """Nano Banana background generation via the Gemini API."""

    def __init__(self, *, api_key: str, timeout: float = 120.0):
        self._api_key = api_key
        self._timeout = timeout

    async def post_json(self, *, model_id: str, payload: dict) -> dict:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_id}:generateContent",
                headers={"x-goog-api-key": self._api_key},
                json=payload,
            )
            response.raise_for_status()
            return response.json()


class HostedEndpointTransport:
    """Cutout/OCR hosted endpoint (serverless), configured by env."""

    def __init__(self, *, endpoint: str, api_key: str = "", timeout: float = 120.0):
        self._endpoint = endpoint
        self._api_key = api_key
        self._timeout = timeout

    async def post_json(self, *, model_id: str, payload: dict) -> dict:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                self._endpoint, headers=headers, json={"model": model_id, **payload}
            )
            response.raise_for_status()
            return response.json()


def _gateway_key() -> str:
    from app.core.config import get_settings

    settings = get_settings()
    return (
        os.environ.get("MARKETING_GATEWAY_API_KEY", "")
        or getattr(settings, "gpt_live_api_key", "")
        or settings.ai_api_key_primary
    )


def build_brain() -> BrainAdapter | None:
    if not role_enabled(ModelRole.BRAIN):
        return None
    key = _gateway_key()
    if not key:
        return None
    return BrainAdapter(GatewayChatTransport(api_key=key), quota=_QUOTAS[ModelRole.BRAIN])


def build_critic() -> CriticAdapter | None:
    if not role_enabled(ModelRole.CRITIC):
        return None
    key = _gateway_key()
    if not key:
        return None
    return CriticAdapter(GatewayChatTransport(api_key=key), quota=_QUOTAS[ModelRole.CRITIC])


def build_background() -> BackgroundImageAdapter | None:
    if not role_enabled(ModelRole.BACKGROUND_IMAGE):
        return None
    key = os.environ.get("MARKETING_GEMINI_API_KEY", "")
    if not key:
        return None
    return BackgroundImageAdapter(
        GeminiMediaTransport(api_key=key), quota=_QUOTAS[ModelRole.BACKGROUND_IMAGE]
    )


def build_cutout() -> CutoutAdapter | None:
    if not role_enabled(ModelRole.PRODUCT_CUTOUT):
        return None
    endpoint = os.environ.get("MARKETING_CUTOUT_ENDPOINT", "")
    if not endpoint:
        return None
    return CutoutAdapter(
        HostedEndpointTransport(
            endpoint=endpoint, api_key=os.environ.get("MARKETING_CUTOUT_API_KEY", "")
        ),
        quota=_QUOTAS[ModelRole.PRODUCT_CUTOUT],
    )


def build_ocr() -> ArabicOcrAdapter | None:
    if not role_enabled(ModelRole.ARABIC_OCR):
        return None
    endpoint = os.environ.get("MARKETING_OCR_ENDPOINT", "")
    if not endpoint:
        return None
    return ArabicOcrAdapter(
        HostedEndpointTransport(
            endpoint=endpoint, api_key=os.environ.get("MARKETING_OCR_API_KEY", "")
        ),
        quota=_QUOTAS[ModelRole.ARABIC_OCR],
    )
