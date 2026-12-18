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

import json
import logging
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: Segmented STT runs at the pipeline input rate (Silero's 16 kHz).
SAMPLE_RATE = 16000
TRANSCRIBE_TIMEOUT_SECONDS = 30.0
#: Longest speech segment handed to the provider in one request. VAD
#: that never sees silence (continuous noise, a stuck-open mic) would
#: otherwise grow Pipecat's segment buffer without bound on a 512 MB
#: box; at this cap the segment is flushed and a new one starts, so
#: the words are transcribed in pieces instead of accumulating.
MAX_SEGMENT_SECONDS = 25.0
#: Segments waiting for transcription while one is in flight. Each is
#: up to ~800 KB; past this the newest segment is refused with an
#: ErrorFrame (spoken to the caller) instead of queueing unboundedly
#: behind a slow provider.
MAX_QUEUED_SEGMENTS = 2
#: WAV ceiling at the client, defence in depth behind the segment cap
#: (25 s segment + pre-speech + trailing silence at 16 kHz PCM16).
MAX_SEGMENT_WAV_BYTES = 1024 * 1024
#: Transcript JSON ceiling: a segment's text is kilobytes. The body is
#: streamed and refused past this instead of being buffered whole into
#: a 512 MB workers process by a broken or hostile endpoint.
MAX_TRANSCRIPT_RESPONSE_BYTES = 256 * 1024
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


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
        parts = urlsplit(self.base_url)
        # The credential and the caller's voice travel to this URL:
        # https only, except a loopback endpoint that never leaves the
        # box. Plain http to a remote host would put both in cleartext.
        if parts.scheme != "https" and not (
            parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK_HOSTS
        ):
            return "AI_STT_BASE_URL must be an https URL; Pipecat voice is refused"
        if not parts.hostname:
            return "AI_STT_BASE_URL must be an https URL; Pipecat voice is refused"
        if parts.username or parts.password or parts.query or parts.fragment:
            return "AI_STT_BASE_URL must not carry credentials or a query"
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
        if len(wav) > MAX_SEGMENT_WAV_BYTES:
            raise SttUnavailable(f"STT segment of {len(wav)} bytes exceeds its size bound")
        import httpx

        started = time.perf_counter()
        try:
            async with (
                httpx.AsyncClient(
                    timeout=TRANSCRIBE_TIMEOUT_SECONDS,
                    follow_redirects=False,
                    transport=self.transport,
                ) as client,
                client.stream(
                    "POST",
                    f"{self.config.base_url}/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self.config.api_key}"},
                    files={
                        "file": ("segment.wav", wav, "audio/wav"),
                        "model": (None, self.config.model),
                        "language": (None, self.config.language),
                    },
                ) as response,
            ):
                if response.status_code != 200:
                    raise SttUnavailable(f"STT failed with HTTP {response.status_code}")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_TRANSCRIPT_RESPONSE_BYTES:
                        raise SttUnavailable(
                            "STT response exceeded its size bound "
                            f"({MAX_TRANSCRIPT_RESPONSE_BYTES} bytes)"
                        )
            text = str(json.loads(bytes(body)).get("text") or "").strip()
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
    """Wrap the client in Pipecat's ``SegmentedSTTService`` (lazy import).

    Bounded on a 512 MB box: a segment is flushed at
    :data:`MAX_SEGMENT_SECONDS` even if VAD never reports silence, the
    transcription queue holds at most :data:`MAX_QUEUED_SEGMENTS`
    waiting segments, and Pipecat's speech buffer itself is capped as
    a backstop. Every bound that bites is logged, and a refused
    segment surfaces as an ErrorFrame the caller hears about.
    """
    from pipecat.audio.speech_segment_buffer import SpeechSegmentBuffer
    from pipecat.frames.frames import (
        ErrorFrame,
        InputAudioRawFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.processors.frame_processor import FrameDirection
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
            # Backstop inside Pipecat's buffer (it keeps the last
            # max_secs); the flush below is what normally bounds a
            # segment, preserving the words instead of trimming them.
            self._speech_buffer = SpeechSegmentBuffer(max_secs=MAX_SEGMENT_SECONDS + 5.0)
            self._segment_speaking = False
            self._segment_bytes = 0

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if direction is not FrameDirection.DOWNSTREAM:
                return
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self._segment_speaking = True
                self._segment_bytes = 0
            elif isinstance(frame, VADUserStoppedSpeakingFrame):
                self._segment_speaking = False
                self._segment_bytes = 0
            elif isinstance(frame, InputAudioRawFrame) and self._segment_speaking:
                self._segment_bytes += len(frame.audio or b"")
                cap = int(MAX_SEGMENT_SECONDS * SAMPLE_RATE) * 2
                if self._segment_bytes >= cap:
                    # Continuous noise / a caller who never pauses:
                    # flush this segment for transcription and open
                    # the next one here, inside the service, so no
                    # synthetic VAD frame reaches the brain as a
                    # barge-in it never made.
                    logger.warning(
                        "voice.pipecat_stt_segment_split bytes=%s cap=%s",
                        self._segment_bytes,
                        cap,
                    )
                    self._segment_bytes = 0
                    await self._handle_user_stopped_speaking(VADUserStoppedSpeakingFrame())
                    await self._handle_user_started_speaking(VADUserStartedSpeakingFrame())

        async def _handle_user_stopped_speaking(self, frame):
            if self._segment_queue.qsize() >= MAX_QUEUED_SEGMENTS:
                # The provider is behind and segments are piling up:
                # refuse this one by name (the caller hears the STT
                # failure sentence) rather than queueing ~800 KB
                # segments without bound. The buffer is emptied and
                # the segment count unwound exactly as Pipecat does
                # for an empty segment.
                segment = self._speech_buffer.stop()
                if segment:
                    self._segment_count -= 1
                logger.warning(
                    "voice.pipecat_stt_segment_queue_full queued=%s cap=%s dropped_bytes=%s",
                    self._segment_queue.qsize(),
                    MAX_QUEUED_SEGMENTS,
                    len(segment),
                )
                await self.push_error("STT failed: transcription queue is full; segment refused")
                return
            await super()._handle_user_stopped_speaking(frame)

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
