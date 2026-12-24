"""One Pipecat pipeline per call: ears, the same brain, Sawtak's voice.

    caller PCM 24 kHz (relayed from the API socket; the browser's echo
         cancellation + gain control are the only processing before STT —
         RNNoise in front of Deepgram triple-processed the voice with the
         browser's noise suppression and smeared consonants, production
         2026-12-19)
      -> resample 24 kHz -> 16 kHz (Silero's rate)
      -> Silero VAD (speech start/stop at 0.2 s; barge-in source)
      -> Smart Turn v3 gate: a VAD stop is only a pause until the turn
         analyzer (Arabic-capable, local ONNX) calls the turn complete
         or 1.4 s of silence does — Egyptian mid-sentence pauses no
         longer cut the turn, and a finished turn no longer waits out
         a fixed 0.4 s VAD stop
      -> Deepgram streaming STT (Nova-3, Egyptian Arabic, EU endpoint;
         its Finalize fires on the gate-released VAD stop)
      -> brain processor: run_voice_turn via the shared turn runner —
         the SAME assistant, tools, memory and permissions as chat;
         voice contributes only the carrier
      -> Sawtak Arabi TTS (synthesis chunks, HTTP PCM streaming)
      -> answer PCM 24 kHz back over the relay

Pipecat is imported lazily inside :func:`build_call_session`: importing
this module (workers discovery does) never imports Pipecat, Silero,
onnxruntime. That only happens when a call opens with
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
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable

from app.modules.voice.application.voice_profile import carrier_sentences
from app.workers.voice.sawtak_tts import (
    MAX_SENTENCE_CHARS,
    SawtakClient,
    extract_complete_sentences,
    extract_first_phrase,
    group_sentences_for_synthesis,
    speakable_sentence,
    split_sentences,
)
from app.workers.voice.stt import DeepgramConfig

logger = logging.getLogger(__name__)

#: Browser PCM rate in both directions (the existing socket contract).
WIRE_RATE = 24000
#: Silero VAD + Deepgram STT rate inside the pipeline.
PIPELINE_RATE = 16000

#: Carrier sentences (greeting, turn failure, STT failure) are composed
#: per shop dialect in ``voice_profile`` and ride the relay announcement
#: into ``build_call_session`` — one fixed فصحى line for every shop was
#: the Batch J defect. These defaults are the Egyptian forms (the
#: reviewed STT register is ar-EG and the default shop is Egyptian),
#: used only when no shop config reached the unit. A failure
#: announcement claims no figure and promises no retry — the owner
#: decides whether to ask again; silence after a question is the
#: failure users report as a dead agent.
GREETING_SENTENCE, FAILURE_SENTENCE, STT_FAILURE_SENTENCE = carrier_sentences("egyptian")
#: Repeated transcription failures do not repeat the announcement
#: back-to-back; one spoken failure per window is information, a loop
#: of them is noise billed per sentence.
STT_FAILURE_COOLDOWN_SECONDS = 10.0
#: If Deepgram never confirms finalization after VAD stop, pending
#: final chunks flush as one turn after this bound instead of being
#: silently discarded by the next speech start. Finalization normally
#: arrives far sooner; this is the lost-confirmation backstop.
TRANSCRIPT_FINALIZE_TIMEOUT_SECONDS = 1.0

#: Silero stop with the Smart Turn gate behind it: the VAD only
#: notices a pause (Pipecat's 0.2 s default since Smart Turn became
#: the turn-end owner); the analyzer decides whether the pause ends
#: the turn. Without the analyzer (its ONNX session failed to build)
#: the old fixed 0.4 s stop stays: Egyptian Arabic pauses
#: mid-sentence longer than 0.2 s, and a cut turn costs a whole
#: extra round — the fallback is exactly the pre-gate behaviour,
#: never a shorter fuse.
VAD_STOP_SECS_WITH_TURN_GATE = 0.2
VAD_STOP_SECS_FALLBACK = 0.4
#: Smart Turn's silence ceiling: an "incomplete" verdict holds the
#: turn at most this long before silence itself ends it. Pipecat's
#: 3.0 s default reads as a dead agent when the model is wrong;
#: 1.4 s bounds the worst case while still covering thinking pauses
#: and digit-group pauses. Every verdict is logged with its
#: probability and inference time, so this number can be re-tuned
#: from production evidence instead of folklore.
SMART_TURN_STOP_SECS = 1.4
#: Barge-in word floor while the bot is audibly speaking (Pipecat's
#: MinWordsUserTurnStartStrategy rule, applied in the brain because
#: this pipeline's turn logic is the brain processor, not an LLM
#: aggregator): one word over the answer — «تمام», «أيوه», a cough
#: transcribed as a word — is a backchannel, not an interruption.
#: Two words, or speech sustained past the bound below, interrupt.
#: While the bot is silent or only thinking, one word is a turn.
BARGE_IN_MIN_WORDS = 2
#: Sustained speech over the answer interrupts even if interim
#: transcripts lag or never reach the word floor (STT hiccup): a
#: cough does not last this long, a person talking over the bot does.
BARGE_IN_SUSTAINED_SECONDS = 1.2

#: One-word Egyptian stop commands. The two-word floor above exists for
#: backchannels («تمام», «أيوه»), but «استنى» over an answer is not a
#: backchannel — it is the caller telling the bot to stop, and making
#: them say a second word (or wait out the sustained bound) while the
#: answer keeps playing is the complaint. A closed set, matched on the
#: whole normalised utterance only: «خلاص كده» already passes the word
#: floor, and a stop word inside a longer sentence is not this rule.
BARGE_IN_STOP_WORDS = frozenset(
    {
        "استنى",
        "استني",
        "وقف",
        "وقفي",
        "خلاص",
        "بس",
        "لا",
        "لأ",
        "ثانيه",
        "لحظه",
        "اسمعني",
        "اسمعيني",
        "stop",
        "wait",
    }
)

_STOP_WORD_MARKS = "ًٌٍَُِّْٰـ"
_STOP_WORD_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})


def is_stop_word_utterance(text: str) -> bool:
    """True when the whole utterance is one Egyptian stop command."""
    cleaned = "".join(char for char in (text or "") if char not in _STOP_WORD_MARKS)
    cleaned = cleaned.translate(_STOP_WORD_FOLD).strip(" .!؟?،,؛;:«»\"'")
    words = cleaned.split()
    return len(words) == 1 and words[0].lower() in BARGE_IN_STOP_WORDS


def sentence_carries_numeral(text: str) -> bool:
    """True when a streamed sentence states a figure in any spelling.

    Streamed deltas are a DRAFT: the numbers gate (grounding) judges the
    final answer, and a draft sentence already spoken cannot be
    unspoken. So a sentence carrying a numeral — digits (Western or
    Arabic-Indic), spelled Arabic («خمسمية»), spelled English — is held
    for the gated final text, while number-free prose streams for
    latency. The spelled readers are the grounding gate's own, so the
    carrier and the gate agree on what a figure is.
    """
    if any(char.isdigit() for char in text or ""):
        return True
    from app.modules.ai.arabic_numbers import spelled_values
    from app.modules.ai.english_numbers import english_values

    return bool(spelled_values(text or "") or english_values(text or ""))


#: The analyzers the probe constructed, kept for the first pipeline
#: build to consume. Probing used to construct, throw away, and let
#: the build construct again — two Silero model loads inside one
#: cold build on a 512 MB box (seen in production logs 2026-12-18).
#: The probed instances have never been fed audio, so handing them
#: to the first call carries no state from anywhere; consumption is
#: one-shot, so no analyzer is ever shared between two calls.
_probed_vad_analyzer = None
_probed_turn_analyzer = None
#: Warm preload (thread) and a first call (event loop) can race to
#: probe; one model load wins, the other waits and reuses it.
_probe_lock = threading.Lock()


def _vad_params(*, turn_gate: bool):
    from pipecat.audio.vad.vad_analyzer import VADParams

    # min_volume 0.6 (Pipecat's default) discarded quiet speech
    # before Deepgram ever heard it — finals went missing and soft
    # words transcribed as noise (production 2026-12-19); 0.3 lets
    # the STT, not a volume gate, decide what was said.
    return VADParams(
        confidence=0.7,
        start_secs=0.1,
        stop_secs=VAD_STOP_SECS_WITH_TURN_GATE if turn_gate else VAD_STOP_SECS_FALLBACK,
        min_volume=0.3,
    )


def _build_turn_analyzer():
    """Smart Turn v3, or None when its ONNX session cannot build.

    A missing turn gate degrades to the fixed-stop VAD, never to a
    refused call: the gate is a latency/accuracy improvement, not a
    provider the call depends on. The failure is logged by name so
    the degradation is visible, not silent.
    """
    try:
        from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
        from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import (
            LocalSmartTurnAnalyzerV3,
        )

        analyzer = LocalSmartTurnAnalyzerV3(
            sample_rate=PIPELINE_RATE,
            params=SmartTurnParams(stop_secs=SMART_TURN_STOP_SECS),
        )
        # BaseTurnAnalyzer only records the constructor rate as
        # pending: _sample_rate stays 0 until set_sample_rate, and
        # append_audio divides by it on the first silence frame
        # (ZeroDivisionError, CI 2026-12-19). The canonical strategy
        # calls this in setup(); the gate must too.
        analyzer.set_sample_rate(PIPELINE_RATE)
        return analyzer
    except Exception:  # noqa: BLE001 - degrade to fixed-stop VAD, by name
        logger.warning("voice.pipecat_smart_turn_unavailable", exc_info=True)
        return None


def _take_probed_analyzers():
    """(Silero, Smart Turn|None) for one call; probed once, then fresh.

    The VAD stop is chosen to match the gate that actually exists for
    THIS call: 0.2 s only when a turn analyzer will judge the pause,
    0.4 s otherwise. The pair is built turn-first for the same reason.
    """
    global _probed_vad_analyzer, _probed_turn_analyzer
    vad, _probed_vad_analyzer = _probed_vad_analyzer, None
    turn, _probed_turn_analyzer = _probed_turn_analyzer, None
    if vad is not None:
        return vad, turn
    turn = _build_turn_analyzer()
    from pipecat.audio.vad.silero import SileroVADAnalyzer

    vad = SileroVADAnalyzer(
        sample_rate=PIPELINE_RATE, params=_vad_params(turn_gate=turn is not None)
    )
    return vad, turn


#: Answer audio leaves in 80 ms frames at real-time pace. 20 ms frames
#: meant a Redis publish await every 20 ms on the playback path — fifty
#: chances a second for scheduling jitter to land in the caller's ear.
#: Publishing a
#: whole sentence the moment Sawtak streams it would let the browser
#: schedule seconds of speech ahead — barge-in could then cancel
#: synthesis but never the playback already queued in the tab.
OUTPUT_FRAME_MS = 80
OUTPUT_FRAME_BYTES = WIRE_RATE * 2 * OUTPUT_FRAME_MS // 1000
#: Paced-output queue ceiling (15 s of speech, ~720 KB). Past it the
#: producer waits (backpressure) instead of the oldest frames dropping:
#: dropping queued speech deletes words mid-sentence, which is the
#: chopping callers report, while a bounded wait only slows synthesis
#: consumption. Flush (barge-in/handoff/close) releases a waiting
#: producer at once via the epoch check in ``PacedAudioOutput.enqueue``.
OUTPUT_QUEUE_MAX_FRAMES = 188
#: How far ahead of the browser's playhead frames are released once
#: primed. The lead alone was a fiction (production 2026-12-19, still
#: «تقطيع»): Sawtak generates at ~1x realtime, so the queue held no
#: frames to burst and the browser's real cushion was its 180 ms
#: rebuffer. The cushion is now REAL: the pacer holds the first
#: OUTPUT_PREBUFFER_SECONDS of an utterance (and re-holds after an
#: underrun) before releasing anything, trading ~0.8 s of first-audio
#: delay — repaid many times by streaming the brain's first sentence
#: instead of waiting for the whole answer — for a cushion that
#: absorbs generation at 0.95x realtime for a 16 s answer with zero
#: underruns (simulation in the tests). MAX_PRIME_WAIT caps the hold
#: when generation is slower than that or the utterance is short.
# One cushion budget across server and browser, not three stacked
# ones (2026-12-19: 0.8 s server prebuffer + 0.9 s lead + browser
# lead doubling to 0.9 s on every turn boundary it misread as an
# underrun — first audio paid all of it). At 0.95x generation a
# 12 s answer starves by 12*(1/0.95-1) = 0.63 s; a 0.5 s server
# prebuffer plus the browser's 0.22 s lead covers that with the
# simulation in the tests, and a two-sentence spoken answer (~8 s,
# deficit 0.42 s) with margin. First audio now waits ~0.65 s of
# cushion instead of ~1.05 s, before any brain improvement.
OUTPUT_JITTER_LEAD_SECONDS = 0.7
OUTPUT_PREBUFFER_SECONDS = 0.5
OUTPUT_MAX_PRIME_WAIT_SECONDS = 0.8
#: One publish (audio frame or playback-stop) may take at most this
#: long. A Redis publish is normally single-digit ms; the socket
#: timeout behind it is 30 s, and a sender stuck inside one publish
#: for 30 s is a call with no voice and no log line (production
#: 2026-12-19 20:50: greeting flushed, the whole 128-frame answer
#: sat in this queue, no ttfa / output_stats / send_failed). Past
#: the bound the frame drops, the failure is named, and the next
#: frame — the next answer — still leaves.
OUTPUT_SEND_TIMEOUT_SECONDS = 2.0
#: Frames queued with nothing sent for this long is a stall, named
#: in the log by the watchdog (this is also the "no ttfa" alarm:
#: epoch_frames_sent=0 means the answer never made a sound). The
#: prime hold (<=0.8 s) and the pacing lead (0.7 s) are both well
#: under it, so a healthy pacer never trips it. A stall that
#: persists another stall window gets its sender restarted.
OUTPUT_STALL_SECONDS = 2.0
OUTPUT_WATCHDOG_INTERVAL_SECONDS = 0.5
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


class PacedAudioOutput:
    """Answer PCM to the relay: jitter lead, backpressure, epoch flush.

    Three production failures shaped this (2026-12-19, «تقطيع رهيب»):

    * Frames left at exactly playback rate with zero lead, while
      Sawtak generates at ~1x realtime — so the browser's playhead had
      no cushion and every hiccup or sentence boundary was a gap.
      Now the first ``lead_seconds`` of an utterance burst out, then
      frames pace at playback rate ``lead_seconds`` ahead of the
      estimated playhead; an underrun re-primes the cushion.
    * A full queue dropped the OLDEST frames — words deleted
      mid-sentence. Now ``enqueue`` waits (bounded backpressure);
      memory stays bounded by ``max_frames`` and a flush releases the
      waiter immediately.
    * Flush must silence everything queued, pacing, or still being
      enqueued by a producer that started before the interruption:
      an epoch counter tags every frame, stale frames drop in the
      sender without pacing, and a producer whose epoch moved on
      abandons the rest of its audio instead of queueing speech the
      caller interrupted.
    * The sender must never die or hang silently (2026-12-19 20:50,
      «مفيش صوت» after the greeting flush: 128 answer frames queued,
      none sent, no ttfa/output_stats/send_failed — the sender was
      gone or stuck and nothing said so). Every step of the loop is
      guarded, publishes are time-bounded, callbacks cannot kill it,
      and a watchdog names a stall and restarts a dead/stuck sender.
    """

    def __init__(
        self,
        *,
        send_audio: AudioSink,
        send_playback_stop: PlaybackStopSink | None = None,
        session_id: str = "",
        lead_seconds: float = OUTPUT_JITTER_LEAD_SECONDS,
        prebuffer_seconds: float = OUTPUT_PREBUFFER_SECONDS,
        max_frames: int = OUTPUT_QUEUE_MAX_FRAMES,
        on_speaking_change: Callable[[bool], None] | None = None,
        on_frame_sending: Callable[[], None] | None = None,
        send_timeout_seconds: float = OUTPUT_SEND_TIMEOUT_SECONDS,
        stall_seconds: float = OUTPUT_STALL_SECONDS,
        watchdog_interval_seconds: float = OUTPUT_WATCHDOG_INTERVAL_SECONDS,
    ) -> None:
        self._send_audio = send_audio
        self._send_playback_stop = send_playback_stop
        self._session_id = session_id
        self._lead_seconds = max(0.0, lead_seconds)
        self._prebuffer_seconds = max(0.0, prebuffer_seconds)
        #: Priming: holding frames until the prebuffer is real. Starts
        #: unprimed, re-primes after every underrun and flush.
        self._primed = self._prebuffer_seconds <= 0
        self._priming_since: float | None = None
        #: Instrumentation, logged per utterance: publish cost, deepest
        #: queue, underruns — the numbers that name the next chopping
        #: cause instead of another guess.
        self.stats: dict[str, float] = {
            "frames_sent": 0,
            "publish_ms_total": 0.0,
            "publish_ms_max": 0.0,
            "queue_depth_max": 0,
            "underruns": 0,
        }
        self._max_frames = max(1, max_frames)
        self._on_speaking_change = on_speaking_change
        self._on_frame_sending = on_frame_sending
        self._frames: deque[tuple[int, bytes]] = deque()
        #: Partial-frame remainder: TTS delivers 40 ms chunks, the wire
        #: frame is 80 ms — aggregate across enqueue calls or the frame
        #: size (and the publish rate) is whatever the producer chose.
        self._pending = bytearray()
        self._condition = asyncio.Condition()
        #: Held by the sender across one publish; flush takes it before
        #: sending playback-stop, so a frame already publishing cannot
        #: land after the stop and sound one last blip of the
        #: interrupted answer.
        self._send_lock = asyncio.Lock()
        self._sender: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None
        #: True only between start() and stop(): a sender that ends
        #: while this is False died, it was not shut down — restart it.
        self._stopped = True
        self._send_timeout_seconds = max(0.01, send_timeout_seconds)
        self._stall_seconds = max(0.01, stall_seconds)
        self._watchdog_interval_seconds = max(0.01, watchdog_interval_seconds)
        #: Watchdog bookkeeping: when the queue last went non-empty,
        #: when a frame last actually left, how many frames of the
        #: current epoch left (0 + a stall = the missing ttfa), and
        #: when the current stall was first named.
        self._queue_since: float | None = None
        self._last_sent_at: float | None = None
        self._epoch_frames_sent = 0
        self._stall_reported_at: float | None = None
        self._sender_restarts = 0
        #: Watchdog is replacing the sender itself: its done-callback
        #: must not spawn a second one racing the replacement.
        self._restarting_sender = False
        self._sender_errors = 0
        self._epoch = 0
        self._send_failures = 0
        #: Audio enqueued since the last playback-stop: a flush with
        #: nothing new to silence must not send another stop, or it
        #: lands after the next answer starts and flushes speech the
        #: caller should hear (interrupt flushes here AND the
        #: InterruptionFrame flushes again on its way through).
        self._dirty = False
        #: Estimated end of browser playback for everything sent so
        #: far; None while idle. Frames are released lead_seconds
        #: ahead of the playhead this cursor implies.
        self._playout_cursor: float | None = None
        self._speaking = False

    @property
    def speaking(self) -> bool:
        return self._speaking

    def _set_speaking(self, speaking: bool) -> None:
        if speaking != self._speaking:
            self._speaking = speaking
            if self._on_speaking_change is not None:
                # A callback fault (announcing BotStarted/Stopped)
                # must never kill the sender, a flush, or an enqueue:
                # the caller's ear outranks the announcement.
                try:
                    self._on_speaking_change(speaking)
                except Exception:  # noqa: BLE001 - named, never fatal
                    logger.warning(
                        "voice.pipecat_output_callback_failed session=%s callback=speaking_change",
                        self._session_id,
                        exc_info=True,
                    )

    def _spawn_sender(self) -> None:
        self._sender = asyncio.create_task(self._send_loop(), name="pipecat-output-pacer")
        self._sender.add_done_callback(self._sender_done)

    def _sender_done(self, task: asyncio.Task) -> None:
        if self._stopped or self._restarting_sender or task is not self._sender:
            return
        # The loop guards every iteration, so reaching here means an
        # external cancellation or a BaseException: name it and put a
        # sender back before the next answer queues into silence.
        exc = None if task.cancelled() else task.exception()
        logger.error(
            "voice.pipecat_output_sender_died session=%s cancelled=%s queue_depth=%s",
            self._session_id,
            task.cancelled(),
            len(self._frames),
            exc_info=(type(exc), exc, exc.__traceback__) if exc is not None else None,
        )
        self._sender_restarts += 1
        self._spawn_sender()

    async def start(self) -> None:
        self._stopped = False
        if self._sender is None or self._sender.done():
            self._spawn_sender()
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.create_task(
                self._watchdog_loop(), name="pipecat-output-watchdog"
            )

    async def stop(self) -> None:
        self._stopped = True
        if self._watchdog is not None:
            self._watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._watchdog
            self._watchdog = None
        if self._sender is not None:
            self._sender.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._sender
            self._sender = None

    async def _watchdog_loop(self) -> None:
        """Name a stall (incl. missing ttfa); restart a stuck sender.

        A dead sender is restarted by its done-callback at once; this
        loop is the backstop for the sender that is alive but not
        sending — hung in a publish past its bound, wedged on a lock,
        or waiting on a wakeup that never comes. First sighting logs
        the stall with the numbers that name it; a stall still there
        one window later cancels and replaces the sender (awaiting
        the old one first, so two senders never race frames).
        """
        while not self._stopped:
            await asyncio.sleep(self._watchdog_interval_seconds)
            if self._stopped:
                return
            sender = self._sender
            if sender is None or sender.done():
                # Done-callback normally beats us here; if it somehow
                # did not, silence is still not an option.
                if not self._stopped:
                    logger.error(
                        "voice.pipecat_output_sender_died session=%s cancelled=%s "
                        "queue_depth=%s watchdog=1",
                        self._session_id,
                        bool(sender and sender.cancelled()),
                        len(self._frames),
                    )
                    self._sender_restarts += 1
                    self._spawn_sender()
                continue
            if not self._frames or self._queue_since is None:
                self._stall_reported_at = None
                continue
            now = time.monotonic()
            last_progress = max(self._queue_since, self._last_sent_at or 0.0)
            if now - last_progress < self._stall_seconds:
                self._stall_reported_at = None
                continue
            if self._stall_reported_at is None:
                self._stall_reported_at = now
                logger.error(
                    "voice.pipecat_output_stalled session=%s queue_depth=%s "
                    "epoch_frames_sent=%s stalled_ms=%s sender_restarts=%s",
                    self._session_id,
                    len(self._frames),
                    self._epoch_frames_sent,
                    int((now - last_progress) * 1000),
                    self._sender_restarts,
                )
                continue
            if now - self._stall_reported_at < self._stall_seconds:
                continue
            logger.error(
                "voice.pipecat_output_sender_restarted session=%s queue_depth=%s "
                "epoch_frames_sent=%s",
                self._session_id,
                len(self._frames),
                self._epoch_frames_sent,
            )
            self._stall_reported_at = None
            self._sender_restarts += 1
            self._restarting_sender = True
            try:
                sender.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait_for(asyncio.shield(sender), timeout=self._stall_seconds)
                if not self._stopped and (self._sender is sender or self._sender.done()):
                    self._spawn_sender()
            finally:
                self._restarting_sender = False
            # The replacement gets a fresh stall window from now:
            # queued frames are old through no fault of its own.
            self._queue_since = time.monotonic()
            self._last_sent_at = None

    async def flush(self, *, force: bool = False) -> None:
        """Drop queued speech and tell the browser to stop playing.

        ``force`` is for terminal flushes (handoff, fatal, close): the
        browser is told even if this unit sent nothing, because no
        later frame will correct it. Interrupt flushes dedupe.
        """
        async with self._condition:
            self._epoch += 1
            dropped = len(self._frames)
            self._frames.clear()
            self._pending.clear()
            self._playout_cursor = None
            self._primed = self._prebuffer_seconds <= 0
            self._priming_since = None
            self._queue_since = None
            self._epoch_frames_sent = 0
            self._stall_reported_at = None
            should_stop = self._dirty or force
            self._dirty = False
            self._condition.notify_all()
        if dropped:
            logger.info(
                "voice.pipecat_output_flushed session=%s dropped_frames=%s",
                self._session_id,
                dropped,
            )
        self._set_speaking(False)
        if should_stop and self._send_playback_stop is not None:
            # Bounded and guarded: a hung/failed stop publish must
            # never hang the barge-in (the InterruptionFrame behind
            # it) or the close, nor kill the relay task awaiting
            # interrupt(). The epoch already silenced everything
            # queued here; the stop only clears the browser's queue.
            try:
                async with asyncio.timeout(self._send_timeout_seconds * 2):
                    async with self._send_lock:
                        await asyncio.wait_for(
                            self._send_playback_stop(), timeout=self._send_timeout_seconds
                        )
            except Exception:  # noqa: BLE001 - named, never fatal
                logger.warning(
                    "voice.pipecat_output_stop_failed session=%s",
                    self._session_id,
                    exc_info=True,
                )

    async def enqueue(self, audio: bytes) -> bool:
        """Queue answer PCM in 80 ms frames; wait rather than drop.

        Returns False when a flush landed mid-enqueue: the rest of
        this audio belongs to an interrupted answer and is abandoned,
        never queued behind the next one.
        """
        if not audio:
            return True
        epoch = self._epoch
        self._dirty = True
        self._set_speaking(True)
        if not self._primed and self._priming_since is None:
            self._priming_since = time.monotonic()
        self._pending.extend(audio)
        while len(self._pending) >= OUTPUT_FRAME_BYTES:
            chunk = bytes(self._pending[:OUTPUT_FRAME_BYTES])
            del self._pending[:OUTPUT_FRAME_BYTES]
            async with self._condition:
                while len(self._frames) >= self._max_frames and self._epoch == epoch:
                    await self._condition.wait()
                if self._epoch != epoch:
                    return False
                if not self._frames and self._queue_since is None:
                    self._queue_since = time.monotonic()
                self._frames.append((epoch, chunk))
                if len(self._frames) > self.stats["queue_depth_max"]:
                    self.stats["queue_depth_max"] = len(self._frames)
                self._condition.notify_all()
        return True

    def _queued_seconds_locked(self) -> float:
        return sum(len(chunk) for _, chunk in self._frames) / (WIRE_RATE * 2)

    async def mark_utterance_end(self) -> None:
        """The producer finished this utterance: release the prime hold.

        A short answer («نعم.») never queues a full prebuffer; without
        this signal it would wait out the prime cap in silence. The
        TTS stop frame is the producer saying no more audio is coming
        for this utterance, so whatever is queued is the whole cushion
        there will ever be — play it.
        """
        async with self._condition:
            if self._pending:
                if not self._frames and self._queue_since is None:
                    self._queue_since = time.monotonic()
                self._frames.append((self._epoch, bytes(self._pending)))
                self._pending.clear()
            self._primed = True
            self._priming_since = None
            self._condition.notify_all()

    async def _next_frame(self) -> tuple[int, bytes]:
        async with self._condition:
            while True:
                if self._frames and not self._primed:
                    # Real prebuffer: release nothing until the cushion
                    # exists or the prime wait cap passes (short
                    # utterance / slow generation must not hang).
                    now = time.monotonic()
                    since = self._priming_since if self._priming_since is not None else now
                    if (
                        self._queued_seconds_locked() >= self._prebuffer_seconds
                        or now - since >= OUTPUT_MAX_PRIME_WAIT_SECONDS
                    ):
                        self._primed = True
                        self._priming_since = None
                    else:
                        remaining = OUTPUT_MAX_PRIME_WAIT_SECONDS - (now - since)
                        try:
                            await asyncio.wait_for(self._condition.wait(), remaining)
                        except TimeoutError:
                            pass
                        continue
                if self._frames:
                    frame = self._frames.popleft()
                    if not self._frames:
                        self._queue_since = None
                    self._condition.notify_all()
                    return frame
                # Idle: speaking ends when the browser's estimated
                # playhead reaches the end of what was sent (the
                # cushion is still sounding after the queue drains),
                # not the moment the queue empties.
                timeout: float | None = None
                if self._playout_cursor is not None:
                    timeout = self._playout_cursor - time.monotonic()
                    if timeout <= 0:
                        self._playout_cursor = None
                        self._primed = self._prebuffer_seconds <= 0
                        self._priming_since = None
                        self._set_speaking(False)
                        self._log_stats()
                        timeout = None
                try:
                    if timeout is None:
                        await self._condition.wait()
                    else:
                        await asyncio.wait_for(self._condition.wait(), timeout)
                except TimeoutError:
                    continue

    def _log_stats(self) -> None:
        frames = int(self.stats["frames_sent"])
        if not frames:
            return
        logger.info(
            "voice.pipecat_output_stats session=%s frames=%s publish_ms_avg=%s "
            "publish_ms_max=%s queue_depth_max=%s underruns=%s",
            self._session_id,
            frames,
            round(self.stats["publish_ms_total"] / frames, 2),
            round(self.stats["publish_ms_max"], 2),
            int(self.stats["queue_depth_max"]),
            int(self.stats["underruns"]),
        )

    async def _send_loop(self) -> None:
        while True:
            try:
                await self._send_one()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the sender must not die
                # Anything outside the publish itself (frame fetch,
                # pacing, callbacks, cursor arithmetic) used to kill
                # this task silently and every later answer queued
                # into a dead pacer (2026-12-19 20:50). Name it,
                # breathe, and keep sending.
                self._sender_errors += 1
                if self._sender_errors == 1 or self._sender_errors % 100 == 0:
                    logger.error(
                        "voice.pipecat_output_sender_error session=%s errors=%s queue_depth=%s",
                        self._session_id,
                        self._sender_errors,
                        len(self._frames),
                        exc_info=True,
                    )
                await asyncio.sleep(0.05)

    async def _send_one(self) -> None:
        epoch, chunk = await self._next_frame()
        if epoch != self._epoch:
            # Queued before a flush, reached after it: stale speech
            # drops at once, never paced into the next answer's
            # cushion.
            return
        now = time.monotonic()
        if self._playout_cursor is not None and self._playout_cursor < now - 0.02:
            # Underrun: playback starved. Count it and re-prime — the
            # next frames hold until a real cushion exists again
            # instead of dribbling at generation rate.
            self.stats["underruns"] += 1
            logger.warning(
                "voice.pipecat_output_underrun session=%s underruns=%s queue_depth=%s",
                self._session_id,
                int(self.stats["underruns"]),
                len(self._frames),
            )
            self._primed = self._prebuffer_seconds <= 0
            self._priming_since = now
            self._playout_cursor = None
            # Re-queue this frame at the head and let _next_frame
            # apply the prime gate to it like any other.
            async with self._condition:
                if not self._frames and self._queue_since is None:
                    self._queue_since = now
                self._frames.appendleft((epoch, chunk))
                self._condition.notify_all()
            return
        if self._playout_cursor is None:
            self._playout_cursor = now
        due = self._playout_cursor - self._lead_seconds
        if due > now:
            await asyncio.sleep(due - now)
            if epoch != self._epoch:
                return
        try:
            async with self._send_lock:
                # A flush may have landed while this frame waited for
                # the lock behind the playback-stop.
                if epoch != self._epoch:
                    return
                if self._on_frame_sending is not None:
                    # Only now is this frame really leaving: ttfa and
                    # BotStartedSpeaking must not fire for stale
                    # speech a flush already silenced. Guarded — a
                    # callback fault never kills the sender.
                    try:
                        self._on_frame_sending()
                    except Exception:  # noqa: BLE001 - named, never fatal
                        logger.warning(
                            "voice.pipecat_output_callback_failed session=%s "
                            "callback=frame_sending",
                            self._session_id,
                            exc_info=True,
                        )
                publish_started = time.perf_counter()
                await asyncio.wait_for(self._send_audio(chunk), timeout=self._send_timeout_seconds)
                publish_ms = (time.perf_counter() - publish_started) * 1000
                self.stats["frames_sent"] += 1
                self.stats["publish_ms_total"] += publish_ms
                if publish_ms > self.stats["publish_ms_max"]:
                    self.stats["publish_ms_max"] = publish_ms
                self._last_sent_at = time.monotonic()
                if epoch == self._epoch:
                    self._epoch_frames_sent += 1
        except Exception:  # noqa: BLE001 - one frame, not the call
            # A failed/timed-out publish drops this frame; letting it
            # kill or hang the sender would silence every later
            # answer while the call still looks ready.
            self._send_failures += 1
            if self._send_failures == 1 or self._send_failures % 100 == 0:
                logger.warning(
                    "voice.pipecat_output_send_failed session=%s failures=%s",
                    self._session_id,
                    self._send_failures,
                    exc_info=True,
                )
        # Advance the playhead estimate only if this frame's epoch is
        # still live. A flush landing DURING the publish resets the
        # cursor to None under us; the old unconditional ``+=`` then
        # raised TypeError and killed the sender silently — the
        # 2026-12-19 20:50 «مفيش صوت» (greeting flushed mid-publish,
        # the whole next answer queued behind a dead sender).
        if epoch == self._epoch and self._playout_cursor is not None:
            self._playout_cursor += len(chunk) / (WIRE_RATE * 2)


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
        usage=None,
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
        #: Carrier usage in PCM bytes, shared with the output processor:
        #: caller audio in (Deepgram bills the streamed duration) and
        #: answer audio out (Sawtak synthesis). The service books the
        #: minutes into ai_usage when the call ends.
        self._usage = usage if usage is not None else {"stt_bytes": 0, "tts_bytes": 0}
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

    def usage_seconds(self) -> tuple[float, float]:
        """(stt_seconds, tts_seconds) of carrier audio this call moved."""
        rate = WIRE_RATE * 2  # PCM16 mono bytes per second
        return self._usage["stt_bytes"] / rate, self._usage["tts_bytes"] / rate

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
            # Only admitted audio reaches Deepgram, so only it books.
            self._usage["stt_bytes"] += len(chunk)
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


def _transcript_confidence(frame) -> float | None:
    """Deepgram's confidence for a transcript frame, when it carries one.

    Pipecat keeps the provider payload on ``frame.result``; the shape
    varies by transport, so read defensively and log only the number —
    never the transcript text. Confidence beside every final is what
    separates "the caller mumbled" from "the pipeline mangled clear
    speech" in the next hearing complaint.
    """
    result = getattr(frame, "result", None)
    candidates = []
    if isinstance(result, dict):
        channel = result.get("channel") or {}
        if isinstance(channel, dict):
            candidates.extend(channel.get("alternatives") or [])
        candidates.extend(result.get("alternatives") or [])
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("confidence"), (int, float)):
            return round(float(candidate["confidence"]), 3)
    direct = getattr(frame, "confidence", None)
    return round(float(direct), 3) if isinstance(direct, (int, float)) else None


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
    turn_analyzer=None,
    voice_config: dict | None = None,
    on_turn_metrics=None,
) -> PipecatCallSession:
    """Assemble the pipeline. Imports Pipecat — call only for a real call.

    ``turn_analyzer`` is the test seam for the Smart Turn gate: None
    takes the probed/built analyzer (production), an object is used
    as-is, and False disables the gate (fixed-stop VAD) explicitly.
    """
    from pipecat.audio.utils import create_stream_resampler
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        BotStoppedSpeakingFrame,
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
        MetricsFrame,
        OutputAudioRawFrame,
        StartFrame,
        TranscriptionFinalizedFrame,
        TranscriptionFrame,
        TTSStoppedFrame,
        UserStoppedSpeakingFrame,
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
        # Turn-gate marks: when the VAD noticed the pause vs when the
        # gate released the turn — the difference is what Smart Turn
        # added or saved on this turn, beside its logged verdict.
        "vad_stop_at": None,
        "turn_released_at": None,
    }
    # Whether answer audio is actually playing (paced queue non-empty /
    # sender mid-frame), shared Output -> Brain: the brain's own flag
    # only covers the instant it pushes text frames, which is not when
    # an STT error lands mid-answer. ``pending_chunks`` counts text
    # chunks pushed to TTS whose synthesis has not finished: between
    # the push and the first audio frame (Sawtak TTFA) nothing is
    # playing yet, but the bot IS speaking — speech starting in that
    # window is an interruption candidate, not speech over silence
    # (the greeting used to die exactly there: _speaking reset the
    # moment its text was pushed, ~0.7 s before any sound).
    playback: dict = {"speaking": False, "pending_chunks": 0}
    # The caller's TRUE VAD state, written by the turn gate (which
    # sees the stop it then holds) and by the brain when no gate is
    # wired. The brain's own _user_speaking stays True through a
    # Smart Turn hold, so the sustained-speech timer must read this,
    # never that: a backchannel that already ended is not sustained
    # speech, however long the gate holds its stop.
    vad_state: dict = {"speaking": False, "gate_authoritative": False}
    # Caller bytes queued into the pipeline but not yet consumed by
    # InputProcessor; PipecatCallSession.queue_audio bounds it.
    pending_input: dict[str, int] = {"bytes": 0}
    # Carrier audio bytes (STT in / TTS out) for budget booking.
    usage: dict[str, int] = {"stt_bytes": 0, "tts_bytes": 0}
    # Shop carrier sentences: the greeting the API composed for this
    # shop's dialect/name wins; failure lines follow the same dialect.
    _config = voice_config or {}
    _dialect = str(_config.get("dialect") or "egyptian")
    _greeting_default, _failure_sentence, _stt_failure_sentence = carrier_sentences(_dialect)
    _greeting_sentence = str(_config.get("greeting") or "").strip() or _greeting_default

    class InputProcessor(FrameProcessor):
        """24 kHz -> 16 kHz for Silero/STT, nothing else.

        No noise suppression here: browser echo cancellation + gain
        control already shaped the signal, and RNNoise on top of that
        (with the browser's own suppression) smeared the consonants
        Deepgram needs — clear speech transcribed as noise (production
        2026-12-19). The STT hears the voice, not a third filter.
        """

        def __init__(self) -> None:
            super().__init__()
            self._resampler = create_stream_resampler()

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, InputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                # Consumed: the pending-input bound in queue_audio can
                # admit the next slice. Decremented before resampling
                # so a slow resample cannot wedge admission shut.
                pending_input["bytes"] = max(0, pending_input["bytes"] - len(frame.audio or b""))
                if not frame.audio:
                    return
                resampled = await self._resampler.resample(frame.audio, WIRE_RATE, PIPELINE_RATE)
                if resampled:
                    await self.push_frame(
                        InputAudioRawFrame(
                            audio=resampled, sample_rate=PIPELINE_RATE, num_channels=1
                        ),
                        direction,
                    )
                return
            await self.push_frame(frame, direction)

    class TurnGateProcessor(FrameProcessor):
        """Smart Turn v3 between VAD and STT: pause is not turn-end.

        The canonical Pipecat wiring (TurnAnalyzerUserTurnStopStrategy
        inside an LLM aggregator) does not fit this pipeline — the
        brain is a processor, not an LLM service — so the gate applies
        the same contract directly to the frames this pipeline already
        speaks:

        * every audio frame is appended to the analyzer with the
          VAD's speaking state, and passes downstream untouched (the
          STT hears everything, gate or no gate);
        * a VAD stop is HELD while the analyzer judges the pause:
          COMPLETE releases it at once (Deepgram's Finalize and the
          brain's finalize timer start then, not 0.4 s of fixed VAD
          silence later); INCOMPLETE holds it until speech resumes
          (the held stop is discarded — the pause was mid-sentence)
          or the analyzer's silence ceiling
          (:data:`SMART_TURN_STOP_SECS`) ends the turn anyway;
        * analyzer failure releases the stop immediately — the gate
          may cost accuracy when it breaks, never a hung turn.

        The held frame keeps its original timestamp, so the latency
        observer still measures from when the caller actually fell
        silent, and the gate's own hold is visible in the breakdown.
        """

        def __init__(self, analyzer) -> None:
            super().__init__()
            self._analyzer = analyzer
            # append_audio divides by the analyzer's sample rate;
            # never let it reach the gate unset (see
            # _build_turn_analyzer).
            set_rate = getattr(analyzer, "set_sample_rate", None)
            if callable(set_rate):
                set_rate(PIPELINE_RATE)
            self._vad_speaking = False
            self._held_stop = None
            self._held_since: float | None = None
            self._ceiling_task: asyncio.Task | None = None

        def _cancel_ceiling(self) -> None:
            if self._ceiling_task is not None:
                if self._ceiling_task is not asyncio.current_task():
                    self._ceiling_task.cancel()
                self._ceiling_task = None

        async def _ceiling_release(self) -> None:
            # The analyzer's silence ceiling counts appended audio
            # frames; a client that stops sending PCM in silence
            # would starve it and hang the turn. Wall clock is the
            # backstop, a breath past the analyzer's own ceiling.
            try:
                await asyncio.sleep(SMART_TURN_STOP_SECS + 0.3)
            except asyncio.CancelledError:
                return
            if self._held_stop is not None:
                held, self._held_stop = self._held_stop, None
                await self._release_stop(held, decision="ceiling_timer")

        async def _release_stop(self, frame, *, decision: str) -> None:
            marks["turn_released_at"] = time.perf_counter()
            held_ms = (
                int((marks["turn_released_at"] - self._held_since) * 1000)
                if self._held_since is not None
                else 0
            )
            logger.info(
                "voice.pipecat_turn_gate session=%s decision=%s held_ms=%s",
                session_id,
                decision,
                held_ms,
            )
            self._held_stop = None
            self._held_since = None
            self._cancel_ceiling()
            await self.push_frame(frame, FrameDirection.DOWNSTREAM)
            # The turn is released: the latency observer's user-turn
            # duration ends here (VAD silence + analyzer wait).
            await self.push_frame(UserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)

        async def _judge_pause(self, frame) -> None:
            try:
                state, prediction = await self._analyzer.analyze_end_of_turn()
            except Exception:  # noqa: BLE001 - fail open, never hang a turn
                logger.warning(
                    "voice.pipecat_turn_gate_failed session=%s", session_id, exc_info=True
                )
                if self._held_stop is frame and not self._vad_speaking:
                    await self._release_stop(frame, decision="analyzer_error")
                return
            if prediction is not None:
                await self.push_frame(MetricsFrame(data=[prediction]), FrameDirection.DOWNSTREAM)
                logger.info(
                    "voice.pipecat_smart_turn session=%s complete=%s "
                    "probability=%s inference_ms=%s",
                    session_id,
                    getattr(prediction, "is_complete", None),
                    round(float(getattr(prediction, "probability", 0.0)), 3),
                    round(float(getattr(prediction, "e2e_processing_time_ms", 0.0)), 1),
                )
            from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState

            if state is EndOfTurnState.COMPLETE:
                # Speech may have resumed while judging: that verdict
                # belongs to a pause that already ended.
                if self._held_stop is frame and not self._vad_speaking:
                    await self._release_stop(frame, decision="complete")
            # INCOMPLETE: the held stop stays held; resume discards
            # it, the silence ceiling releases it.

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if direction is not FrameDirection.DOWNSTREAM:
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self._vad_speaking = True
                vad_state["speaking"] = True
                if self._held_stop is not None:
                    # Speech resumed inside the hold: the pause was
                    # mid-sentence, exactly what the gate exists to
                    # protect. The held stop never reaches the STT,
                    # so no Finalize cuts the utterance in two.
                    logger.info(
                        "voice.pipecat_turn_gate session=%s decision=resumed held_ms=%s",
                        session_id,
                        int((time.perf_counter() - (self._held_since or 0)) * 1000),
                    )
                    self._held_stop = None
                    self._held_since = None
                    self._cancel_ceiling()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, VADUserStoppedSpeakingFrame):
                self._vad_speaking = False
                # True silence starts NOW, even though the stop frame
                # itself is held for judging below.
                vad_state["speaking"] = False
                marks["vad_stop_at"] = time.perf_counter()
                self._held_since = marks["vad_stop_at"]
                self._held_stop = frame
                self._cancel_ceiling()
                self._ceiling_task = asyncio.create_task(
                    self._ceiling_release(), name="pipecat-turn-gate-ceiling"
                )
                # Judge in a task, never inline: inference (tens of
                # ms) must not queue caller audio behind it on its
                # way to the STT. Audio keeps appending while the
                # verdict is computed; a resume before the verdict
                # discards the held stop and the verdict with it.
                asyncio.create_task(self._judge_pause(frame), name="pipecat-turn-gate-judge")
                return
            if isinstance(frame, InputAudioRawFrame):
                # Audio always flows to the STT; the analyzer only
                # listens. Its silence ceiling returns COMPLETE from
                # append_audio once SMART_TURN_STOP_SECS of quiet has
                # passed since speech — that releases a held stop.
                try:
                    state = self._analyzer.append_audio(frame.audio or b"", self._vad_speaking)
                except Exception:  # noqa: BLE001 - fail open on the held stop
                    logger.warning(
                        "voice.pipecat_turn_gate_failed session=%s", session_id, exc_info=True
                    )
                    if self._held_stop is not None:
                        held, self._held_stop = self._held_stop, None
                        await self._release_stop(held, decision="analyzer_error")
                    await self.push_frame(frame, direction)
                    return
                await self.push_frame(frame, direction)
                if self._held_stop is not None:
                    from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState

                    if state is EndOfTurnState.COMPLETE:
                        held, self._held_stop = self._held_stop, None
                        await self._release_stop(held, decision="silence_ceiling")
                return
            if isinstance(frame, (EndFrame, CancelFrame)):
                self._held_stop = None
                self._cancel_ceiling()
                cleanup = getattr(self._analyzer, "cleanup", None)
                if cleanup is not None:
                    with contextlib.suppress(Exception):
                        await cleanup()
                await self.push_frame(frame, direction)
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
            self._speaker_task: asyncio.Task | None = None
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
            #: One speculative preparation refresh per utterance:
            #: interim transcripts arrive several times a second and
            #: each refresh rebuilds the measured snapshot.
            self._speculated_this_utterance = False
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
            #: Speech that started over audible bot speech (answer or
            #: greeting) and has not yet earned an interruption: it
            #: must reach BARGE_IN_MIN_WORDS of interim transcript, or
            #: sustain past BARGE_IN_SUSTAINED_SECONDS, before the bot
            #: stops. A one-word backchannel («تمام») never does.
            self._interruption_candidate = False
            self._candidate_task: asyncio.Task | None = None
            #: Deepgram confidences of the current utterance's final
            #: chunks, averaged into the turn's persisted metrics.
            self._stt_confidences: list[float] = []
            #: The running turn's metrics dict (shared with the runner),
            #: so a barge-in can stamp the interruption onto the turn it
            #: actually interrupted.
            self._active_turn_metrics: dict | None = None

        def cancel_turn(self) -> None:
            # Prefetched synthesis belongs to the interrupted answer:
            # cancel it with the turn, never let it sound later.
            sawtak_client.cancel_prefetches()
            if self._speaker_task is not None and not self._speaker_task.done():
                # Queued sentences of the interrupted answer must not
                # reach TTS after the barge-in.
                self._speaker_task.cancel()
            if self._turn_task is not None and not self._turn_task.done():
                self._turn_task.cancel()

        def _bot_audible(self) -> bool:
            """Answer/greeting audio is sounding, queued, or synthesising.

            The pacer's speaking flag covers enqueue through the
            browser's estimated playhead; ``pending_chunks`` covers
            the synthesis window before the first frame exists
            (greeting/answer TTFA — speech there must earn the
            interruption like speech over playback, or a cough at
            call open kills a greeting nobody has heard yet);
            ``_speaking`` covers the instant text frames are pushed.
            Thinking silence is NOT audible: speech over thinking is
            a new question and interrupts at once, no word floor.
            """
            return playback["speaking"] or playback["pending_chunks"] > 0 or self._speaking

        def _note_chunk_pushed(self) -> None:
            playback["pending_chunks"] += 1

        def _note_chunk_failed(self) -> None:
            playback["pending_chunks"] = max(0, playback["pending_chunks"] - 1)

        def _clear_candidate(self) -> None:
            self._interruption_candidate = False
            if self._candidate_task is not None:
                if self._candidate_task is not asyncio.current_task():
                    self._candidate_task.cancel()
                self._candidate_task = None

        async def _barge_in(self, *, reason: str) -> None:
            """Stop the bot for a real interruption, by name."""
            self._clear_candidate()
            if self._active_turn_metrics is not None:
                self._active_turn_metrics["interrupted"] = True
                self._active_turn_metrics["interruption_reason"] = reason
            logger.info("voice.pipecat_barge_in session=%s reason=%s", session_id, reason)
            self.cancel_turn()
            if self.on_barge_in is not None:
                await self.on_barge_in()
            await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)

        async def _candidate_sustained(self) -> None:
            try:
                await asyncio.sleep(BARGE_IN_SUSTAINED_SECONDS)
            except asyncio.CancelledError:
                return
            # vad_state, not _user_speaking: during a Smart Turn hold
            # the brain has not seen the VAD stop yet, so its flag is
            # stale-True for a backchannel that already ended — that
            # stale read interrupted the bot for «تمام» (2026-12-19).
            if self._interruption_candidate and vad_state["speaking"] and not self._closed:
                await self._barge_in(reason="sustained_speech")

        def discard_pending_transcript(self) -> None:
            """Drop unfinalized chunks so they cannot leak into a turn."""
            self._pending_transcript = []
            self._stt_confidences = []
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
            self._clear_candidate()
            self._cancel_interim()
            self.discard_pending_transcript()
            self.cancel_turn()

        def handoff(self) -> None:
            # A human owns the call now: no further turn is run and no
            # further synthesis is billed for a conversation the
            # assistant no longer owns.
            self._handed_off = True
            self._clear_candidate()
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
            if vad_state["speaking"] or self._user_speaking:
                # The caller is already talking: a greeting over
                # their question is the interruption, not theirs.
                logger.info("voice.pipecat_greeting_skipped session=%s", session_id)
                return
            logger.info("voice.pipecat_greeting session=%s", session_id)
            async with self._push_lock:
                if self._closed or self._handed_off:
                    return
                self._speaking = True
                try:
                    # Pending from the push until TTSStopped at the
                    # output: _speaking alone resets here, a whole
                    # Sawtak TTFA before the first sound, and speech
                    # in that window used to kill the greeting as
                    # "speech over silence".
                    self._note_chunk_pushed()
                    await self.push_frame(LLMFullResponseStartFrame())
                    await self.push_frame(LLMTextFrame(_greeting_sentence + " "))
                    await self.push_frame(LLMFullResponseEndFrame())
                except BaseException:
                    self._note_chunk_failed()
                    raise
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
                    or playback["pending_chunks"] > 0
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
                self._note_chunk_pushed()
                try:
                    await self.push_frame(LLMFullResponseStartFrame())
                    await self.push_frame(LLMTextFrame(_stt_failure_sentence + " "))
                    await self.push_frame(LLMFullResponseEndFrame())
                except BaseException:
                    self._note_chunk_failed()
                    raise

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self._user_speaking = True
                if not vad_state["gate_authoritative"]:
                    vad_state["speaking"] = True
                self._speculated_this_utterance = False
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
                if self._bot_audible():
                    # Speech over the answer/greeting: a candidate
                    # interruption, not yet a barge-in. One word
                    # («تمام») is a backchannel and the bot keeps
                    # talking; BARGE_IN_MIN_WORDS of interim, or
                    # sustained speech, stops it (see _barge_in).
                    # This also protects the greeting: it is audible
                    # speech like any answer, so a cough at call open
                    # no longer kills it, while a real question does.
                    self._clear_candidate()
                    self._interruption_candidate = True
                    self._candidate_task = asyncio.create_task(
                        self._candidate_sustained(), name="pipecat-barge-in-candidate"
                    )
                    logger.info("voice.pipecat_interruption_candidate session=%s", session_id)
                else:
                    # Bot silent or only thinking: this speech is the
                    # turn. Cancel any thinking turn it supersedes
                    # and tell TTS to stop synthesising now —
                    # synthesis/playback can outlive this processor's
                    # own speaking flag, and interrupting an idle TTS
                    # is a no-op while missing a live one bills speech
                    # nobody hears.
                    await self._barge_in(reason="speech_over_silence")
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InterruptionFrame):
                self._clear_candidate()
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
                if not vad_state["gate_authoritative"]:
                    vad_state["speaking"] = False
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
                # transcript lands. No text is logged. Its one other
                # job: an interruption candidate that reaches the
                # word floor stops the bot now, not at final.
                interim_text = (frame.text or "").strip()
                if (
                    self._interruption_candidate
                    and not self._closed
                    and not self._handed_off
                    and (
                        len(interim_text.split()) >= BARGE_IN_MIN_WORDS
                        # One-word Egyptian stop command («استنى»): the
                        # caller is telling the bot to stop, not
                        # backchannelling — interrupt on the word itself.
                        or is_stop_word_utterance(interim_text)
                    )
                ):
                    await self._barge_in(
                        reason="stop_word" if is_stop_word_utterance(interim_text) else "min_words"
                    )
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
                # Speculate on the interim: refresh the read-only
                # preparation (tenant context + measured snapshot)
                # while the caller is still speaking, so the turn
                # starts at the model even on a long call where the
                # call-open prefetch passed its TTL. The transcript
                # itself is never answered from — preparation only,
                # exactly as the GPT-Live path already does. This
                # wiring was missing in Pipecat: prefetch warmed once
                # at call open and never renewed (2026-12-19).
                speculate = getattr(turn_runner, "speculate", None)
                if speculate is not None and interim_text and not self._speculated_this_utterance:
                    self._speculated_this_utterance = True
                    with contextlib.suppress(Exception):
                        speculate(interim_text)
                if marks["first_interim_at"] is None:
                    marks["first_interim_at"] = time.perf_counter()
                    started_at = marks["speech_started_at"]
                    logger.info(
                        "voice.pipecat_stt_first_interim session=%s latency_ms=%s "
                        "chars=%s confidence=%s",
                        session_id,
                        int((marks["first_interim_at"] - started_at) * 1000)
                        if started_at is not None
                        else None,
                        len(frame.text or ""),
                        _transcript_confidence(frame),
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
                    confidence = _transcript_confidence(frame)
                    if confidence is not None:
                        self._stt_confidences.append(confidence)
                    logger.info(
                        "voice.pipecat_stt_final_chunk session=%s chars=%s "
                        "confidence=%s finalized=%s",
                        session_id,
                        len(text),
                        confidence,
                        bool(getattr(frame, "finalized", False)),
                    )
                    self._pending_transcript.append(text)
                if getattr(frame, "finalized", False):
                    await self._flush_pending_transcript()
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
                await self._flush_pending_transcript()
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
                await self._flush_pending_transcript()

        async def _flush_pending_transcript(self) -> None:
            """Start exactly one turn from all final chunks received."""
            if self._pending_flush_task is not None:
                current = asyncio.current_task()
                if self._pending_flush_task is not current:
                    self._pending_flush_task.cancel()
                self._pending_flush_task = None
            chunks = self._pending_transcript
            self._pending_transcript = []
            confidences, self._stt_confidences = self._stt_confidences, []
            self._last_interim_text = ""
            text = " ".join(chunks).strip()
            if not text or self._handed_off or self._closed:
                self._clear_candidate()
                return
            if self._interruption_candidate:
                # Speech that started over the bot, judged at final:
                # under the word floor while the bot is STILL talking
                # is a backchannel — discarded, the answer continues.
                # (If the bot has since finished, the same word may
                # be an answer to its question: it becomes a turn.)
                # At/over the floor, interim never fired (STT lag):
                # interrupt now, then run the turn. A one-word stop
                # command is never a backchannel, floor or not.
                if (
                    len(text.split()) < BARGE_IN_MIN_WORDS
                    and not is_stop_word_utterance(text)
                    and self._bot_audible()
                ):
                    logger.info(
                        "voice.pipecat_backchannel_discarded session=%s words=%s",
                        session_id,
                        len(text.split()),
                    )
                    self._clear_candidate()
                    return
                await self._barge_in(
                    reason="stop_word_final" if is_stop_word_utterance(text) else "min_words_final"
                )
            now = time.perf_counter()
            marks["transcript_at"] = now
            marks["first_audio_ms"] = None
            marks["vad_stop_to_first_audio_ms"] = None
            marks["latency_total_ms"] = None
            ended_at = marks["speech_ended_at"]
            vad_stop_at = marks["vad_stop_at"]
            logger.info(
                "voice.pipecat_transcript_finalized session=%s chars=%s chunks=%s "
                "speech_end_to_final_ms=%s vad_stop_to_final_ms=%s",
                session_id,
                len(text),
                len(chunks),
                max(0, int((now - ended_at) * 1000)) if ended_at is not None else None,
                max(0, int((now - vad_stop_at) * 1000)) if vad_stop_at is not None else None,
            )
            self.cancel_turn()
            self._turn_number += 1
            # Per-turn metrics, persisted on the turn row (initially by
            # the brain's record, completed by the carrier after the
            # answer) — latency/confidence/interruption used to live
            # only in the log lines above.
            metrics: dict = {
                "runtime": "pipecat",
                "dialect": _dialect,
                "stt_confidence": (
                    round(sum(confidences) / len(confidences), 3) if confidences else None
                ),
                "speech_end_to_final_ms": (
                    max(0, int((now - ended_at) * 1000)) if ended_at is not None else None
                ),
                "interrupted": False,
            }
            self._turn_task = asyncio.create_task(
                self._run_turn(text, self._turn_number, metrics), name="pipecat-turn"
            )

        async def _run_turn(
            self, transcript: str, turn_number: int, metrics: dict | None = None
        ) -> None:
            """One brain turn, spoken as it is written.

            The answer round streams (on_delta): each complete sentence
            goes to TTS the moment the model finishes it, and the next
            sentence prefetches while the current one plays. Waiting
            for the whole answer before speaking was 6.4-9.3 s of
            silence per turn (production 2026-12-19). But the numbers
            gate judges the FINAL answer, and a draft sentence already
            spoken cannot be unspoken — so streamed prose speaks at
            once, while the first streamed sentence carrying a numeral
            (and everything after it, to keep order) is HELD until the
            gated final text arrives and reconciliation speaks it from
            there. A final that diverges from the streamed prose is
            logged by name and only its unspoken sentences are added —
            never a repeat.
            """
            started = time.perf_counter()
            buffer = ""
            spoken: list[str] = []
            queue: asyncio.Queue = asyncio.Queue()
            speaker_task: asyncio.Task | None = None
            first_sentence_ms: int | None = None
            first_delta_ms: int | None = None
            first_tool_result_ms: int | None = None
            held_for_gate = 0
            holding = False
            metrics = metrics if metrics is not None else {"runtime": "pipecat"}
            self._active_turn_metrics = metrics

            async def finish_metrics() -> None:
                """Complete + persist this turn's metrics; never raises."""
                metrics.update(
                    {
                        "first_delta_ms": first_delta_ms,
                        "first_sentence_ms": first_sentence_ms,
                        "first_tool_result_ms": first_tool_result_ms,
                        "transcript_to_first_audio_ms": marks["first_audio_ms"],
                        "vad_stop_to_first_audio_ms": marks.get("vad_stop_to_first_audio_ms"),
                        "latency_total_ms": marks.get("latency_total_ms"),
                        "turn_ms": int((time.perf_counter() - started) * 1000),
                        "held_for_numbers_gate": held_for_gate,
                        "streamed_sentences": len(spoken),
                    }
                )
                if self._active_turn_metrics is metrics:
                    self._active_turn_metrics = None
                if on_turn_metrics is not None:
                    try:
                        await on_turn_metrics(dict(metrics))
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001 - metrics never break a call
                        logger.warning(
                            "voice.pipecat_turn_metrics_failed session=%s",
                            session_id,
                            exc_info=True,
                        )

            async def speaker() -> None:
                async with self._push_lock:
                    self._speaking = True
                    try:
                        while True:
                            item = await queue.get()
                            if item is None:
                                break
                            # Each chunk is its own LLM response:
                            # Pipecat's TTS aggregator holds text
                            # until response end (CI 2026-12-19 log:
                            # one generation for the whole answer),
                            # so one response per answer would delay
                            # the first clause/sentence until the
                            # model finished. A clause also speaks
                            # sentence-final; reconciliation keeps
                            # the original text.
                            # The SAME canonical text the prefetch
                            # keyed on: a clause prefetched as «…،»
                            # and spoken as «….» never matched, and
                            # its producer held a synthesis slot
                            # forever.
                            speakable = speakable_sentence(item)
                            self._note_chunk_pushed()
                            await self.push_frame(LLMFullResponseStartFrame())
                            await self.push_frame(LLMTextFrame(speakable + " "))
                            await self.push_frame(LLMFullResponseEndFrame())
                    finally:
                        self._speaking = False

            def enqueue_sentence(sentence: str, *, streamed: bool = False) -> None:
                nonlocal speaker_task, first_sentence_ms, held_for_gate, holding
                sentence = sentence.strip()
                if not sentence:
                    return
                if streamed and (holding or sentence_carries_numeral(sentence)):
                    # Draft figure: held for the numbers gate. The
                    # gated final text speaks it (reconciliation below)
                    # or the gate has already removed it — either way
                    # the ear only hears figures the gate passed.
                    # Everything streamed after it holds too, so order
                    # is never scrambled around the held sentence.
                    if not holding:
                        logger.info(
                            "voice.pipecat_streamed_held_for_numbers_gate session=%s",
                            session_id,
                        )
                    holding = True
                    held_for_gate += 1
                    return
                if first_sentence_ms is None:
                    first_sentence_ms = int((time.perf_counter() - started) * 1000)
                if speaker_task is None:
                    speaker_task = asyncio.create_task(speaker(), name="pipecat-speaker")
                    self._speaker_task = speaker_task
                else:
                    # Overlap the next synthesis with current playback.
                    sawtak_client.prefetch(sentence)
                spoken.append(sentence)
                queue.put_nowait(sentence)

            async def on_partial(outcome: dict) -> None:
                # A finished tool read, handed over the moment it
                # lands. Its raw result is NEVER spoken — figures
                # reach the ear only through the model's validated
                # answer. Wiring this callback is what enables early
                # tool execution in the runtime (plain reads start
                # while the model still writes the round); Pipecat
                # never passed it, so every read waited for the
                # whole round (2026-12-19).
                nonlocal first_tool_result_ms
                if first_tool_result_ms is None:
                    first_tool_result_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "voice.pipecat_tool_result session=%s tool=%s status=%s at_ms=%s",
                    session_id,
                    outcome.get("name"),
                    outcome.get("status"),
                    int((time.perf_counter() - started) * 1000),
                )

            async def on_delta(delta: str) -> None:
                nonlocal buffer, first_delta_ms
                if first_delta_ms is None and delta:
                    first_delta_ms = int((time.perf_counter() - started) * 1000)
                buffer += delta
                sentences, buffer = extract_complete_sentences(buffer)
                for sentence in sentences:
                    enqueue_sentence(sentence, streamed=True)
                if not spoken:
                    # First sound waits for the first CLAUSE, not the
                    # first full sentence: Sawtak synthesises one
                    # complete text per request, so a short first
                    # phrase starts speaking while the model writes
                    # the rest of its sentence.
                    phrase, buffer = extract_first_phrase(buffer)
                    if phrase:
                        enqueue_sentence(phrase, streamed=True)
                else:
                    # A long clause at an Arabic comma can speak while
                    # the model writes the rest of a later sentence;
                    # the tail dedupe below joins spoken clauses back
                    # against the final text, so nothing repeats.
                    comma = buffer.rfind("،")
                    if comma >= 24 and len(buffer) >= 48:
                        enqueue_sentence(buffer[: comma + 1], streamed=True)
                        buffer = buffer[comma + 1 :].strip()
                if len(buffer) > MAX_SENTENCE_CHARS:
                    # An unpunctuated run must not hold speech hostage
                    # to a terminator that may never come.
                    cut = buffer.rfind(" ", 0, MAX_SENTENCE_CHARS)
                    if cut <= 0:
                        cut = MAX_SENTENCE_CHARS
                    enqueue_sentence(buffer[:cut], streamed=True)
                    buffer = buffer[cut:].strip()

            import inspect

            params = inspect.signature(turn_runner).parameters
            accepts_delta = "on_delta" in params or any(
                param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
            )
            accepts_partial = "on_partial" in params or any(
                param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
            )
            accepts_metrics = "turn_metrics" in params or any(
                param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
            )
            try:
                extra = {"on_partial": on_partial} if accepts_partial else {}
                if accepts_metrics:
                    extra["turn_metrics"] = metrics
                if accepts_delta:
                    answer = await turn_runner(
                        transcript,
                        f"pipecat:{session_id}:{turn_number}:{uuid.uuid4().hex[:8]}",
                        on_delta=on_delta,
                        **extra,
                    )
                else:
                    answer = await turn_runner(
                        transcript,
                        f"pipecat:{session_id}:{turn_number}:{uuid.uuid4().hex[:8]}",
                        **extra,
                    )
            except asyncio.CancelledError:
                logger.info("voice.pipecat_turn_cancelled session=%s", session_id)
                metrics["interrupted"] = True
                metrics.setdefault("interruption_reason", "cancelled")
                sawtak_client.cancel_prefetches()
                if speaker_task is not None:
                    speaker_task.cancel()
                await finish_metrics()
                raise
            except Exception:  # noqa: BLE001 - spoken failure, never silence
                logger.exception("voice.pipecat_turn_failed session=%s", session_id)
                answer = ""
            if self._closed or self._handed_off:
                if speaker_task is not None:
                    speaker_task.cancel()
                await finish_metrics()
                return
            sentences = split_sentences(answer or "") or [_failure_sentence]
            # The streamed head may be a first PHRASE/clause plus
            # sentence fragments, not whole sentences: reconcile on
            # joined text first, so a clause already spoken is never
            # re-spoken inside its whole sentence.
            spoken_text = " ".join(spoken)
            final_text = " ".join(sentences)
            if spoken and final_text.startswith(spoken_text):
                remainder = final_text[len(spoken_text) :].strip()
                tail = split_sentences(remainder) if remainder else []
            elif spoken and sentences[: len(spoken)] == spoken:
                tail = sentences[len(spoken) :]
            elif spoken:
                logger.warning(
                    "voice.pipecat_streamed_final_mismatch session=%s "
                    "streamed_sentences=%s final_sentences=%s",
                    session_id,
                    len(spoken),
                    len(sentences),
                )
                tail = [
                    sentence
                    for sentence in sentences
                    if sentence not in spoken
                    and not any(sentence.startswith(part) for part in spoken)
                ]
            else:
                # Nothing streamed (no delta path): group whole
                # sentences into synthesis chunks as before.
                tail = group_sentences_for_synthesis(sentences)
            for sentence in tail:
                enqueue_sentence(sentence)
            logger.info(
                "voice.pipecat_turn session=%s chars=%s sentences=%s "
                "streamed_sentences=%s first_delta_ms=%s first_sentence_ms=%s "
                "first_tool_result_ms=%s turn_ms=%s",
                session_id,
                len(answer or ""),
                len(sentences),
                len(spoken),
                first_delta_ms,
                first_sentence_ms,
                first_tool_result_ms,
                int((time.perf_counter() - started) * 1000),
            )
            if speaker_task is not None:
                queue.put_nowait(None)
                await speaker_task
            await finish_metrics()
            # Renew the read-only preparation for the NEXT turn while
            # this answer plays: a long call must not fall off the
            # prefetch TTL and pay identity+snapshot inline again.
            renew = getattr(turn_runner, "renew", None)
            if renew is not None and not self._closed and not self._handed_off:
                with contextlib.suppress(Exception):
                    renew()

    class OutputProcessor(FrameProcessor):
        """Answer PCM to the relay via :class:`PacedAudioOutput`.

        The pacer owns the jitter lead, bounded backpressure and the
        epoch flush; this processor only translates Pipecat frames.
        ``flush()`` — barge-in, handoff, close, provider failure —
        empties the pacer and sends a playback-stop control frame, so
        the browser discards speech it already scheduled instead of
        playing it over the caller.
        """

        def __init__(self) -> None:
            super().__init__()
            #: BotStarted/StoppedSpeaking frames are what Pipecat's
            #: UserBotLatencyObserver closes a turn measurement on;
            #: a transport normally emits them, this pipeline's
            #: transport is the pacer, so it emits them here —
            #: started when the first frame actually leaves for the
            #: browser, stopped when the pacer goes idle/flushes.
            self._bot_speaking_announced = False

            def _announce(speaking: bool) -> None:
                if speaking == self._bot_speaking_announced:
                    return
                self._bot_speaking_announced = speaking
                frame = BotStartedSpeakingFrame() if speaking else BotStoppedSpeakingFrame()
                asyncio.create_task(
                    self.push_frame(frame, FrameDirection.DOWNSTREAM),
                    name="pipecat-bot-speaking-frame",
                )

            def _mark_first_audio() -> None:
                _announce(True)
                if marks["transcript_at"] is not None and marks["first_audio_ms"] is None:
                    marks["first_audio_ms"] = int(
                        (time.perf_counter() - marks["transcript_at"]) * 1000
                    )
                    vad_stop_at = marks["vad_stop_at"]
                    marks["vad_stop_to_first_audio_ms"] = (
                        int((time.perf_counter() - vad_stop_at) * 1000)
                        if vad_stop_at is not None
                        else None
                    )
                    logger.info(
                        "voice.pipecat_ttfa session=%s transcript_to_first_audio_ms=%s "
                        "vad_stop_to_first_audio_ms=%s",
                        session_id,
                        marks["first_audio_ms"],
                        int((time.perf_counter() - vad_stop_at) * 1000)
                        if vad_stop_at is not None
                        else None,
                    )

            def _speaking_change(speaking: bool) -> None:
                playback["speaking"] = speaking
                if not speaking:
                    _announce(False)

            self._pacer = PacedAudioOutput(
                send_audio=send_audio,
                send_playback_stop=send_playback_stop,
                session_id=str(session_id),
                on_speaking_change=_speaking_change,
                on_frame_sending=_mark_first_audio,
            )

        async def flush(self, *, force: bool = False) -> None:
            # Whatever was synthesising is interrupted with the
            # playback: an interrupted context may never push its
            # TTSStopped, and a leaked pending count would make every
            # later utterance an interruption candidate forever.
            playback["pending_chunks"] = 0
            await self._pacer.flush(force=force)

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, StartFrame):
                await self._pacer.start()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, (EndFrame, CancelFrame)):
                await self.flush(force=True)
                await self._pacer.stop()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, InterruptionFrame):
                await self.flush()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, TTSStoppedFrame) and direction is FrameDirection.DOWNSTREAM:
                playback["pending_chunks"] = max(0, playback["pending_chunks"] - 1)
                await self._pacer.mark_utterance_end()
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, OutputAudioRawFrame) and direction is FrameDirection.DOWNSTREAM:
                if frame.audio:
                    usage["tts_bytes"] += len(frame.audio)
                    # Backpressure, not dropping: a full pacer queue
                    # waits here. Barge-in does not wait behind this —
                    # interrupt()/on_barge_in flush the pacer directly,
                    # the epoch moves, and this enqueue abandons the
                    # interrupted answer's remaining audio at once.
                    await self._pacer.enqueue(frame.audio)
                return
            await self.push_frame(frame, direction)

    brain = BrainProcessor()
    stt = stt_service if stt_service is not None else build_deepgram_stt_service(stt_config)
    tts = build_sawtak_tts_service(sawtak_client)
    output = OutputProcessor()
    brain.on_barge_in = output.flush
    vad_analyzer, probed_turn = _take_probed_analyzers()
    if turn_analyzer is None:
        turn_analyzer = probed_turn
    elif turn_analyzer is False:
        turn_analyzer = None
    # The VAD stop must match the gate this call actually runs with,
    # whichever path supplied the analyzer.
    vad_analyzer.params.stop_secs = (
        VAD_STOP_SECS_WITH_TURN_GATE if turn_analyzer is not None else VAD_STOP_SECS_FALLBACK
    )
    processors = [InputProcessor(), VADProcessor(vad_analyzer=vad_analyzer)]
    if turn_analyzer is not None:
        # The gate sees the true VAD stop first (and holds it); the
        # brain processing the earlier start afterwards must not
        # overwrite that truth back to speaking.
        vad_state["gate_authoritative"] = True
        processors.append(TurnGateProcessor(turn_analyzer))
    processors.extend([stt, brain, tts, output])
    pipeline = Pipeline(processors)
    logger.info(
        "voice.pipecat_pipeline_config session=%s turn_gate=%s vad_stop_secs=%s",
        session_id,
        turn_analyzer is not None,
        vad_analyzer.params.stop_secs,
    )
    # Per-turn latency breakdown (VAD stop -> bot speaking, split by
    # owner: VAD silence, turn gate, STT, brain, TTS): the numbers
    # that name the next optimisation instead of another guess.
    # Metrics were already enabled; nothing consumed them before.
    from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver

    latency_observer = UserBotLatencyObserver()

    @latency_observer.event_handler("on_latency_breakdown")
    async def _log_latency_breakdown(observer, breakdown):
        # Persisted on the turn row via finish_metrics, not only logged.
        marks["latency_total_ms"] = int(breakdown.total_secs * 1000)
        contributions = " ".join(
            f"{c.key}={int(c.duration_secs * 1000)}ms" for c in breakdown.contributions
        )
        ttfb = " ".join(f"{m.processor}={int(m.duration_secs * 1000)}ms" for m in breakdown.ttfb)
        logger.info(
            "voice.pipecat_latency session=%s total_ms=%s measured_from=%s "
            "user_turn_ms=%s contributions=[%s] ttfb=[%s]",
            session_id,
            int(breakdown.total_secs * 1000),
            breakdown.measured_from,
            int(breakdown.user_turn_secs * 1000) if breakdown.user_turn_secs is not None else None,
            contributions,
            ttfb,
        )

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=PIPELINE_RATE,
            audio_out_sample_rate=WIRE_RATE,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
        observers=[latency_observer],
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
        usage=usage,
    )


def probe_audio_stack() -> str | None:
    """Why the Pipecat audio stack cannot run here, or None when it can.

    Importing Pipecat + Silero once at unit start turns a
    missing/broken native dependency into a refused call with a named
    reason, instead of a pipeline that dies after the caller said hello.
    The probed analyzers are kept for the first pipeline build to
    consume: one Silero + Smart Turn load per cold start, not a probe
    load plus a build load. Called at workers start (warm preload,
    memory-gated by the service) so the first call does not pay the
    cold import inside its setup — 11.5 s of the first call after a
    deploy (production 2026-12-19). Smart Turn failing to build is
    NOT a refusal: the call runs on the fixed-stop VAD instead.
    """
    with _probe_lock:
        return _probe_audio_stack_locked()


def _probe_audio_stack_locked() -> str | None:
    global _probed_vad_analyzer, _probed_turn_analyzer
    if _probed_vad_analyzer is not None:
        return None
    try:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.services.deepgram.stt import DeepgramSTTService  # noqa: F401

        turn = _build_turn_analyzer()
        _probed_vad_analyzer = SileroVADAnalyzer(
            sample_rate=PIPELINE_RATE, params=_vad_params(turn_gate=turn is not None)
        )
        _probed_turn_analyzer = turn
    except Exception as exc:  # noqa: BLE001 - the refusal names it
        _probed_vad_analyzer = None
        _probed_turn_analyzer = None
        return f"Pipecat audio stack unavailable: {type(exc).__name__}: {exc}"
    return None
