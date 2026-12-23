"""One live call, driven from our side.

GPT-Live holds the microphone and the speaker; this loop holds the CALL. It owns
the provider session, pushes caller audio in, takes model audio out to the sink,
and hands every delegation to ``ClientDelegationService`` — which answers with the
same assistant turn the text path runs.

What it deliberately does NOT do: decide who the caller is, which shop they
reached, what they may see, or whether the call may continue. Those are the
control plane's, and by the time a frame reaches this loop they are already
decided.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.modules.voice.application.client_delegation import DELEGATION_CREATED
from app.modules.voice.runtime.gpt_live import GptLiveProtocolError

logger = logging.getLogger(__name__)

OUTPUT_AUDIO_DELTA = "session.output_audio.delta"
INPUT_TRANSCRIPT_DELTA = "session.input_transcript.delta"
OUTPUT_TRANSCRIPT_DELTA = "session.output_transcript.delta"
SESSION_CLOSED = "session.closed"

#: How much of what the caller said is kept. Enough to understand "yes", a
#: correction like "الخميس مش الجمعة", or a detail given three sentences ago;
#: short enough that one long call cannot grow without bound.
TRANSCRIPT_HISTORY_CHARS = 2000


class TranscriptBuffer:
    """What the caller said, so a delegation can be answered with it.

    The gateway sends transcript fragments, never the task text on the delegation
    itself, and a fragment is not a turn. Two things are therefore kept apart:

    * ``pending`` — everything said since the last answered delegation, which is
      the question being asked right now;
    * ``history`` — a bounded tail of the whole call, used when a delegation
      arrives before any fresh fragment (the caller was already talking).

    ``take()`` empties ``pending`` so the next delegation cannot be answered with
    the previous question.
    """

    def __init__(self, limit: int = TRANSCRIPT_HISTORY_CHARS) -> None:
        self._limit = limit
        self._pending: list[str] = []
        self._history: list[str] = []
        self._answered = 0

    def append(self, text: str) -> None:
        if not text:
            return
        self._pending.append(text)
        self._history.append(text)
        self._trim()

    def pending_text(self) -> str:
        return "".join(self._pending).strip()

    def take(self) -> str:
        """The current question, and forget it.

        The history fallback exists for the FIRST delegation of a call, where the caller may have
        been talking before the loop started reading fragments. After that, an empty pending means
        the caller said nothing new, and answering with the tail of the history would answer a
        question that was already answered - so it returns nothing and the delegation is skipped.
        """
        question = "".join(self._pending).strip()
        self._pending.clear()
        if question:
            self._answered += 1
            return question
        if self._answered == 0:
            return "".join(self._history)[-self._limit :].strip()
        return ""

    def _trim(self) -> None:
        # Both sides are bounded: a caller who talks for ten minutes before a
        # delegation must not turn the question into an unbounded prompt.
        for name in ("_history", "_pending"):
            joined = "".join(getattr(self, name))
            if len(joined) > self._limit:
                setattr(self, name, [joined[-self._limit :]])


class LiveCallLoop:
    """The pump between one GPT-Live session and one voice session."""

    def __init__(
        self,
        provider,
        delegations,
        *,
        audio_sink: Callable[[bytes], None],
        transcript_provider: Callable[[], str] | None = None,
        on_partial_transcript: Callable[[str, str], Awaitable[None]] | None = None,
        on_visual_context: Callable[[object], None] | None = None,
        on_speculative_partial: Callable[[str], None] | None = None,
    ) -> None:
        self._provider = provider
        self._delegations = delegations
        self._audio_sink = audio_sink
        self._transcripts = TranscriptBuffer()
        self._transcript_provider = transcript_provider
        # Interim captions for the browser: (role, text) per fragment. Partials are
        # display-only — they never reach transcript_sync, which stays the ONLY
        # writer of final turns. A slow or failing callback must never stall audio.
        self._on_partial_transcript = on_partial_transcript
        # The card on the owner's screen (visual assistant): a reference only,
        # resolved into facts at turn time. The callback hands it to the turn
        # runner, which is built before this loop exists.
        self._on_visual_context = on_visual_context
        # Read-only speculation on partial transcripts: fired (never awaited)
        # as the caller's words accumulate, so preparation overlaps speech.
        self._on_speculative_partial = on_speculative_partial
        self._visual_context = None
        self._voice_session_id: str | None = None
        self._provider_session: str | None = None
        self._closed = False
        #: True between a caller's interrupt and the model's next turn. The model
        #: owns the end of its own turn, so we cannot ask it to stop; what we can
        #: do is stop playing it. Dropping the deltas IS the barge-in.
        self._muted = False
        #: A handoff means a person is taking the call. From that moment the model
        #: is no longer the shop's voice: nothing it produces is played and no
        #: further turn is run, because the staff member is the one answering now.
        self._handed_off = False
        #: The delegation being answered, and every one still running. A turn takes seconds; the
        #: pump must not take them. ``_delegation_at`` is when the gateway said the caller stopped
        #: speaking, which is the only end-of-speech mark we are given, and ``_answered_at`` is
        #: when the words came back to be spoken.
        self._delegation_task: asyncio.Task | None = None
        self._delegation_tasks: list[asyncio.Task] = []
        self._delegation_at: float | None = None
        self._answered_at: float | None = None
        #: Delegations still waiting for their first audio byte, oldest
        #: first: {"arrived": perf_counter, "first_audio_at": float|None}.
        #: With streamed partials the first useful audio lands MID-turn,
        #: long before the delegation completes — stamping it only after
        #: the final reply (the old _answered_at gate) measured the last
        #: part's audio and called it the first.
        self._awaiting_audio: list[dict[str, float | None]] = []
        #: The measured phases of the last answered turn, in ms. Every key is a perf_counter mark
        #: around the thing it names; nothing here is estimated.
        self.last_turn_latency: dict[str, int] | None = None
        self.counts: dict[str, int] = {}

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def provider_session_id(self) -> str | None:
        """The provider session this call opened, for the session record."""
        return self._provider_session

    def set_visual_context(self, ref) -> None:
        """The owner focused (or cleared) a card on the call screen."""
        self._visual_context = ref
        if self._on_visual_context is not None:
            self._on_visual_context(ref)

    @property
    def visual_context(self):
        return self._visual_context

    async def start(self, *, voice_session_id, config: dict[str, Any]) -> str:
        """Open the model session. Returns the provider's session id."""
        if self._provider_session is not None:
            raise GptLiveProtocolError("this call already has a session")
        self._voice_session_id = str(voice_session_id)
        self._provider_session = await self._provider.create_session(config)
        logger.info(
            "voice.live_started voice_session=%s provider_session=%s",
            self._voice_session_id,
            self._provider_session,
        )
        return self._provider_session

    async def interrupt(self) -> None:
        """The caller talked over the model: silence our side now.

        The provider is not asked to cancel - GPT-Live has no such frame, and it does not need
        one: it is full-duplex, so it hears the caller's own audio and ends its turn itself. That
        is why caller audio keeps flowing while we are muted (see ``push_audio``). What this loop
        guarantees is local and immediate: no further model audio reaches the sink until the
        caller speaks again or a delegation is answered.
        """
        if self._closed:
            return
        self._muted = True
        interrupt = getattr(self._provider, "interrupt", None)
        if interrupt is not None and self._provider_session is not None:
            # The provider's interrupt is a coroutine: awaiting it is the whole
            # point. Calling it without await left the model session unaware and
            # printed "coroutine was never awaited" on a real run.
            result = interrupt(self._provider_session)
            if asyncio.iscoroutine(result):
                await result

    async def handoff(self) -> None:
        """A human takes the call: silence the model and stop answering for the shop.

        Moving the session's stored state to HANDOFF_PENDING did not reach the call, so a
        successful handoff left the assistant talking over the person who had just picked up,
        and the loop kept running paid turns for a conversation it no longer owned. Handoff is
        interrupt plus a latch: the speaker stays off even when the caller speaks again, and a
        delegation is recorded but not answered.
        """
        if self._closed:
            return
        self._handed_off = True
        await self.interrupt()

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def handed_off(self) -> bool:
        return self._handed_off

    async def _emit_partial(self, role: str, text: str) -> None:
        """Forward one interim caption. Never raises: a caption must not stall audio."""
        callback = self._on_partial_transcript
        if callback is None or not text:
            return
        try:
            await callback(role, text)
        except Exception:  # noqa: BLE001 — the call matters more than the caption
            logger.debug("voice.partial_transcript_failed role=%s", role, exc_info=True)

    async def push_audio(self, pcm: bytes) -> None:
        """Send caller audio. A closed call accepts nothing: silence is not a frame.

        After a handoff the frames are dropped instead: the person who took the call is listening
        to the customer, and paying the model to listen to a conversation it may not answer is
        both wrong and billable.
        """
        if self._closed or self._provider_session is None:
            raise GptLiveProtocolError("the call is closed")
        if self._handed_off:
            return
        await self._provider.stream_audio(self._provider_session, pcm)

    async def pump(self) -> str:
        """Read one frame and do what it asks. Returns what happened.

        The caller owns the loop: it decides how many frames to read and when to
        stop, so a slow delegation never blocks audio for longer than one frame.
        """
        if self._closed or self._provider_session is None:
            return "closed"
        event = await self._provider.next_event(self._provider_session)
        kind = str(event.get("type") or "")

        if kind == OUTPUT_AUDIO_DELTA:
            delta = event.get("delta")
            if not (isinstance(delta, str) and delta):
                return "ignored"
            if self._handed_off:
                # A person owns the call now: what the model still produces is not the shop.
                return self._count("handed_off")
            if self._muted:
                # The caller interrupted: the rest of this model turn is not played.
                return self._count("muted")
            self._note_first_audio()
            self._audio_sink(_decode(delta))
            return self._count("audio")

        if kind == INPUT_TRANSCRIPT_DELTA:
            # Only the caller's own words answer a delegation; what the model said
            # is never fed back to it as the question.
            delta = event.get("delta")
            if isinstance(delta, str) and delta:
                self._transcripts.append(delta)
                if self._on_speculative_partial is not None and not self._handed_off:
                    try:
                        self._on_speculative_partial(self._transcripts.pending_text())
                    except Exception:  # noqa: BLE001 — speculation never stalls audio
                        logger.debug("voice.speculation_failed", exc_info=True)
                # Live caption: the browser shows the words while they are spoken,
                # not only when the turn completes. A partial is never a turn.
                await self._emit_partial("user", delta)
                # The caller talking again is a new turn: the speaker comes back - unless the
                # call was handed to a person, where coming back is exactly the failure.
                if not self._handed_off:
                    self._muted = False
                return self._count("transcript")
            return "ignored"

        if kind == OUTPUT_TRANSCRIPT_DELTA:
            # The model's spoken words, captioned live. The stored answer is still the
            # text turn the delegation runs — this caption is display-only, never
            # written to the thread. Without a caption listener the frame is still
            # "ignored", exactly as before: the model's words are never fed back
            # to it as the question, and nothing else reads them here.
            delta = event.get("delta")
            if isinstance(delta, str) and delta and self._on_partial_transcript is not None:
                await self._emit_partial("assistant", delta)
                return self._count("transcript")
            return "ignored"

        if kind == SESSION_CLOSED:
            # The model closed the call (timeout, provider decision). Nothing is
            # sent after this: the loop reports it and the control plane closes
            # the voice session, so usage stops with the call.
            self._closed = True
            return self._count("closed")

        if kind == DELEGATION_CREATED:
            if self._handed_off:
                # The words are still in the buffer for the record; the answer belongs to staff.
                return self._count("handed_off")
            transcript = self._current_transcript()
            if not transcript.strip():
                # Nothing new was said, so there is nothing to answer. Running the turn anyway
                # would answer the previous question a second time and bill for it.
                return self._count("no_transcript")
            # An answer is about to be spoken, so the mute must not swallow it.
            self._muted = False
            self._delegation_at = time.perf_counter()
            self._answered_at = None
            self._awaiting_audio.append({"arrived": self._delegation_at, "first_audio_at": None})
            self._delegation_task = self._start_delegation(event, transcript)
            return self._count("delegating")

        return "ignored"

    def _start_delegation(self, event: dict[str, Any], transcript: str) -> asyncio.Task:
        """Answer one delegation off the pump, after the one before it.

        The pump used to await the whole assistant turn here: a measured turn is seconds, and for
        all of them the loop read no provider frame at all - model audio, the caller's next words
        and ``session.closed`` all sat unread in the socket. The docstring above promised "a slow
        delegation never blocks audio for longer than one frame" and the code did the opposite.
        The turn now runs as its own task, chained behind the previous one so two delegations are
        still answered in the order they were asked (the turn runner takes a per-thread row lock,
        and answering out of order would speak the second answer to the first question).
        """
        previous = self._delegation_task
        session_id = self._provider_session
        arrived = self._delegation_at or time.perf_counter()

        async def run() -> str:
            if previous is not None:
                # A failed earlier turn is the earlier turn's problem; this one still runs.
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await previous
            began = time.perf_counter()
            try:
                outcome = await self._delegations.on_event(
                    session_id,
                    event,
                    transcript=transcript,
                )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a task's exception would otherwise vanish
                logger.warning("voice.delegation_task_failed", exc_info=True)
                outcome = "failed"
            self._note_delegation_done(arrived, began)
            self._count(outcome)
            return outcome

        task = asyncio.get_running_loop().create_task(run())
        self._delegation_tasks = [t for t in self._delegation_tasks if not t.done()]
        self._delegation_tasks.append(task)
        return task

    async def settle(self) -> None:
        """Wait for every delegation still being answered: a call's end waits for its own turns."""
        tasks = [t for t in self._delegation_tasks if not t.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _note_delegation_done(self, arrived: float, began: float) -> None:
        """Keep what the turn cost up to the moment its words were ready to be spoken."""
        self._answered_at = time.perf_counter()
        timing = dict(getattr(self._delegations, "last_timing", None) or {})
        #: Time spent behind the previous delegation, before this turn's own work started.
        timing["wait_ms"] = int((began - arrived) * 1000)
        timing["speech_end_to_reply_ms"] = int((self._answered_at - arrived) * 1000)
        # First audio may already have played from a streamed part while
        # this turn was still running; that stamp belongs to THIS turn.
        entry = next((e for e in self._awaiting_audio if e["arrived"] == arrived), None)
        if entry is not None and entry["first_audio_at"] is not None:
            first_audio_ms = int((entry["first_audio_at"] - arrived) * 1000)
            timing["first_audio_ms"] = first_audio_ms
            timing["speech_end_to_audio_ms"] = first_audio_ms
            self._awaiting_audio.remove(entry)
        self.last_turn_latency = timing
        self._log_turn_latency()

    def _note_first_audio(self) -> None:
        """Stamp the first audio byte of the oldest delegation still waiting for one.

        ``first_audio_ms`` is speech-end (the delegation) to that byte —
        the silence the caller actually sat through, whether the byte came
        from a streamed part mid-turn or from the final reply. The old
        reply-to-audio stamp only ever fired after the turn completed, so
        a fast first part was invisible and the final part's audio was
        reported as the first.
        """
        now = time.perf_counter()
        entry = next((e for e in self._awaiting_audio if e["first_audio_at"] is None), None)
        if entry is None:
            return
        entry["first_audio_at"] = now
        arrived = entry["arrived"]
        assert arrived is not None
        # The turn already finished and its timing is the live one: fold
        # the stamp in now. Mid-turn, _note_delegation_done folds it.
        if self.last_turn_latency is not None and self._answered_at is not None:
            first_audio_ms = int((now - arrived) * 1000)
            self.last_turn_latency["first_audio_ms"] = first_audio_ms
            self.last_turn_latency["speech_end_to_audio_ms"] = first_audio_ms
            self._awaiting_audio.remove(entry)
            self._log_turn_latency()
            self._answered_at = None

    def _log_turn_latency(self) -> None:
        timing = self.last_turn_latency or {}
        logger.info(
            "voice.turn_latency session=%s wait_ms=%s ack_ms=%s turn_ms=%s reply_ms=%s "
            "first_partial_ms=%s spoken_partials=%s "
            "first_audio_ms=%s speech_end_to_reply_ms=%s speech_end_to_audio_ms=%s",
            self._voice_session_id,
            timing.get("wait_ms"),
            timing.get("ack_ms"),
            timing.get("turn_ms"),
            timing.get("reply_ms"),
            timing.get("first_partial_ms"),
            timing.get("spoken_partials"),
            timing.get("first_audio_ms"),
            timing.get("speech_end_to_reply_ms"),
            timing.get("speech_end_to_audio_ms"),
        )

    async def close(self) -> None:
        """End the call once. Closing twice is not an error, it is a repeat."""
        if self._closed:
            return
        self._closed = True
        # A turn already running keeps its session until it has spoken: closing the provider under
        # it would turn a real answer into a protocol error at hang-up.
        await self.settle()
        if self._provider_session is not None:
            await self._provider.close_session(self._provider_session)

    def _current_transcript(self) -> str:
        """What the caller asked, taken from the buffer unless a caller overrides it."""
        if self._transcript_provider is not None:
            return self._transcript_provider()
        return self._transcripts.take()

    def _count(self, outcome: str) -> str:
        self.counts[outcome] = self.counts.get(outcome, 0) + 1
        return outcome


def _decode(delta: str) -> bytes:
    """Gateway audio deltas are base64 PCM16; anything else is refused, not guessed."""
    import base64
    import binascii

    try:
        return base64.b64decode(delta, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise GptLiveProtocolError("an audio delta was not base64 PCM16") from exc
