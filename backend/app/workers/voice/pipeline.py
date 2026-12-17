"""One Pipecat pipeline per call: ears, the same brain, Sawtak's voice.

    caller PCM 24 kHz (relayed from the API socket)
      -> RNNoise filter (noise suppression; Krisp only if licensed later)
      -> resample 24 kHz -> 16 kHz (Silero's rate)
      -> Silero VAD (speech start/stop; barge-in source)
      -> segmented STT (AI_STT_* config, Arabic)
      -> brain processor: run_voice_turn via the shared turn runner —
         the SAME assistant, tools, memory and permissions as chat;
         voice contributes only the carrier
      -> Sawtak Arabi TTS (sentence by sentence, HTTP PCM streaming)
      -> answer PCM 24 kHz back over the relay

Pipecat is imported lazily inside :func:`build_call_session`: importing
this module (workers discovery does) never imports Pipecat, Silero,
RNNoise or onnxruntime. That only happens when a call opens with
``VOICE_RUNTIME=pipecat``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from app.workers.voice.sawtak_tts import SawtakClient, split_sentences
from app.workers.voice.stt import SttClient

logger = logging.getLogger(__name__)

#: Browser PCM rate in both directions (the existing socket contract).
WIRE_RATE = 24000
#: Silero VAD + segmented STT rate inside the pipeline.
PIPELINE_RATE = 16000

#: What the caller hears when the brain could not finish. A failure
#: announcement, not an answer: it claims no figure and promises no
#: retry — the owner decides whether to ask again. Silence after a
#: question is the failure users report as a dead agent.
FAILURE_SENTENCE = "عذرًا، تعذّر إتمام الإجابة الآن. يمكنك إعادة السؤال."
#: What the caller hears when transcription itself failed. Without it
#: an STT error is an ErrorFrame nobody speaks: the caller said
#: something, heard silence, and concludes the agent is dead.
STT_FAILURE_SENTENCE = "عذرًا، تعذّر سماع ما قلتَه الآن. يمكنك إعادة المحاولة."
#: Repeated transcription failures do not repeat the announcement
#: back-to-back; one spoken failure per window is information, a loop
#: of them is noise billed per sentence.
STT_FAILURE_COOLDOWN_SECONDS = 10.0

TurnRunner = Callable[..., Awaitable[str]]
AudioSink = Callable[[bytes], Awaitable[None]]


class PipecatCallSession:
    """A running pipeline plus the controls the relay can ask for."""

    def __init__(self, *, worker, runner, brain, session_id) -> None:
        self._worker = worker
        self._runner = runner
        self._brain = brain
        self._session_id = str(session_id)
        self._run_task: asyncio.Task | None = None
        self._started = asyncio.Event()
        self._closed = False

    async def start(self) -> None:
        """Start the pipeline and wait until it can take audio."""
        from pipecat.frames.frames import InputAudioRawFrame  # noqa: F401 - import probe

        @self._worker.event_handler("on_pipeline_started")
        async def _on_started(worker, frame):
            self._started.set()

        await self._runner.add_workers(self._worker)
        self._run_task = asyncio.create_task(self._runner.run(), name="pipecat-pipeline")
        await asyncio.wait_for(self._started.wait(), timeout=20.0)
        logger.info("voice.pipecat_pipeline_started session=%s", self._session_id)

    async def queue_audio(self, pcm: bytes) -> None:
        """Caller PCM16 24 kHz into the pipeline, in arrival order."""
        if self._closed:
            return
        from pipecat.frames.frames import InputAudioRawFrame

        await self._worker.queue_frame(
            InputAudioRawFrame(audio=pcm, sample_rate=WIRE_RATE, num_channels=1)
        )

    async def interrupt(self) -> None:
        """Barge-in: cancel the turn and the synthesis, keep listening."""
        if self._closed:
            return
        from pipecat.frames.frames import InterruptionFrame

        self._brain.cancel_turn()
        await self._worker.queue_frame(InterruptionFrame())

    async def handoff(self) -> None:
        """Silence the assistant for good; the human owns the call."""
        if self._closed:
            return
        self._brain.handoff()
        from pipecat.frames.frames import InterruptionFrame

        await self._worker.queue_frame(InterruptionFrame())

    async def close(self) -> None:
        """End the pipeline; in-flight synthesis is cancelled, not drained."""
        if self._closed:
            return
        self._closed = True
        self._brain.cancel_turn()
        with contextlib.suppress(Exception):
            await self._worker.cancel(reason="call closed")
        if self._run_task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(self._run_task, timeout=10.0)
            self._run_task = None
        logger.info("voice.pipecat_pipeline_closed session=%s", self._session_id)


def build_call_session(
    *,
    session_id,
    turn_runner: TurnRunner,
    send_audio: AudioSink,
    sawtak_client: SawtakClient,
    stt_client: SttClient,
) -> PipecatCallSession:
    """Assemble the pipeline. Imports Pipecat — call only for a real call."""
    from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
    from pipecat.audio.utils import create_stream_resampler
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams
    from pipecat.frames.frames import (
        CancelFrame,
        EndFrame,
        ErrorFrame,
        Frame,
        InputAudioRawFrame,
        InterruptionFrame,
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        LLMTextFrame,
        OutputAudioRawFrame,
        StartFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.worker import PipelineParams, PipelineWorker
    from pipecat.processors.audio.vad_processor import VADProcessor
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.workers.runner import WorkerRunner

    from app.workers.voice.sawtak_tts import build_sawtak_tts_service
    from app.workers.voice.stt import build_stt_service

    # Shared per-call marks: end-of-speech -> first answer audio (TTFA
    # for the whole turn, beside Sawtak's per-sentence TTFA).
    marks: dict[str, float | None] = {"transcript_at": None, "first_audio_ms": None}

    class InputProcessor(FrameProcessor):
        """RNNoise, then 24 kHz -> 16 kHz for Silero/STT."""

        def __init__(self) -> None:
            super().__init__()
            self._filter = RNNoiseFilter()
            self._filter_ready = False
            self._filter_failed = False
            self._resampler = create_stream_resampler()

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, StartFrame):
                try:
                    await self._filter.start(WIRE_RATE)
                    self._filter_ready = True
                except Exception:  # noqa: BLE001 - named, then unfiltered
                    # The unit probes RNNoise before accepting calls, so
                    # reaching here means it broke mid-flight: keep the
                    # call alive unfiltered and say so in the log.
                    self._filter_failed = True
                    logger.exception("voice.rnnoise_start_failed session=%s", session_id)
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, (EndFrame, CancelFrame)):
                with contextlib.suppress(Exception):
                    await self._filter.stop()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                audio = frame.audio
                if self._filter_ready and not self._filter_failed:
                    try:
                        audio = await self._filter.filter(audio)
                    except Exception:  # noqa: BLE001 - degrade, never drop the call
                        self._filter_failed = True
                        logger.exception("voice.rnnoise_filter_failed session=%s", session_id)
                if not audio:
                    return
                resampled = await self._resampler.resample(audio, WIRE_RATE, PIPELINE_RATE)
                if resampled:
                    await self.push_frame(
                        InputAudioRawFrame(
                            audio=resampled, sample_rate=PIPELINE_RATE, num_channels=1
                        ),
                        direction,
                    )
                return
            await self.push_frame(frame, direction)

    class BrainProcessor(FrameProcessor):
        """Transcript in, the assistant's answer out as speakable text.

        The turn itself is ``run_voice_turn`` through the shared runner
        from ``browser_call`` — same brain, tools, memory, permissions
        and thread as chat and as the GPT-Live path. This processor
        only carries: it never decides what the answer means.
        """

        def __init__(self) -> None:
            super().__init__()
            self._turn_task: asyncio.Task | None = None
            self._turn_number = 0
            self._speaking = False
            self._handed_off = False
            self._last_stt_failure_at = 0.0

        def cancel_turn(self) -> None:
            if self._turn_task is not None and not self._turn_task.done():
                self._turn_task.cancel()

        def handoff(self) -> None:
            # A human owns the call now: no further turn is run and no
            # further synthesis is billed for a conversation the
            # assistant no longer owns.
            self._handed_off = True
            self.cancel_turn()

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, VADUserStartedSpeakingFrame):
                # Barge-in: the caller talked over the answer. Cancel
                # the turn and tell TTS to stop synthesising now —
                # unconditionally, because synthesis/playback outlives
                # this processor's own speaking flag (audio is still
                # streaming or buffered in the browser after the text
                # frames were pushed). Interrupting an idle TTS is a
                # no-op; missing a live one bills speech nobody hears.
                logger.info("voice.pipecat_barge_in session=%s", session_id)
                self.cancel_turn()
                await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InterruptionFrame):
                self.cancel_turn()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, ErrorFrame) and direction is FrameDirection.DOWNSTREAM:
                # An upstream failure (transcription above all) must be
                # heard, not swallowed: speak the failure in فصحى,
                # rate-limited, unless a human owns the call. The frame
                # itself is not forwarded — TTS has nothing to do with it.
                logger.warning(
                    "voice.pipecat_upstream_error session=%s error=%s",
                    session_id,
                    getattr(frame, "error", frame),
                )
                now = time.monotonic()
                if (
                    not self._handed_off
                    and now - self._last_stt_failure_at >= STT_FAILURE_COOLDOWN_SECONDS
                ):
                    self._last_stt_failure_at = now
                    await self.push_frame(LLMFullResponseStartFrame())
                    await self.push_frame(LLMTextFrame(STT_FAILURE_SENTENCE + " "))
                    await self.push_frame(LLMFullResponseEndFrame())
                return
            if isinstance(frame, TranscriptionFrame) and direction is FrameDirection.DOWNSTREAM:
                if self._handed_off:
                    return
                text = (frame.text or "").strip()
                if text:
                    marks["transcript_at"] = time.perf_counter()
                    marks["first_audio_ms"] = None
                    self.cancel_turn()
                    self._turn_number += 1
                    self._turn_task = asyncio.create_task(
                        self._run_turn(text, self._turn_number), name="pipecat-turn"
                    )
                return
            await self.push_frame(frame, direction)

        async def _run_turn(self, transcript: str, turn_number: int) -> None:
            started = time.perf_counter()
            try:
                answer = await turn_runner(
                    transcript,
                    f"pipecat:{session_id}:{turn_number}:{uuid.uuid4().hex[:8]}",
                )
            except asyncio.CancelledError:
                logger.info("voice.pipecat_turn_cancelled session=%s", session_id)
                raise
            except Exception:  # noqa: BLE001 - spoken failure, never silence
                logger.exception("voice.pipecat_turn_failed session=%s", session_id)
                answer = ""
            sentences = split_sentences(answer or "") or [FAILURE_SENTENCE]
            logger.info(
                "voice.pipecat_turn session=%s chars=%s sentences=%s turn_ms=%s",
                session_id,
                len(answer or ""),
                len(sentences),
                int((time.perf_counter() - started) * 1000),
            )
            self._speaking = True
            try:
                await self.push_frame(LLMFullResponseStartFrame())
                for sentence in sentences:
                    await self.push_frame(LLMTextFrame(sentence + " "))
                await self.push_frame(LLMFullResponseEndFrame())
            finally:
                self._speaking = False

    class OutputProcessor(FrameProcessor):
        """Answer PCM to the relay; everything else ends here."""

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, OutputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                if frame.audio:
                    if marks["transcript_at"] is not None and marks["first_audio_ms"] is None:
                        marks["first_audio_ms"] = int(
                            (time.perf_counter() - marks["transcript_at"]) * 1000
                        )
                        logger.info(
                            "voice.pipecat_ttfa session=%s transcript_to_first_audio_ms=%s",
                            session_id,
                            marks["first_audio_ms"],
                        )
                    await send_audio(frame.audio)
                return
            await self.push_frame(frame, direction)

    brain = BrainProcessor()
    pipeline = Pipeline(
        [
            InputProcessor(),
            VADProcessor(
                vad_analyzer=SileroVADAnalyzer(
                    sample_rate=PIPELINE_RATE,
                    # stop_secs above Pipecat's 0.2 default: Egyptian
                    # Arabic pauses mid-sentence longer than that, and a
                    # cut turn costs a whole extra round.
                    params=VADParams(confidence=0.7, start_secs=0.2, stop_secs=0.4, min_volume=0.6),
                )
            ),
            build_stt_service(stt_client),
            brain,
            build_sawtak_tts_service(sawtak_client),
            OutputProcessor(),
        ]
    )
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=PIPELINE_RATE,
            audio_out_sample_rate=WIRE_RATE,
            enable_metrics=True,
        ),
        enable_rtvi=False,
        cancel_on_idle_timeout=False,
        idle_timeout_secs=None,
    )
    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    return PipecatCallSession(worker=worker, runner=runner, brain=brain, session_id=session_id)


def probe_audio_stack() -> str | None:
    """Why the Pipecat audio stack cannot run here, or None when it can.

    Importing Pipecat + Silero + RNNoise once at unit start turns a
    missing/broken native dependency into a refused call with a named
    reason, instead of a pipeline that dies after the caller said hello.
    """
    try:
        from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
        from pipecat.audio.vad.silero import SileroVADAnalyzer

        SileroVADAnalyzer(sample_rate=PIPELINE_RATE)
        RNNoiseFilter()
        # pyrnnoise is imported by the filter module; None means absent.
        from pipecat.audio.filters import rnnoise_filter

        if rnnoise_filter.RNNoise is None:
            return "pyrnnoise is not installed (pipecat-ai[rnnoise]); Pipecat voice is refused"
    except Exception as exc:  # noqa: BLE001 - the refusal names it
        return f"Pipecat audio stack unavailable: {type(exc).__name__}: {exc}"
    return None
