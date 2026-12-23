"""Spec §35-36 — Voice architecture: STT (Speech-to-Text) + TTS (Text-to-Speech).

Voice messages are a first-class input channel: a customer sends a voice
note on WhatsApp, and the system must:

1. Transcribe it (STT) — so the AI agent can reason about the content
   without a human listening to every voice note.
2. Optionally synthesize a spoken reply (TTS) — so the AI agent can reply
   with a voice note instead of text, which is the natural modality for
   a customer who sent voice.

This module provides the VoiceService with:
- `transcribe()`: send an audio attachment to a STT provider, store the
  transcript text on the Attachment row, and return it.
- `synthesize()`: send text to a TTS provider, store the resulting audio,
  and return a storage key that can be sent as a media message.

Design rules (§36):
- STT is ALWAYS behind the AI budget gate — transcription costs money.
- The transcript is stored on the Attachment row (transcription_status +
  transcript_text), not as a separate message — it is metadata on the voice
  message, not a message itself.
- TTS output is an Attachment on the OUTBOUND message, linked to the text
  message that generated it.
- A provider failure is best-effort: the voice note is still delivered as
  audio; only the transcript is missing. This mirrors the media pipeline's
  "media is a bonus" rule.

The STT/TTS provider is pluggable. The default implementation uses the AI
gateway's chat() with a whisper-like model alias; a future task would plug
in a dedicated STT/TTS provider (OpenAI Whisper, Google Speech-to-Text).
"""

from __future__ import annotations

import base64
import logging
import struct
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError
from app.modules.conversations.models import Attachment

logger = logging.getLogger(__name__)

# A voice note with no reported duration is estimated at a minute.
_STT_FALLBACK_SECONDS = 60


class STTProvider(Protocol):
    """Speech-to-Text provider port."""

    async def transcribe(
        self,
        *,
        audio_storage_key: str,
        mime_type: str,
        language: str | None = None,
    ) -> str:
        """Return the transcript text for the given audio."""
        ...


class TTSProvider(Protocol):
    """Text-to-Speech provider port."""

    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        language: str | None = None,
    ) -> tuple[bytes, str]:
        """Return (audio_bytes, mime_type) for the given text."""
        ...


@dataclass(slots=True, frozen=True)
class TranscriptResult:
    """The result of a transcription."""

    text: str
    language: str | None
    duration_seconds: float | None = None


@dataclass(slots=True, frozen=True)
class SynthesisResult:
    """The result of a TTS synthesis."""

    audio_bytes: bytes
    mime_type: str
    storage_key: str | None = None  # set by the caller after storing


class OpenAIWhisperSTTProvider:
    """§35: STT provider using an OpenAI-compatible transcription endpoint.

    Reads its credential, base URL and model from settings
    (`AI_STT_*`, falling back to the primary AI provider). If no credential
    resolves, the provider raises on first call — VoiceService catches it and
    marks the attachment as failed, preserving the "best-effort" rule.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model = model

    async def transcribe(
        self,
        *,
        audio_storage_key: str,
        mime_type: str,
        language: str | None = None,
    ) -> str:
        import httpx

        from app.core.config import get_settings

        settings = get_settings()
        key = self._api_key or settings.stt_api_key
        if not key:
            raise RuntimeError(
                "no STT credential configured — set AI_STT_API_KEY or AI_API_KEY_PRIMARY"
            )
        base_url = self._base_url or settings.stt_base_url
        model = self._model or settings.ai_stt_model

        # Fetch the audio from storage
        from app.core.storage import get_storage

        storage = get_storage()
        audio_bytes = await storage.get(audio_storage_key)

        async with httpx.AsyncClient(timeout=60.0) as client:
            files = {
                "file": ("audio", audio_bytes, mime_type or "audio/mpeg"),
                "model": (None, model),
            }
            if language:
                files["language"] = (None, language)
            resp = await client.post(
                f"{base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {key}"},
                files=files,
            )
            resp.raise_for_status()
            return resp.json().get("text", "")


#: The Vercel AI Gateway host. It has NO REST ``/audio/speech`` (probed
#: live 2026-12-07: every ``/v1/audio/*`` path 404s); its speech API is the
#: AI SDK v4 ``speech-model`` endpoint — model in the ``ai-model-id``
#: header, ``text`` in the body, audio base64 in the JSON reply. Voice
#: previews migrated in round 3; this general client was the queued
#: follow-up and posted to the dead path whenever TTS resolved through
#: the voice gateway (the production default).
_GATEWAY_HOST = "ai-gateway.vercel.sh"
_GATEWAY_SPEECH_MODEL_URL = "https://ai-gateway.vercel.sh/v4/ai/speech-model"
_GATEWAY_PROTOCOL_VERSION = "0.0.1"
_SPEECH_MODEL_SPEC_VERSION = "4"
#: The gateway streams raw PCM16 mono at 24 kHz; the WAV wrapper must say so.
_GATEWAY_PCM_RATE = 24000


def _pcm16_to_wav(pcm: bytes) -> bytes:
    """Wrap raw PCM16 mono in a WAV header players/channels accept.

    Labelling raw PCM ``audio/mpeg`` would send the customer a file no
    player can decode — the container must tell the truth.
    """
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        1,  # mono
        _GATEWAY_PCM_RATE,
        _GATEWAY_PCM_RATE * 2,
        2,  # block align
        16,  # bits per sample
        b"data",
        len(pcm),
    )
    return header + pcm


class OpenAITTSProvider:
    """§36: TTS provider — gateway v4 speech-model, or OpenAI-shaped vendor.

    Reads its credential, base URL, model and voice from settings (`AI_TTS_*`,
    falling back to the voice gateway, then the primary AI provider).
    Returns (audio_bytes, mime_type). An operator who configured their own
    ``AI_TTS_*`` vendor keeps the OpenAI ``/audio/speech`` shape; only the
    gateway host takes the v4 path, because only the gateway lacks the
    REST endpoint.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model = model

    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        language: str | None = None,
    ) -> tuple[bytes, str]:
        import httpx

        from app.core.config import get_settings

        settings = get_settings()
        key = self._api_key or settings.tts_api_key
        if not key:
            raise RuntimeError(
                "no TTS credential configured — set AI_TTS_API_KEY or AI_API_KEY_PRIMARY"
            )
        base_url = (self._base_url or settings.tts_base_url).rstrip("/")
        model = self._model or settings.tts_model
        resolved_voice = voice or settings.ai_tts_voice

        if urlsplit(base_url).hostname == _GATEWAY_HOST:
            return await self._synthesize_via_gateway(
                key=key, model=model, text=text, voice=resolved_voice
            )

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base_url}/audio/speech",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "input": text,
                    "voice": resolved_voice,
                },
            )
            resp.raise_for_status()
            if not resp.content:
                raise RuntimeError("TTS provider returned no audio")
            return resp.content, "audio/mpeg"

    async def _synthesize_via_gateway(
        self, *, key: str, model: str, text: str, voice: str
    ) -> tuple[bytes, str]:
        """One synthesis through the gateway's v4 ``speech-model`` endpoint.

        Mirrors the voice-preview client (``_gateway_speech_pcm``): ``pcm``
        first, one ``wav`` retry when the gateway refuses the format, and
        a WAV container either way so the mime type is honest. A voice the
        speech model does not speak (the 32 GPT-Live-only voices) fails
        loudly here and ``VoiceService`` falls back to text — it is never
        faked with a different voice.
        """
        import httpx

        headers = {
            "Authorization": f"Bearer {key}",
            "ai-gateway-protocol-version": _GATEWAY_PROTOCOL_VERSION,
            "ai-model-id": model,
            "ai-speech-model-specification-version": _SPEECH_MODEL_SPEC_VERSION,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            for output_format in ("pcm", "wav"):
                resp = await client.post(
                    _GATEWAY_SPEECH_MODEL_URL,
                    headers=headers,
                    json={"text": text, "voice": voice, "outputFormat": output_format},
                )
                if resp.status_code == 400 and output_format == "pcm":
                    if "format" in (getattr(resp, "text", "") or "").lower():
                        continue
                resp.raise_for_status()
                audio = base64.b64decode(resp.json()["audio"], validate=True)
                # Silence is not a sample: all-zero PCM wrapped in a WAV
                # header reads as success and plays as nothing.
                pcm = audio[44:] if audio[:4] == b"RIFF" else audio
                if not pcm or not any(pcm):
                    raise RuntimeError("gateway speech-model returned silence")
                if audio[:4] == b"RIFF":
                    return audio, "audio/wav"
                return _pcm16_to_wav(audio), "audio/wav"
        raise RuntimeError("gateway speech-model refused every output format")


def get_default_stt_provider() -> STTProvider | None:
    """§35: the default STT provider, or None when no credential resolves.

    None is a real state (voice stays off) and the caller logs it; it must not
    be the state a misconfigured deployment lands in BY ACCIDENT, which is what
    reading a non-existent setting produced.
    """
    from app.core.config import get_settings

    settings = get_settings()
    if settings.stt_api_key:
        return OpenAIWhisperSTTProvider(
            api_key=settings.stt_api_key, base_url=settings.stt_base_url
        )
    return None


def get_default_tts_provider() -> TTSProvider | None:
    """§36: the default TTS provider, or None when no credential resolves."""
    from app.core.config import get_settings

    settings = get_settings()
    if settings.tts_api_key:
        return OpenAITTSProvider(api_key=settings.tts_api_key, base_url=settings.tts_base_url)
    return None


def omni_audio_format(mime_type: str | None) -> str | None:
    """The input_audio formats verified for Qwen Omni.

    WhatsApp voice notes arrive as Ogg/Opus. Qwen Omni accepts Ogg audio as
    base64 in the OpenAI-compatible `input_audio` part (live-verified); WAV
    and MP3 are also supported. Unknown containers must NOT be mislabeled —
    the caller falls back to STT or asks for a resend instead.
    """
    normalized = (mime_type or "").split(";", 1)[0].strip().lower()
    return {
        "audio/ogg": "ogg",
        "audio/opus": "ogg",
        "application/ogg": "ogg",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/mpeg": "mp3",
        "audio/mp3": "mp3",
    }.get(normalized)


class VoiceService:
    """§35-36: voice transcription and synthesis."""

    # Default language for STT/TTS — ar (Arabic) is the deployment default.
    # A per-tenant override would be a future task.
    DEFAULT_LANGUAGE = "ar"

    @staticmethod
    async def transcribe(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        attachment_id: uuid.UUID,
        stt_provider: STTProvider | None = None,
        language: str | None = None,
    ) -> TranscriptResult:
        """§35: transcribe an audio attachment.

        Updates the Attachment's transcription_status and transcript fields.
        Idempotent: if already transcribed, returns the existing transcript.
        """
        attachment = (
            await session.execute(
                select(Attachment).where(
                    Attachment.tenant_id == tenant_id,
                    Attachment.id == attachment_id,
                )
            )
        ).scalar_one_or_none()
        if attachment is None:
            raise NotFoundError("attachment not found")

        # Idempotent: already transcribed
        if attachment.transcription_status == "completed":
            return TranscriptResult(
                text=attachment.transcript_text or "",
                language=attachment.language,
            )

        # NOTE: "pending" here means QUEUED by ingest, not "another worker is
        # mid-flight" — that race is prevented one layer up (conversation lease
        # + the ProcessedEvent inbox in the worker), so this is the normal
        # do-the-work state. Bailing on it would leave every real voice note
        # pending forever.

        # Check the attachment is audio
        mime = (attachment.mime_type or "").lower()
        if not mime.startswith("audio/"):
            raise ValidationError(
                f"attachment is not audio (mime={mime})",
                details={"mime_type": mime},
            )

        if attachment.storage_key is None:
            raise ValidationError("attachment has no durable storage key — cannot transcribe")

        from app.core.config import get_settings

        if getattr(get_settings(), "ai_kill_switch", False):
            # v1 kill switch: no STT spend; same degraded shape as no
            # provider configured (failed mark, empty transcript).
            attachment.transcription_status = "failed"
            await session.flush()
            logger.warning(
                "voice.stt_kill_switch tenant=%s attachment=%s", tenant_id, attachment_id
            )
            return TranscriptResult(text="", language=None)

        # Mark as in-progress
        attachment.transcription_status = "pending"
        await session.flush()

        try:
            if stt_provider is None:
                # §35: try the default provider (OpenAI Whisper) before giving up
                stt_provider = get_default_stt_provider()

            if stt_provider is None:
                # No provider configured — mark as failed, don't crash
                attachment.transcription_status = "failed"
                await session.flush()
                logger.warning(
                    "voice.stt_no_provider tenant=%s attachment=%s",
                    tenant_id,
                    attachment_id,
                )
                return TranscriptResult(text="", language=None)

            text = await stt_provider.transcribe(
                audio_storage_key=attachment.storage_key,
                mime_type=mime,
                language=language or VoiceService.DEFAULT_LANGUAGE,
            )

            attachment.transcription_status = "completed"
            attachment.language = language or VoiceService.DEFAULT_LANGUAGE
            attachment.transcript_text = text
            await session.flush()

            return TranscriptResult(
                text=text,
                language=attachment.language,
            )
        except Exception as exc:
            attachment.transcription_status = "failed"
            await session.flush()
            logger.exception(
                "voice.stt_failed tenant=%s attachment=%s error=%s",
                tenant_id,
                attachment_id,
                type(exc).__name__,
            )
            return TranscriptResult(text="", language=None)

    @staticmethod
    async def synthesize(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        text: str,
        tts_provider: TTSProvider | None = None,
        voice: str | None = None,
        language: str | None = None,
    ) -> SynthesisResult | None:
        """§36: synthesize speech from text.

        Returns the audio bytes + mime type. The caller is responsible for
        storing the bytes and sending them as a media message. Returns None
        if no TTS provider is configured (the text message is sent as-is).
        """
        if not text or not text.strip():
            raise ValidationError("text must not be empty")

        from app.core.config import get_settings

        if getattr(get_settings(), "ai_kill_switch", False):
            # v1 kill switch: no TTS spend; text-only, like no provider.
            logger.warning("voice.tts_kill_switch tenant=%s", tenant_id)
            return None

        if tts_provider is None:
            # §36: try the configured default before giving up, exactly as
            # transcribe() does for STT. Without this a caller passing no
            # provider got silence even on a fully configured deployment.
            tts_provider = get_default_tts_provider()

        if tts_provider is None:
            logger.warning(
                "voice.tts_no_provider tenant=%s — text will be sent as text only",
                tenant_id,
            )
            return None

        try:
            audio_bytes, mime_type = await tts_provider.synthesize(
                text=text,
                voice=voice,
                language=language or VoiceService.DEFAULT_LANGUAGE,
            )
            return SynthesisResult(
                audio_bytes=audio_bytes,
                mime_type=mime_type,
                storage_key=None,  # caller stores and sets this
            )
        except Exception as exc:
            logger.exception(
                "voice.tts_failed tenant=%s error=%s",
                tenant_id,
                type(exc).__name__,
            )
            return None


def stt_cost_estimate(attachment: Attachment) -> Decimal:
    """§36: what this transcription is expected to cost, for the budget gate.

    Whisper is billed per minute of audio, so the attachment's own duration is
    the estimate. A missing duration is charged as a full minute — over-estimating
    holds budget, which is the safe direction for a cap.
    """
    from app.core.config import get_settings

    rate = Decimal(str(get_settings().ai_stt_cost_per_minute))
    seconds = attachment.duration or _STT_FALLBACK_SECONDS
    return (rate * Decimal(seconds) / Decimal(60)).quantize(Decimal("0.0001"))


__all__ = [
    "STTProvider",
    "TTSProvider",
    "TranscriptResult",
    "SynthesisResult",
    "VoiceService",
    "stt_cost_estimate",
]
