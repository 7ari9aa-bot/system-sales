"""Real model transports (APIs/serverless only, no local running).

Brain (Sonnet 5.5) and critic (GPT Luna 6, different family) go through
the Vercel AI Gateway the system already uses, OpenAI-compatible chat.
Background (Nano Banana) goes to the Gemini API. Cutout goes to a
configured hosted endpoint only. Arabic OCR goes to the Nuqta
Lightning API only — unconfigured means fail-closed for both.

Every builder returns None when its flag is off or its credential is
absent, so callers say "not configured" honestly instead of faking a
reply. No model is ever swapped: ids come from the pinned registry.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx

from app.modules.marketing.models.adapters import (
    OCR_DEFAULT_MODE,
    OCR_MODES,
    ArabicOcrAdapter,
    BackgroundImageAdapter,
    BrainAdapter,
    ChatReply,
    CriticAdapter,
    CutoutAdapter,
    QuotaTracker,
)
from app.modules.marketing.models.contracts import (
    AdapterError,
    ModelNotConfiguredError,
    ModelRole,
    Usage,
)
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
    """Cutout hosted endpoint (serverless), configured by env."""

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


_OCR_FILE_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
    "image/tiff": "tiff",
}


def nuqta_base_url(endpoint: str) -> str:
    """Normalise ``MARKETING_OCR_ENDPOINT`` to the API base URL.

    Both forms are accepted and mean the same thing: the base
    (``https://host`` or ``https://host/prefix``) and the full OCR
    URL (``https://host/ocr``). Anything ambiguous -- no scheme/host,
    credentials, query or fragment -- is rejected instead of guessed,
    so the API key can never end up riding in a URL.
    """
    raw = (endpoint or "").strip()
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ModelNotConfiguredError(
            "arabic_ocr: MARKETING_OCR_ENDPOINT must be an http(s) base URL or the full .../ocr URL"
        )
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ModelNotConfiguredError(
            "arabic_ocr: MARKETING_OCR_ENDPOINT must not carry credentials, query or fragment"
        )
    path = parts.path.rstrip("/")
    path = path.removesuffix("/ocr")
    return f"{parts.scheme}://{parts.netloc}{path}"


class NuqtaOcrTransport:
    """Nuqta Lightning OCR: ``POST /ocr`` multipart + ``GET /health``.

    Wire format (HAMED's Nuqta deployment): the image travels as the
    multipart ``file`` field with a ``mode`` form field (``fast`` =
    0.8B, ``accurate`` = 4B), authenticated by the ``X-API-Key``
    header -- not Bearer, not JSON/base64. ``/health`` is protected
    by the same header. The key is only ever sent in that header to
    the configured endpoint; errors report status only, never the
    key or the response body.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        mode: str = OCR_DEFAULT_MODE,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not (api_key or "").strip():
            raise ModelNotConfiguredError(
                "arabic_ocr: MARKETING_OCR_API_KEY is not configured; refusing to call"
            )
        normalised_mode = (mode or "").strip().lower()
        if normalised_mode not in OCR_MODES:
            raise ModelNotConfiguredError(
                f"arabic_ocr: MARKETING_OCR_MODE={mode!r} is not one of fast|accurate"
            )
        self._base_url = nuqta_base_url(endpoint)
        self._api_key = api_key.strip()
        self._mode = normalised_mode
        self._timeout = timeout
        self._transport = transport  # tests inject httpx.MockTransport

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def ocr_url(self) -> str:
        return f"{self._base_url}/ocr"

    @property
    def health_url(self) -> str:
        return f"{self._base_url}/health"

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def ocr(self, *, image_bytes: bytes, media_type: str) -> dict:
        extension = _OCR_FILE_EXTENSIONS.get((media_type or "").lower(), "bin")
        try:
            async with self._client() as client:
                response = await client.post(
                    self.ocr_url,
                    headers={"X-API-Key": self._api_key},
                    files={"file": (f"image.{extension}", image_bytes, media_type)},
                    data={"mode": self._mode},
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise AdapterError(
                f"ocr: Nuqta endpoint returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise AdapterError(f"ocr: Nuqta endpoint unreachable ({type(exc).__name__})") from exc
        except ValueError as exc:
            raise AdapterError("ocr: Nuqta endpoint returned non-JSON") from exc
        if not isinstance(payload, dict):
            raise AdapterError("ocr: Nuqta endpoint returned a non-object JSON")
        return payload

    async def health(self) -> dict:
        try:
            async with self._client() as client:
                response = await client.get(self.health_url, headers={"X-API-Key": self._api_key})
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise AdapterError(
                f"ocr health: Nuqta endpoint returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise AdapterError(
                f"ocr health: Nuqta endpoint unreachable ({type(exc).__name__})"
            ) from exc
        except ValueError as exc:
            raise AdapterError("ocr health: Nuqta endpoint returned non-JSON") from exc
        if not isinstance(payload, dict):
            raise AdapterError("ocr health: Nuqta endpoint returned a non-object JSON")
        return payload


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
    """Nuqta OCR adapter, or None while unconfigured (fail-closed).

    Flag ``MARKETING_MODEL_ARABIC_OCR`` defaults off; endpoint and key
    are both required. An invalid mode/endpoint raises
    ``ModelNotConfiguredError`` loudly instead of silently disabling
    a role an operator believes is live.
    """
    if not role_enabled(ModelRole.ARABIC_OCR):
        return None
    endpoint = os.environ.get("MARKETING_OCR_ENDPOINT", "").strip()
    api_key = os.environ.get("MARKETING_OCR_API_KEY", "").strip()
    if not endpoint or not api_key:
        return None
    return ArabicOcrAdapter(
        NuqtaOcrTransport(
            endpoint=endpoint,
            api_key=api_key,
            mode=os.environ.get("MARKETING_OCR_MODE", OCR_DEFAULT_MODE),
        ),
        quota=_QUOTAS[ModelRole.ARABIC_OCR],
    )
