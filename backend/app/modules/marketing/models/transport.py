"""Real model transports (APIs/serverless only, no local running).

Brain (GPT-6 Luna) goes through WaveSpeedAI OpenAI-compatible chat;
critic (Qwen 3.8 Flash, different family) goes through the Vercel AI
Gateway the system already uses.
Background goes to Nano Banana in production, or explicitly to the
Cloudflare Workers AI FLUX trial (Klein primary, Schnell backgrounds).
Cutout goes to a configured hosted endpoint only. Arabic OCR goes to
the Nuqta Lightning API only — unconfigured means fail-closed for both.

Every builder returns None when its flag is off or its credential is
absent, so callers say "not configured" honestly instead of faking a
reply. No model is ever swapped: ids come from the pinned registry.
"""

from __future__ import annotations

import base64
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
from app.modules.marketing.models.registry import (
    CLOUDFLARE_ACCOUNT_ID_ENV,
    CLOUDFLARE_WORKERS_AI_API_TOKEN_ENV,
    FLUX_BACKGROUND_MODEL_ID,
    FLUX_PRIMARY_MODEL_ID,
    IMAGE_PROVIDER_CLOUDFLARE_FLUX,
    IMAGE_PROVIDER_ENV,
    IMAGE_PROVIDER_NANO_BANANA,
    role_enabled,
)

_GATEWAY_BASE = "https://ai-gateway.vercel.sh/v1"
_WAVESPEED_BASE = "https://llm.wavespeed.ai/v1"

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
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"model": model_id, "messages": messages, "max_tokens": max_tokens},
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPStatusError as exc:
            # Status only: the body may echo request details and the key
            # must never travel into logs or merchant-facing errors.
            raise AdapterError(f"chat provider returned HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise AdapterError(f"chat provider unreachable ({type(exc).__name__})") from exc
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


def _flux_dimensions(aspect_ratio: str, resolution: str) -> tuple[int, int]:
    base = {"1K": 1024, "2K": 1536, "4K": 2048}.get(resolution, 1024)
    ratios = {"1:1": (1, 1), "4:5": (4, 5), "3:4": (3, 4), "9:16": (9, 16), "16:9": (16, 9)}
    rw, rh = ratios.get(aspect_ratio, (4, 5))
    if rw >= rh:
        return base, max(256, round(base * rh / rw / 16) * 16)
    return max(256, round(base * rw / rh / 16) * 16), base


def _extract_cloudflare_image(payload: object, content_type: str, raw: bytes) -> dict:
    """Normalize Workers AI image replies to the adapter contract."""
    if content_type.startswith("image/"):
        return {"image_base64": base64.b64encode(raw).decode(), "media_type": content_type}
    if isinstance(payload, dict):
        result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
        image = result.get("image") if isinstance(result, dict) else None
        if isinstance(image, str) and image:
            # Workers AI returns base64 JPEG for FLUX; sniff magic bytes
            # instead of mislabelling every image as PNG.
            try:
                head = base64.b64decode(image[:64], validate=False)
            except Exception:
                head = b""
            media_type = "image/png"
            if head.startswith(b"\xff\xd8\xff"):
                media_type = "image/jpeg"
            elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
                media_type = "image/webp"
            return {"image_base64": image, "media_type": media_type}
    raise ValueError("cloudflare flux: provider returned no image")


class CloudflareFluxTransport:
    """Cloudflare Workers AI FLUX trial transport.

    Klein 4B is the primary image model and requires multipart form
    data. Schnell is the fast background model and accepts JSON.
    Credentials are injected from secrets; absent credentials are
    handled by the builder as fail-closed ``None``.
    """

    primary_model_id = FLUX_PRIMARY_MODEL_ID
    background_model_id = FLUX_BACKGROUND_MODEL_ID

    def __init__(self, *, account_id: str, api_token: str, timeout: float = 120.0):
        self._account_id = account_id
        self._api_token = api_token
        self._timeout = timeout

    async def post_json(self, *, model_id: str, payload: dict) -> dict:
        if model_id not in (self.primary_model_id, self.background_model_id):
            raise ValueError(f"cloudflare flux: unpinned model {model_id!r}")
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("cloudflare flux: prompt is required")
        width, height = _flux_dimensions(
            str(payload.get("aspect_ratio") or "4:5"),
            str(payload.get("resolution") or "1K"),
        )
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/ai/run/{model_id}"
        headers = {"Authorization": f"Bearer {self._api_token}"}
        async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
            if model_id == self.primary_model_id:
                response = await client.post(
                    url,
                    headers=headers,
                    files={
                        "prompt": (None, prompt),
                        "width": (None, str(width)),
                        "height": (None, str(height)),
                    },
                )
            else:
                response = await client.post(
                    url,
                    headers=headers,
                    # Schnell rejects width/height (live 400 code 5006);
                    # its schema is prompt + steps only.
                    json={"prompt": prompt, "steps": 4},
                )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise AdapterError(
                    f"cloudflare flux: provider returned HTTP {exc.response.status_code}"
                ) from exc
        content_type = response.headers.get("content-type", "").split(";")[0].strip()
        parsed = None
        if content_type == "application/json":
            parsed = response.json()
        return _extract_cloudflare_image(parsed, content_type, response.content)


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
    so the API key can never end up riding in a URL. Plain ``http`` is
    rejected outside loopback: the ``X-API-Key`` header and the image
    must never travel unencrypted to the Lightning endpoint.
    """
    raw = (endpoint or "").strip()
    parts = urlsplit(raw)
    loopback = (parts.hostname or "") in ("localhost", "127.0.0.1", "::1")
    if not parts.netloc or not (parts.scheme == "https" or (parts.scheme == "http" and loopback)):
        raise ModelNotConfiguredError(
            "arabic_ocr: MARKETING_OCR_ENDPOINT must be an https base URL "
            "(or the full .../ocr URL); http is loopback-only"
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
    # WaveSpeed key only: never fall back to the gateway key, which
    # would send the wrong credential to llm.wavespeed.ai.
    key = os.environ.get("MARKETING_WAVESPEED_API_KEY", "") or os.environ.get(
        "WAVESPEED_API_KEY", ""
    )
    if not key:
        return None
    return BrainAdapter(
        GatewayChatTransport(api_key=key, base_url=_WAVESPEED_BASE),
        quota=_QUOTAS[ModelRole.BRAIN],
    )


def build_critic() -> CriticAdapter | None:
    if not role_enabled(ModelRole.CRITIC):
        return None
    key = _gateway_key()
    if not key:
        return None
    return CriticAdapter(GatewayChatTransport(api_key=key), quota=_QUOTAS[ModelRole.CRITIC])


def _cloudflare_flux_transport() -> CloudflareFluxTransport | None:
    account_id = os.environ.get(CLOUDFLARE_ACCOUNT_ID_ENV, "").strip()
    api_token = os.environ.get(CLOUDFLARE_WORKERS_AI_API_TOKEN_ENV, "").strip()
    if not account_id or not api_token:
        return None
    return CloudflareFluxTransport(account_id=account_id, api_token=api_token)


def build_flux_primary() -> BackgroundImageAdapter | None:
    """Primary trial image adapter: FLUX.2 Klein 4B, flag/shadow gated."""
    if not role_enabled(ModelRole.BACKGROUND_IMAGE):
        return None
    if os.environ.get(IMAGE_PROVIDER_ENV, "").strip().lower() != IMAGE_PROVIDER_CLOUDFLARE_FLUX:
        return None
    transport = _cloudflare_flux_transport()
    if transport is None:
        return None
    return BackgroundImageAdapter(
        transport,
        provider_override="cloudflare-workers-ai",
        model_id_override=FLUX_PRIMARY_MODEL_ID,
        quota=_QUOTAS[ModelRole.BACKGROUND_IMAGE],
    )


def build_background() -> BackgroundImageAdapter | None:
    if not role_enabled(ModelRole.BACKGROUND_IMAGE):
        return None
    provider = os.environ.get(IMAGE_PROVIDER_ENV, IMAGE_PROVIDER_NANO_BANANA).strip().lower()
    if provider == IMAGE_PROVIDER_CLOUDFLARE_FLUX:
        transport = _cloudflare_flux_transport()
        if transport is None:
            return None
        return BackgroundImageAdapter(
            transport,
            provider_override="cloudflare-workers-ai",
            model_id_override=FLUX_BACKGROUND_MODEL_ID,
            quota=_QUOTAS[ModelRole.BACKGROUND_IMAGE],
        )
    if provider != IMAGE_PROVIDER_NANO_BANANA:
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
