"""Arabic speech-to-text for the Pipecat unit: segmented, existing config.

The STT choice reuses what the product already configured for voice
notes — ``AI_STT_*`` (an OpenAI-compatible transcription endpoint,
``whisper-1`` by default, falling back to the primary AI provider) —
instead of inventing a second vendor decision inside a voice runtime.
Pipecat's ``SegmentedSTTService`` buffers exactly the speech Silero VAD
detected and hands each segment to :meth:`run_stt` as WAV; one HTTP
transcription per utterance, language pinned to Arabic so Egyptian
dialect is not misread as another language.

No credential resolves = the unit refuses the call up front (checked in
``service.py``), never a call that hears and cannot understand.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: Segmented STT runs at the pipeline input rate (Silero's 16 kHz).
SAMPLE_RATE = 16000
TRANSCRIBE_TIMEOUT_SECONDS = 30.0


class SttUnavailable(Exception):
    """Transcription cannot run; the reason carries no secret."""


@dataclass
class SttConfig:
    api_key: str = ""
    base_url: str = ""
    model: str = "whisper-1"
    language: str = "ar"

    @classmethod
    def from_settings(cls, settings) -> SttConfig:
        return cls(
            api_key=str(getattr(settings, "stt_api_key", "") or "").strip(),
            base_url=str(getattr(settings, "stt_base_url", "") or "").strip().rstrip("/"),
            model=str(getattr(settings, "ai_stt_model", "") or "whisper-1").strip(),
        )

    def refusal(self) -> str | None:
        if not self.api_key:
            return "no STT credential configured (AI_STT_API_KEY); Pipecat voice is refused"
        if not self.base_url:
            return "no STT base URL configured (AI_STT_BASE_URL); Pipecat voice is refused"
        return None


@dataclass
class SttClient:
    """One WAV segment in, one transcript out. Transport injectable."""

    config: SttConfig
    transport: object | None = None
    last_latency_ms: int | None = None

    async def transcribe_wav(self, wav: bytes) -> str:
        refusal = self.config.refusal()
        if refusal:
            raise SttUnavailable(refusal)
        import httpx

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=TRANSCRIBE_TIMEOUT_SECONDS,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    f"{self.config.base_url}/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self.config.api_key}"},
                    files={
                        "file": ("segment.wav", wav, "audio/wav"),
                        "model": (None, self.config.model),
                        "language": (None, self.config.language),
                    },
                )
            if response.status_code != 200:
                raise SttUnavailable(f"STT failed with HTTP {response.status_code}")
            text = str(response.json().get("text") or "").strip()
        except SttUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - named, never swallowed
            raise SttUnavailable(f"STT transport failed: {type(exc).__name__}") from exc
        finally:
            self.last_latency_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "voice.pipecat_stt chars=%s latency_ms=%s model=%s",
            len(text),
            self.last_latency_ms,
            self.config.model,
        )
        return text


def build_stt_service(client: SttClient):
    """Wrap the client in Pipecat's ``SegmentedSTTService`` (lazy import)."""
    from pipecat.frames.frames import ErrorFrame, TranscriptionFrame
    from pipecat.services.settings import STTSettings
    from pipecat.services.stt_service import SegmentedSTTService
    from pipecat.transcriptions.language import Language
    from pipecat.utils.time import time_now_iso8601

    class FihristSegmentedSTTService(SegmentedSTTService):
        def __init__(self) -> None:
            super().__init__(
                sample_rate=SAMPLE_RATE,
                settings=STTSettings(model=client.config.model, language=Language.AR_EG),
            )
            self._client = client

        async def run_stt(self, audio: bytes):
            try:
                text = await self._client.transcribe_wav(audio)
            except Exception as exc:  # noqa: BLE001 - surfaced as a frame
                yield ErrorFrame(error=f"STT failed: {exc}")
                return
            if text:
                yield TranscriptionFrame(
                    text=text,
                    user_id="",
                    timestamp=time_now_iso8601(),
                    language=Language.AR_EG,
                )

    return FihristSegmentedSTTService()
