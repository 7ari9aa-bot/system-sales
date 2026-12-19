"""One Pipecat pipeline per call: ears, the same brain, Sawtak's voice.

    caller PCM 24 kHz (relayed from the API socket)
      -> RNNoise filter (noise suppression; Krisp only if licensed later)
      -> resample 24 kHz -> 16 kHz (Silero's rate)
      -> Silero VAD (speech start/stop; barge-in source)
      -> Deepgram streaming STT (Nova-3, Egyptian Arabic, EU endpoint)
      -> brain processor: run_voice_turn via the shared turn runner —
         the SAME assistant, tools, memory and permissions as chat;
         voice contributes only the carrier
      -> Sawtak Arabi TTS (sentence by sentence, HTTP PCM streaming)
      -> answer PCM 24 kHz back over the relay

Pipecat is imported lazily inside :func:`build_call_session`: importing
this module (workers discovery does) never imports Pipecat, Silero,
RNNoise or onnxruntime. That only happens when a call opens with
``VOICE_RUNTIME=pipecat``.

Provider failures travel UPSTREAM in Pipecat: an ``ErrorFrame`` from
the STT or TTS service never reaches a downstream processor, so the
brain cannot be where failures are handled. They land on the worker's
``on_pipeline_error`` event with the originating processor attached —
that handler is the one place that speaks an STT failure to the
caller and ends the call by name when Sawtak itself fails.

Answer audio is paced in real time (20 ms frames) out of a bounded
queue, and barge-in/handoff/close flush that queue and send a
``playback_stop`` control frame, so audio already scheduled in the
browser is silenced instead of playing out over the caller.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from app.workers.voice.sawtak_tts import SawtakClient, split_sentences
from app.workers.voice.stt import DeepgramConfig

logger = logging.getLogger(__name__)

#: Browser PCM rate in both directions (the existing socket contract).
WIRE_RATE = 24000
#: Silero VAD + Deepgram STT rate inside the pipeline.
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
#: The first sound of a Pipecat call. A silent open reads as a broken
#: call (HAMED, 2026-12-18: «مفيش صوت»): the caller must hear that the
#: assistant is present and be invited to speak, exactly as the
#: GPT-Live path greets on open. Gender-neutral فصحى, so it stays true
#: whichever Sawtak voice the operator selected.
GREETING_SENTENCE = "أهلًا بك في فهرست. تفضّل بسؤالك."
#: If Deepgram never confirms finalization after VAD stop, pending
#: final chunks flush as one turn after this bound instead of being
#: silently discarded by the next speech start. Finalization normally
#: arrives far sooner; this is the lost-confirmation backstop.
TRANSCRIPT_FINALIZE_TIMEOUT_SECONDS = 2.0

#: The Silero analyzer and RNNoise filter the probe constructed, kept
#: for the first pipeline build to consume. Probing used to construct
#: both, throw them away, and let the build construct them again — two
#: Silero model loads inside one cold build on a 512 MB box (seen in
#: production logs 2026-12-18). The probed instances have never been
#: fed audio, so handing them to the first call carries no state from
#: anywhere; consumption is one-shot, so no analyzer or filter is ever
#: shared between two calls.
_probed_vad_analyzer = None
_probed_rnnoise_filter = None


def _vad_params():
    from pipecat.audio.vad.vad_analyzer import VADParams

    # stop_secs above Pipecat's 0.2 default: Egyptian Arabic pauses
    # mid-sentence longer than that, and a cut turn costs a whole
    # extra round.
    return VADParams(confidence=0.7, start_secs=0.2, stop_secs=0.4, min_volume=0.6)


def _take_probed_vad_analyzer():
    """The probed Silero analyzer, once; a fresh one afterwards."""
    global _probed_vad_analyzer
    analyzer, _probed_vad_analyzer = _probed_vad_analyzer, None
    if analyzer is None:
        from pipecat.audio.vad.silero import SileroVADAnalyzer

        analyzer = SileroVADAnalyzer(sample_rate=PIPELINE_RATE, params=_vad_params())
    return analyzer


def _take_probed_rnnoise_filter():
    """The probed RNNoise filter, once; a fresh one afterwards."""
    global _probed_rnnoise_filter
    rnnoise_filter, _probed_rnnoise_filter = _probed_rnnoise_filter, None
    if rnnoise_filter is None:
        from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter

        rnnoise_filter = RNNoiseFilter()
    return rnnoise_filter


#: Answer audio leaves in 20 ms frames at real-time pace. Publishing a
#: whole sentence the moment Sawtak streams it would let the browser
#: schedule seconds of speech ahead — barge-in could then cancel
#: synthesis but never the playback already queued in the tab.
OUTPUT_FRAME_MS = 20
OUTPUT_FRAME_BYTES = WIRE_RATE * 2 * OUTPUT_FRAME_MS // 1000
#: Paced-output queue ceiling (5 s of speech). Sawtak streams roughly
#: in real time, so a full queue means the relay/browser is stalled;
#: the oldest frames drop (logged) instead of growing without bound.
OUTPUT_QUEUE_MAX_FRAMES = 250
#: Caller audio waiting to enter the pipeline, ceiling ~2 s. Past it
#: the pipeline is behind real time and new frames drop (logged)
#: rather than queueing stale speech into Pipecat's unbounded
#: processor queues on a 512 MB box.
INPUT_PENDING_MAX_BYTES = WIRE_RATE * 2 * 2
#: Caller PCM is queued into the pipeline in slices this size, so one
#: huge websocket frame cannot become one huge queue entry.
INPUT_FRAME_BYTES = WIRE_RATE * 2 // 10
#: How long close waits for the pipeline task after cancelling the
#: worker before cancelling the task itself. Releasing the unit's
#: single slot while the old pipeline still runs would break the
#: concurrency-1 / memory contract the slot exists to enforce.
CLOSE_RUN_TASK_TIMEOUT_SECONDS = 10.0

TurnRunner = Callable[..., Awaitable[str]]
AudioSink = Callable[[bytes], Awaitable[None]]
PlaybackStopSink = Callable[[], Awaitable[None]]
TranscriptSink = Callable[[dict], Awaitable[None]]


class PipecatCallSession:
    """A running pipeline plus the controls the relay can ask for."""

    def __init__(
        self,
        *,
        worker,
        runner,
        brain,
        session_id,
        stt=None,
        tts=None,
        output=None,
        pending_input=None,
    ) -> None:
        self._worker = worker
        self._runner = runner
        self._brain = brain
        self._stt = stt
        self._tts = tts
        self._output = output
        #: Shared with InputProcessor: caller bytes queued but not yet
        #: consumed, the bound that keeps Pipecat's own queues finite.
        self._pending_input = pending_input if pending_input is not None else {"bytes": 0}
        self._dropped_input_frames = 0
        self._session_id = str(session_id)
        self._run_task: asyncio.Task | None = None
        self._close_task: asyncio.Task | None = None
        self._started = asyncio.Event()
        self._closed = False
        #: Why the call must end (provider failure), named for the
        #: relay's ``ended`` frame. Set once, by the first fatal error.
        self.fatal_reason: str | None = None
        self._fatal = asyncio.Event()

    async def wait_fatal(self) -> str:
        """Wait until a provider failure ends this call; returns why."""
        await self._fatal.wait()
        return self.fatal_reason or "pipeline_failed"

    async def greet(self) -> None:
        """Opening greeting, called by the unit after ready commits."""
        greet = getattr(self._brain, "greet", None)
        if greet is not None and not self._closed:
            await greet()

    async def start(self) -> None:
        """Start the pipeline and wait until it can take audio."""
        from pipecat.frames.frames import InputAudioRawFrame  # noqa: F401 - import probe

        @self._worker.event_handler("on_pipeline_started")
        async def _on_started(worker, frame):
            self._started.set()

        @self._worker.event_handler("on_pipeline_error")
        async def _on_error(worker, frame):
            await self._handle_pipeline_error(frame)

        await self._runner.add_workers(self._worker)
        self._run_task = asyncio.create_task(self._runner.run(), name="pipecat-pipeline")
        try:
            await asyncio.wait_for(self._started.wait(), timeout=20.0)
        except BaseException:
            # A pipeline that never started must not outlive the
            # refusal: close it here instead of trusting every caller
            # to clean up a session whose start just failed.
            await asyncio.shield(self.close())
            raise
        logger.info("voice.pipecat_pipeline_started session=%s", self._session_id)

    async def _handle_pipeline_error(self, frame) -> None:
        """Route an upstream ErrorFrame by the processor that raised it.

        This is the ONLY place STT/TTS failures reliably arrive:
        Pipecat pushes ErrorFrames upstream, so a downstream brain
        processor never sees them (the previous design spoke the STT
        failure sentence only when a test injected the frame
        downstream by hand). STT failure is spoken to the caller and
        the call continues; Sawtak failure cannot be spoken — the
        voice itself is broken — so the call ends with a named reason
        instead of staying open in silence.
        """
        processor = getattr(frame, "processor", None)
        error = str(getattr(frame, "error", frame))
        if self._closed or self.fatal_reason is not None:
            # Teardown is already in flight (or done): speaking an STT
            # failure now would bill Sawtak for a call nobody is on,
            # and a second fatal reason would only overwrite the first.
            logger.info(
                "voice.pipecat_error_after_end session=%s error=%s",
                self._session_id,
                error,
            )
            return
        if processor is not None and processor is self._stt:
            # A permanent STT failure (rejected key, unusable
            # processor) must not leave a deaf call alive speaking
            # the failure sentence forever: end by name. A transient
            # failure is spoken and the call continues.
            if getattr(frame, "fatal", False) or not getattr(processor, "is_usable", True):
                discard = getattr(self._brain, "discard_pending_transcript", None)
                if discard is not None:
                    discard()
                await self._fail(f"stt_provider_failed: {error}")
                return
            logger.warning("voice.pipecat_stt_error session=%s error=%s", self._session_id, error)
            await self._brain.speak_stt_failure()
            return
        if processor is not None and processor is self._tts:
            await self._fail(f"tts_provider_failed: {error}")
            return
        await self._fail(f"pipeline_provider_failed: {error}")

    async def _fail(self, reason: str) -> None:
        """End the call by name: stop playback, mark fatal, tear down."""
        if self.fatal_reason is not None or self._closed:
            return
        self.fatal_reason = reason
        self._fatal.set()
        logger.error("voice.pipecat_call_fatal session=%s reason=%s", self._session_id, reason)
        discard = getattr(self._brain, "discard_pending_transcript", None)
        if discard is not None:
            discard()
        self._brain.cancel_turn()
        if self._output is not None:
            with contextlib.suppress(Exception):
                await self._output.flush(force=True)
        # Tear the pipeline down without blocking the error handler's
        # own task (it runs inside the worker's upstream processing).
        asyncio.create_task(self.close(), name="pipecat-fatal-close")

    async def queue_audio(self, pcm: bytes) -> None:
        """Caller PCM16 24 kHz into the pipeline, in arrival order.

        Bounded: slices of :data:`INPUT_FRAME_BYTES`, and once
        :data:`INPUT_PENDING_MAX_BYTES` are waiting unconsumed the
        pipeline is behind real time — new audio drops (counted and
        logged) instead of queueing stale speech without bound.
        """
        if self._closed or self.fatal_reason is not None or not pcm:
            return
        from pipecat.frames.frames import InputAudioRawFrame

        for start in range(0, len(pcm), INPUT_FRAME_BYTES):
            chunk = pcm[start : start + INPUT_FRAME_BYTES]
            if self._pending_input["bytes"] + len(chunk) > INPUT_PENDING_MAX_BYTES:
                self._dropped_input_frames += 1
                if self._dropped_input_frames == 1 or self._dropped_input_frames % 100 == 0:
                    logger.warning(
                        "voice.pipecat_input_dropped session=%s pending_bytes=%s "
                        "cap=%s dropped_frames=%s",
                        self._session_id,
                        self._pending_input["bytes"],
                        INPUT_PENDING_MAX_BYTES,
                        self._dropped_input_frames,
                    )
                continue
            self._pending_input["bytes"] += len(chunk)
            await self._worker.queue_frame(
                InputAudioRawFrame(audio=chunk, sample_rate=WIRE_RATE, num_channels=1)
            )

    async def interrupt(self) -> None:
        """Barge-in: cancel the turn and the synthesis, keep listening.

        The paced output queue is flushed and a playback-stop reaches
        the browser first, so speech already scheduled in the tab is
        silenced now, not after it plays out.
        """
        if self._closed:
            return
        from pipecat.frames.frames import InterruptionFrame

        self._brain.cancel_turn()
        if self._output is not None:
            await self._output.flush(force=True)
        await self._worker.queue_frame(InterruptionFrame())

    async def handoff(self) -> None:
        """Silence the assistant for good; the human owns the call."""
        if self._closed:
            return
        self._brain.handoff()
        if self._output is not None:
            await self._output.flush(force=True)
        from pipecat.frames.frames import InterruptionFrame

        await self._worker.queue_frame(InterruptionFrame())

    async def close(self) -> None:
        """End the pipeline; in-flight synthesis is cancelled, not drained.

        Concurrent closers (fatal-error teardown and the service's
        finally) await the SAME teardown: returning early would let
        the unit release its single slot while the old pipeline is
        still closing.
        """
        if self._close_task is not None:
            await asyncio.shield(self._close_task)
            return
        self._close_task = asyncio.create_task(self._close_once(), name="pipecat-close")
        await asyncio.shield(self._close_task)

    async def _close_once(self) -> None:
        self._closed = True
        brain_close = getattr(self._brain, "close", None)
        if brain_close is not None:
            brain_close()
        else:
            self._brain.cancel_turn()
        if self._output is not None:
            with contextlib.suppress(Exception):
                await self._output.flush(force=True)
        with contextlib.suppress(Exception):
            await self._worker.cancel(reason="call closed")
        if self._run_task is not None:
            try:
                await asyncio.wait_for(
                    asyncio.shield(self._run_task),
                    timeout=CLOSE_RUN_TASK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                # The worker ignored its cancel: cancel the task itself
                # rather than releasing the slot over a live pipeline.
                logger.error("voice.pipecat_pipeline_close_stuck session=%s", self._session_id)
                self._run_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait_for(self._run_task, timeout=5.0)
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - teardown
                pass
            self._run_task = None
        logger.info("voice.pipecat_pipeline_closed session=%s", self._session_id)


def build_call_session(
    *,
    session_id,
    turn_runner: TurnRunner,
    send_audio: AudioSink,
    sawtak_client: SawtakClient,
    stt_config: DeepgramConfig,
    send_playback_stop: PlaybackStopSink | None = None,
    send_transcript: TranscriptSink | None = None,
    stt_service=None,
) -> PipecatCallSession:
    """Assemble the pipeline. Imports Pipecat — call only for a real call."""
    from pipecat.audio.utils import create_stream_resampler
    from pipecat.frames.frames import (
        CancelFrame,
        EndFrame,
        ErrorFrame,
        Frame,
        InputAudioRawFrame,
        InterimTranscriptionFrame,
        InterruptionFrame,
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        LLMTextFrame,
        OutputAudioRawFrame,
        StartFrame,
        TranscriptionFinalizedFrame,
        TranscriptionFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.worker import PipelineParams, PipelineWorker
    from pipecat.processors.audio.vad_processor import VADProcessor
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.workers.runner import WorkerRunner

    from app.workers.voice.sawtak_tts import build_sawtak_tts_service
    from app.workers.voice.stt import build_deepgram_stt_service

    # Shared per-call marks: end-of-speech -> first answer audio (TTFA
    # for the whole turn, beside Sawtak's per-sentence TTFA).
    marks: dict[str, float | None] = {
        "transcript_at": None,
        "first_audio_ms": None,
        "speech_started_at": None,
        "speech_ended_at": None,
        "first_interim_at": None,
    }
    # Whether answer audio is actually playing (paced queue non-empty /
    # sender mid-frame), shared Output -> Brain: the brain's own flag
    # only covers the instant it pushes text frames, which is not when
    # an STT error lands mid-answer.
    playback: dict[str, bool] = {"speaking": False}
    # Caller bytes queued into the pipeline but not yet consumed by
    # InputProcessor; PipecatCallSession.queue_audio bounds it.
    pending_input: dict[str, int] = {"bytes": 0}

    class InputProcessor(FrameProcessor):
        """RNNoise, then 24 kHz -> 16 kHz for Silero/STT."""

        def __init__(self) -> None:
            super().__init__()
            self._filter = _take_probed_rnnoise_filter()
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
                # Consumed: the pending-input bound in queue_audio can
                # admit the next slice. Decremented before filtering
                # so a slow filter cannot wedge admission shut.
                pending_input["bytes"] = max(0, pending_input["bytes"] - len(frame.audio or b""))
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
            self._closed = False
            self._last_stt_failure_at = 0.0
            #: Final Deepgram chunks for the utterance being spoken.
            #: ``is_final`` chunks are not a finished turn: only a
            #: finalized frame (or TranscriptionFinalizedFrame) may
            #: start exactly one brain turn with all chunks joined.
            self._pending_transcript: list[str] = []
            self._pending_flush_task: asyncio.Task | None = None
            #: True after a timeout flush answered without Deepgram's
            #: finalize confirmation: a late chunk for that same
            #: utterance must not start a second fragment turn or leak
            #: into the next one. Cleared by new speech (VAD start).
            self._awaiting_late_finalize = False
            self._user_speaking = False
            self._greeted = False
            self._last_interim_text = ""
            self._interim_tasks: set[asyncio.Task] = set()
            self._interim_lock = asyncio.Lock()
            #: Serialises LLM response frames: the turn task and the
            #: STT-failure announcement (error-handler task) must never
            #: interleave Start/Text/End into the TTS aggregator.
            self._push_lock = asyncio.Lock()
            #: Set after assembly: flushes paced output + playback-stop
            #: on barge-in, without waiting for the interruption frame
            #: to travel through TTS first.
            self.on_barge_in: PlaybackStopSink | None = None

        def cancel_turn(self) -> None:
            if self._turn_task is not None and not self._turn_task.done():
                self._turn_task.cancel()

        def discard_pending_transcript(self) -> None:
            """Drop unfinalized chunks so they cannot leak into a turn."""
            self._pending_transcript = []
            self._awaiting_late_finalize = False
            if self._pending_flush_task is not None:
                self._pending_flush_task.cancel()
                self._pending_flush_task = None

        def _cancel_interim(self) -> None:
            for task in self._interim_tasks:
                task.cancel()
            self._interim_tasks.clear()
            self._last_interim_text = ""

        def close(self) -> None:
            # No turn, no failure sentence, no synthesis after close:
            # frames already in flight must not bill a dead call.
            self._closed = True
            self._cancel_interim()
            self.discard_pending_transcript()
            self.cancel_turn()

        def handoff(self) -> None:
            # A human owns the call now: no further turn is run and no
            # further synthesis is billed for a conversation the
            # assistant no longer owns.
            self._handed_off = True
            self._cancel_interim()
            self.discard_pending_transcript()
            self.cancel_turn()

        async def greet(self) -> None:
            """Speak the opening greeting, once, after ready commits.

            NOT on StartFrame: the unit publishes ``ready`` only after
            its post-start close-drain, memory gate and fail-closed
            finished re-check, and a greeting synthesised before that
            commitment bills Sawtak (and flips the screen LIVE) for a
            call that may still be refused. The service calls this
            immediately after publishing ready.
            """
            if self._greeted or self._closed or self._handed_off:
                return
            self._greeted = True
            logger.info("voice.pipecat_greeting session=%s", session_id)
            async with self._push_lock:
                if self._closed or self._handed_off:
                    return
                self._speaking = True
                try:
                    await self.push_frame(LLMFullResponseStartFrame())
                    await self.push_frame(LLMTextFrame(GREETING_SENTENCE + " "))
                    await self.push_frame(LLMFullResponseEndFrame())
                finally:
                    self._speaking = False

        async def speak_stt_failure(self) -> None:
            """Speak the فصحى STT-failure sentence, rate-limited.

            Called from the worker's ``on_pipeline_error`` handler —
            the place upstream ErrorFrames actually arrive — not from
            a downstream frame this processor would never see. Skipped
            while an answer is already speaking (that speech is not
            silence) and after handoff (a human owns the call).
            """
            async with self._push_lock:
                speaking = (
                    self._speaking
                    or playback["speaking"]
                    or (self._turn_task is not None and not self._turn_task.done())
                )
                if self._closed or self._handed_off or speaking:
                    logger.info(
                        "voice.pipecat_stt_failure_not_spoken session=%s handed_off=%s speaking=%s",
                        session_id,
                        self._handed_off,
                        speaking,
                    )
                    return
                now = time.monotonic()
                if now - self._last_stt_failure_at < STT_FAILURE_COOLDOWN_SECONDS:
                    return
                self._last_stt_failure_at = now
                await self.push_frame(LLMFullResponseStartFrame())
                await self.push_frame(LLMTextFrame(STT_FAILURE_SENTENCE + " "))
                await self.push_frame(LLMFullResponseEndFrame())

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self._user_speaking = True
                # A new utterance may repeat the last one's words;
                # its caption must not be deduped away.
                self._last_interim_text = ""
                self._awaiting_late_finalize = False
                # Unfinalized chunks still pending are words the
                # caller already said whose finalize confirmation has
                # not landed; keep them and let this speech continue
                # the same turn instead of discarding them silently.
                if self._pending_flush_task is not None:
                    self._pending_flush_task.cancel()
                    self._pending_flush_task = None
                marks["speech_started_at"] = time.perf_counter()
                marks["speech_ended_at"] = None
                marks["first_interim_at"] = None
                # Barge-in: the caller talked over the answer. Cancel
                # the turn and tell TTS to stop synthesising now —
                # unconditionally, because synthesis/playback outlives
                # this processor's own speaking flag (audio is still
                # streaming or buffered in the browser after the text
                # frames were pushed). Interrupting an idle TTS is a
                # no-op; missing a live one bills speech nobody hears.
                logger.info("voice.pipecat_barge_in session=%s", session_id)
                self.cancel_turn()
                if self.on_barge_in is not None:
                    await self.on_barge_in()
                await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InterruptionFrame):
                self.cancel_turn()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, ErrorFrame) and direction is FrameDirection.DOWNSTREAM:
                # Defence in depth only: real STT/TTS ErrorFrames
                # travel UPSTREAM to on_pipeline_error and never
                # arrive here. If some processor ever pushes one
                # downstream, it is still spoken, not swallowed.
                logger.warning(
                    "voice.pipecat_downstream_error session=%s error=%s",
                    session_id,
                    getattr(frame, "error", frame),
                )
                await self.speak_stt_failure()
                return
            if isinstance(frame, VADUserStoppedSpeakingFrame):
                self._user_speaking = False
                marks["speech_ended_at"] = time.perf_counter()
                if self._pending_flush_task is not None:
                    self._pending_flush_task.cancel()
                self._pending_flush_task = asyncio.create_task(
                    self._flush_pending_after_timeout(), name="pipecat-transcript-finalize-timeout"
                )
                await self.push_frame(frame, direction)
                return
            if (
                isinstance(frame, InterimTranscriptionFrame)
                and direction is FrameDirection.DOWNSTREAM
            ):
                # Interim text never starts a turn and never reaches
                # TTS. It DOES reach the call screen as a partial
                # caption: without it the caller speaks into silence
                # with no evidence of being heard until the final
                # transcript lands. No text is logged.
                interim_text = (frame.text or "").strip()
                if (
                    interim_text
                    and interim_text != self._last_interim_text
                    and send_transcript is not None
                    and not self._closed
                    and not self._handed_off
                ):
                    self._last_interim_text = interim_text

                    async def _send_interim(text: str = interim_text) -> None:
                        # Serialised: concurrent publishes can land out
                        # of order and a stale partial after the final
                        # would re-show a dead caption.
                        async with self._interim_lock:
                            if self._closed or self._handed_off:
                                return
                            with contextlib.suppress(Exception):
                                await send_transcript(
                                    {
                                        "type": "transcript",
                                        "status": "partial",
                                        "role": "user",
                                        "text": text,
                                    }
                                )

                    task = asyncio.create_task(_send_interim(), name="pipecat-interim-caption")
                    self._interim_tasks.add(task)
                    task.add_done_callback(self._interim_tasks.discard)
                if marks["first_interim_at"] is None:
                    marks["first_interim_at"] = time.perf_counter()
                    started_at = marks["speech_started_at"]
                    logger.info(
                        "voice.pipecat_stt_first_interim session=%s latency_ms=%s chars=%s",
                        session_id,
                        int((marks["first_interim_at"] - started_at) * 1000)
                        if started_at is not None
                        else None,
                        len(frame.text or ""),
                    )
                return
            if isinstance(frame, TranscriptionFrame) and direction is FrameDirection.DOWNSTREAM:
                if self._handed_off or self._closed:
                    self.discard_pending_transcript()
                    return
                text = (frame.text or "").strip()
                if self._awaiting_late_finalize and not self._user_speaking:
                    # Late tail of an utterance already answered by
                    # the timeout flush: log its size, never run it
                    # as a fragment turn.
                    logger.warning(
                        "voice.pipecat_late_transcript_chunk session=%s chars=%s",
                        session_id,
                        len(text),
                    )
                    if getattr(frame, "finalized", False):
                        self._awaiting_late_finalize = False
                    return
                if text:
                    self._pending_transcript.append(text)
                if getattr(frame, "finalized", False):
                    self._flush_pending_transcript()
                elif text and not self._user_speaking and self._pending_flush_task is None:
                    # A final chunk landing after speech ended and
                    # after the VAD-stop timer already fired (pending
                    # was empty then) must not hang unflushed until
                    # the next utterance: re-arm the same backstop.
                    # (PR #418's fix, folded in: its base predates
                    # this branch and both touch this processor.)
                    self._pending_flush_task = asyncio.create_task(
                        self._flush_pending_after_timeout(),
                        name="pipecat-transcript-finalize-timeout",
                    )
                return
            if (
                isinstance(frame, TranscriptionFinalizedFrame)
                and direction is FrameDirection.DOWNSTREAM
            ):
                if self._handed_off or self._closed:
                    self.discard_pending_transcript()
                    return
                if self._awaiting_late_finalize and not self._user_speaking:
                    self._awaiting_late_finalize = False
                    return
                self._flush_pending_transcript()
                return
            await self.push_frame(frame, direction)

        async def _flush_pending_after_timeout(self) -> None:
            try:
                await asyncio.sleep(TRANSCRIPT_FINALIZE_TIMEOUT_SECONDS)
            except asyncio.CancelledError:
                return
            self._pending_flush_task = None
            if self._pending_transcript and not self._closed and not self._handed_off:
                logger.warning(
                    "voice.pipecat_transcript_finalize_timeout session=%s chars=%s chunks=%s",
                    session_id,
                    sum(len(chunk) for chunk in self._pending_transcript),
                    len(self._pending_transcript),
                )
                self._awaiting_late_finalize = True
                self._flush_pending_transcript()

        def _flush_pending_transcript(self) -> None:
            """Start exactly one turn from all final chunks received."""
            if self._pending_flush_task is not None:
                current = asyncio.current_task()
                if self._pending_flush_task is not current:
                    self._pending_flush_task.cancel()
                self._pending_flush_task = None
            chunks = self._pending_transcript
            self._pending_transcript = []
            self._last_interim_text = ""
            text = " ".join(chunks).strip()
            if not text or self._handed_off or self._closed:
                return
            now = time.perf_counter()
            marks["transcript_at"] = now
            marks["first_audio_ms"] = None
            ended_at = marks["speech_ended_at"]
            logger.info(
                "voice.pipecat_transcript_finalized session=%s chars=%s chunks=%s "
                "speech_end_to_final_ms=%s",
                session_id,
                len(text),
                len(chunks),
                max(0, int((now - ended_at) * 1000)) if ended_at is not None else None,
            )
            self.cancel_turn()
            self._turn_number += 1
            self._turn_task = asyncio.create_task(
                self._run_turn(text, self._turn_number), name="pipecat-turn"
            )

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
            if self._closed or self._handed_off:
                return
            sentences = split_sentences(answer or "") or [FAILURE_SENTENCE]
            logger.info(
                "voice.pipecat_turn session=%s chars=%s sentences=%s turn_ms=%s",
                session_id,
                len(answer or ""),
                len(sentences),
                int((time.perf_counter() - started) * 1000),
            )
            async with self._push_lock:
                self._speaking = True
                try:
                    await self.push_frame(LLMFullResponseStartFrame())
                    for sentence in sentences:
                        await self.push_frame(LLMTextFrame(sentence + " "))
                    await self.push_frame(LLMFullResponseEndFrame())
                finally:
                    self._speaking = False

    class OutputProcessor(FrameProcessor):
        """Answer PCM to the relay, paced in real time; rest ends here.

        Audio is split into 20 ms frames and released at playback
        pace from a bounded queue. ``flush()`` — barge-in, handoff,
        close, provider failure — empties the queue and sends a
        playback-stop control frame, so the browser discards speech
        it already scheduled instead of playing it over the caller.
        An epoch counter makes a frame the sender is pacing-sleeping
        on drop itself after a flush instead of leaking one last
        20 ms blip after the stop.
        """

        def __init__(self) -> None:
            super().__init__()
            self._queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=OUTPUT_QUEUE_MAX_FRAMES)
            self._sender: asyncio.Task | None = None
            self._epoch = 0
            self._dropped_frames = 0
            self._send_failures = 0
            #: Audio enqueued since the last playback-stop: a flush with
            #: nothing new to silence must not send another stop, or it
            #: lands after the next answer starts and flushes speech
            #: the caller should hear (interrupt flushes here AND the
            #: InterruptionFrame flushes again on its way through).
            self._dirty = False

        async def flush(self, *, force: bool = False) -> None:
            """Drop queued speech and tell the browser to stop playing.

            ``force`` is for terminal flushes (handoff, fatal, close):
            the browser is told even if this unit sent nothing, because
            no later frame will correct it. Interrupt flushes dedupe.
            """
            self._epoch += 1
            dropped = 0
            while True:
                try:
                    self._queue.get_nowait()
                    dropped += 1
                except asyncio.QueueEmpty:
                    break
            if dropped:
                logger.info(
                    "voice.pipecat_output_flushed session=%s dropped_frames=%s",
                    session_id,
                    dropped,
                )
            should_stop = self._dirty or force
            self._dirty = False
            playback["speaking"] = False
            if should_stop and send_playback_stop is not None:
                await send_playback_stop()

        def _enqueue(self, audio: bytes) -> None:
            self._dirty = True
            playback["speaking"] = True
            for start in range(0, len(audio), OUTPUT_FRAME_BYTES):
                chunk = audio[start : start + OUTPUT_FRAME_BYTES]
                if self._queue.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        self._queue.get_nowait()
                    self._dropped_frames += 1
                    if self._dropped_frames == 1 or self._dropped_frames % 100 == 0:
                        logger.warning(
                            "voice.pipecat_output_dropped session=%s cap_frames=%s "
                            "dropped_frames=%s",
                            session_id,
                            OUTPUT_QUEUE_MAX_FRAMES,
                            self._dropped_frames,
                        )
                self._queue.put_nowait(chunk)

        async def _send_loop(self) -> None:
            next_due: float | None = None
            while True:
                chunk = await self._queue.get()
                epoch = self._epoch
                now = time.monotonic()
                due = now if next_due is None else max(now, next_due)
                if due > now:
                    await asyncio.sleep(due - now)
                if epoch != self._epoch:
                    # Flushed while pacing: this frame belongs to the
                    # interrupted answer and must not sound.
                    next_due = None
                    continue
                if marks["transcript_at"] is not None and marks["first_audio_ms"] is None:
                    marks["first_audio_ms"] = int(
                        (time.perf_counter() - marks["transcript_at"]) * 1000
                    )
                    logger.info(
                        "voice.pipecat_ttfa session=%s transcript_to_first_audio_ms=%s",
                        session_id,
                        marks["first_audio_ms"],
                    )
                try:
                    await send_audio(chunk)
                except Exception:  # noqa: BLE001 - one frame, not the call
                    # A failed publish (a Redis blip) drops this frame;
                    # letting it kill the sender would silence every
                    # later answer while the call still looks ready.
                    self._send_failures += 1
                    if self._send_failures == 1 or self._send_failures % 100 == 0:
                        logger.warning(
                            "voice.pipecat_output_send_failed session=%s failures=%s",
                            session_id,
                            self._send_failures,
                            exc_info=True,
                        )
                next_due = due + len(chunk) / (WIRE_RATE * 2)
                if self._queue.empty():
                    # Paced out in real time, so an empty queue is the
                    # browser finishing playback: the answer is over
                    # unless the next sentence is already synthesising
                    # (its first frame re-marks speaking on enqueue).
                    playback["speaking"] = False

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, StartFrame):
                if self._sender is None:
                    self._sender = asyncio.create_task(
                        self._send_loop(), name="pipecat-output-pacer"
                    )
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, (EndFrame, CancelFrame)):
                await self.flush(force=True)
                if self._sender is not None:
                    self._sender.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await self._sender
                    self._sender = None
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InterruptionFrame):
                await self.flush()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, OutputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                if frame.audio:
                    self._enqueue(frame.audio)
                return
            await self.push_frame(frame, direction)

    brain = BrainProcessor()
    stt = stt_service if stt_service is not None else build_deepgram_stt_service(stt_config)
    tts = build_sawtak_tts_service(sawtak_client)
    output = OutputProcessor()
    brain.on_barge_in = output.flush
    pipeline = Pipeline(
        [
            InputProcessor(),
            VADProcessor(vad_analyzer=_take_probed_vad_analyzer()),
            stt,
            brain,
            tts,
            output,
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
    return PipecatCallSession(
        worker=worker,
        runner=runner,
        brain=brain,
        session_id=session_id,
        stt=stt,
        tts=tts,
        output=output,
        pending_input=pending_input,
    )


def probe_audio_stack() -> str | None:
    """Why the Pipecat audio stack cannot run here, or None when it can.

    Importing Pipecat + Silero + RNNoise once at unit start turns a
    missing/broken native dependency into a refused call with a named
    reason, instead of a pipeline that dies after the caller said hello.
    """
    global _probed_vad_analyzer, _probed_rnnoise_filter
    try:
        # pyrnnoise is imported by the filter module; None means absent.
        from pipecat.audio.filters import rnnoise_filter
        from pipecat.audio.filters.rnnoise_filter import RNNoiseFilter
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.services.deepgram.stt import DeepgramSTTService  # noqa: F401

        if rnnoise_filter.RNNoise is None:
            return "pyrnnoise is not installed (pipecat-ai[rnnoise]); Pipecat voice is refused"
        # Constructed with the call's real parameters and kept for the
        # first build to consume: one Silero load per cold start, not
        # a probe load plus a build load.
        _probed_vad_analyzer = SileroVADAnalyzer(sample_rate=PIPELINE_RATE, params=_vad_params())
        _probed_rnnoise_filter = RNNoiseFilter()
    except Exception as exc:  # noqa: BLE001 - the refusal names it
        _probed_vad_analyzer = None
        _probed_rnnoise_filter = None
        return f"Pipecat audio stack unavailable: {type(exc).__name__}: {exc}"
    return None
