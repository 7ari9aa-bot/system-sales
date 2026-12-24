"""One browser call, relayed to the Pipecat unit in the workers process.

This is the API side of ``VOICE_RUNTIME=pipecat``. The browser's door
does not change — same ticket, same websocket, same PCM16 24 kHz frames,
same transcript JSON — only the far end moves: instead of a GPT-Live
session in this process, frames travel over Redis pub/sub to the
Pipecat pipeline in ``system-workers`` (which has no public ingress of
its own) and answer audio travels back.

The object speaks the same interface as ``LiveCallLoop`` (``push_audio``,
``pump``, ``interrupt``, ``handoff``, ``set_visual_context``, ``close``,
``closed``) so the stream route, the control registry and the lease
heartbeat cannot tell the runtimes apart — that sameness is what makes
``VOICE_RUNTIME`` a reversible env edit instead of a second code path
through the router.

Failure is loud and bounded: if the workers unit does not answer
``ready`` within the timeout (flag off there, memory gate refusing,
concurrency slot busy, Sawtak unconfigured), opening raises
``VoiceRuntimeUnavailable`` and the socket is refused — never a call
that listens and never answers.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, is_dataclass

from redis.exceptions import TimeoutError as RedisTimeoutError

from app.modules.voice.runtime.pipecat_protocol import (
    FINISHED_MARKER_TTL_SECONDS,
    MAX_AUDIO_BYTES,
    SESSIONS_CHANNEL,
    JsonReassembler,
    close_pubsub,
    decode_message,
    encode_audio_messages,
    encode_json,
    encode_json_messages,
    finished_key,
    in_channel,
    make_voice_redis,
    new_generation,
    out_channel,
    session_start_payload,
)
from app.modules.voice.runtime.selector import VoiceRuntimeUnavailable

logger = logging.getLogger(__name__)

AudioSender = Callable[[bytes], Awaitable[None]]
TranscriptSender = Callable[[dict], Awaitable[None]]

#: How long the API waits for the workers unit to claim the call and say
#: ready. Cold Pipecat import + Silero model load happen on the first
#: call after a deploy; the caller hears nothing until ready either way,
#: so the bound is generous but finite — past it the call is refused
#: honestly instead of hanging on a unit that is not coming.
READY_TIMEOUT_SECONDS = 20.0

#: Caller audio before ready is DISCARDED, never buffered: the unit
#: takes seconds to build cold, and flushing the accumulated mic audio
#: at ready buried the pipeline under stale speech — input_dropped at
#: the pending cap right after the greeting, finals lost, the first
#: real question mangled (production 2026-12-19). The greeting invites
#: the caller to speak AFTER ready; words said into a call that is not
#: open yet are not a question the assistant missed.
#: How long an interrupt mutes answer audio while waiting for the
#: unit's playback_stop. The stop normally arrives in milliseconds and
#: unmutes at once (audio after it is the next answer); the timer is
#: only the fallback for a unit that never sends one.
INTERRUPT_MUTE_SECONDS = 2.0
#: One caller frame past this is not speech: the browser sends 20 ms
#: frames (960 bytes), and splitting a multi-megabyte websocket frame
#: into thousands of Redis messages would amplify one bad frame into
#: bus and memory pressure on both processes. Dropped, counted, logged.
MAX_CALLER_FRAME_BYTES = MAX_AUDIO_BYTES
#: How often the relay proves it is still here. Caller PCM normally
#: does that 50 times a second, but a muted mic sends nothing and a
#: handed-off call sends nothing either — without a heartbeat the
#: unit's idle bound would end both as if the tab had died. Well under
#: that bound (120 s), so one lost beat changes nothing.
HEARTBEAT_SECONDS = 30.0
#: Silence from the unit past this ends the call ``relay_lost``. The
#: unit heartbeats every 15 s during a call, so this only fires when
#: the workers process is actually gone (or the bus is) — never on a
#: quiet caller, whose silence says nothing about the unit.
UNIT_HEARTBEAT_TIMEOUT_SECONDS = 45.0
#: Bounded retries for the finished mark in ``close()`` (the settle
#: pattern): a short Redis blip must not leave a closed generation
#: unmarked while its no-replay ``close`` frame still goes out — that
#: pairing is exactly the zombie window for a waiting duplicate. Three
#: attempts with short backoff before publishing, plus one more after
#: publishing if the mark still has not landed. ``close`` is always
#: published twice — the second publish follows that post-publish
#: marker attempt when one was needed — so one suppressed publish
#: failure, or a duplicate subscribing/reaching its pre-ready check
#: in the gap, does not leave a closed generation readying as a
#: zombie. Past that bound the close proceeds regardless (never
#: blocked, never raising).
FINISHED_MARK_ATTEMPTS = 3
FINISHED_MARK_BACKOFF_SECONDS = 0.25


class PipecatRelayCall:
    """The API half of one Pipecat call. See module docstring."""

    def __init__(
        self,
        *,
        session_id,
        tenant_id,
        user_id,
        send_audio: AudioSender,
        send_transcript: TranscriptSender | None = None,
        voice_config: dict | None = None,
        redis_client=None,
        ready_timeout_seconds: float = READY_TIMEOUT_SECONDS,
        generation: str | None = None,
        heartbeat_seconds: float = HEARTBEAT_SECONDS,
        unit_heartbeat_timeout_seconds: float = UNIT_HEARTBEAT_TIMEOUT_SECONDS,
    ) -> None:
        self._session_id = str(session_id)
        #: This connection's incarnation of the session. A reconnect of
        #: the same session mints a newer generation; channels and every
        #: JSON frame are scoped to it, so the previous incarnation's
        #: late ``ended``/audio can never touch this call.
        self.generation = generation or new_generation()
        self._tenant_id = tenant_id
        self._user_id = user_id
        #: Shop carrier config (dialect/shop/greeting), announced to the unit.
        self._voice_config = voice_config
        self._send_audio = send_audio
        self._send_transcript = send_transcript
        self._redis = redis_client if redis_client is not None else make_voice_redis()
        self._owns_redis = redis_client is None
        self._ready_timeout = ready_timeout_seconds
        self._heartbeat_seconds = heartbeat_seconds
        self._unit_heartbeat_timeout = unit_heartbeat_timeout_seconds
        self._heartbeat: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None
        self._last_out_at = 0.0
        self._pubsub = None
        self._reader: asyncio.Task | None = None
        self._ready = asyncio.Event()
        self._ended = asyncio.Event()
        self._closed = False
        self._handed_off = False
        self._muted = False
        self._mute_epoch = 0
        self._reassembler = JsonReassembler()
        #: Why the unit ended the call, when it did (busy, unavailable...).
        self.ended_reason: str | None = None
        self.counts: dict[str, int] = {}

    @property
    def closed(self) -> bool:
        return self._closed or self._ended.is_set()

    @property
    def provider_session_id(self) -> str:
        """This relay incarnation, named for the session record."""
        return f"pipecat:{self.generation}"

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def handed_off(self) -> bool:
        return self._handed_off

    async def start(self) -> None:
        """Announce the call and wait for the workers unit to claim it.

        Any failure — refusal, timeout, or the socket dying and this
        task being cancelled mid-wait — closes the relay before it
        propagates: no call object is returned on those paths, so
        nobody else can release the reader, the pub/sub, or the unit's
        slot with a ``close``.
        """
        try:
            await self._start()
        except BaseException:
            await asyncio.shield(self.close())
            raise

    async def _start(self) -> None:
        self._pubsub = self._redis.pubsub()
        try:
            await self._pubsub.subscribe(out_channel(self._session_id, self.generation))
        except Exception:
            await self.close()
            raise
        self._reader = asyncio.create_task(self._read_out(), name="pipecat-relay-out")
        announcement = encode_json(
            session_start_payload(
                session_id=self._session_id,
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                generation=self.generation,
                voice_config=self._voice_config,
            )
        )

        # Pub/sub has no replay: if the unit is mid-restart the first
        # announcement lands nowhere, so it repeats until ready/ended.
        # The unit's per-session claim lock makes duplicates harmless.
        async def announce() -> None:
            try:
                while not self._ready.is_set():
                    await self._redis.publish(SESSIONS_CHANNEL, announcement)
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._ready.wait(), timeout=3.0)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a dead bus refuses promptly
                logger.warning(
                    "voice.pipecat_relay_announce_failed session=%s",
                    self._session_id,
                    exc_info=True,
                )
                self.ended_reason = self.ended_reason or "relay_lost"
                self._ready.set()
                self._ended.set()

        announcer = asyncio.create_task(announce(), name="pipecat-relay-announce")
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=self._ready_timeout)
        except TimeoutError:
            # close() publishes ``close`` on this generation's in-channel.
            # The unit subscribes there before it builds the pipeline,
            # so the close is heard even when the cold build outlasts
            # this timeout — the slot is freed, not held until idle.
            await self.close()
            raise VoiceRuntimeUnavailable(
                "the Pipecat voice unit in workers did not answer; "
                "check VOICE_RUNTIME=pipecat and the Sawtak settings there"
            ) from None
        finally:
            announcer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await announcer
        if self._ended.is_set():
            reason = self.ended_reason or "unavailable"
            await self.close()
            raise VoiceRuntimeUnavailable(f"the Pipecat voice unit refused the call: {reason}")
        # Pre-ready caller audio was discarded as it arrived (see
        # push_audio): nothing stale flushes into the fresh pipeline.
        self._heartbeat = asyncio.create_task(
            self._heartbeat_loop(), name="pipecat-relay-heartbeat"
        )
        self._last_out_at = time.monotonic()
        self._watchdog = asyncio.create_task(self._watchdog_loop(), name="pipecat-relay-watchdog")
        logger.info(
            "voice.pipecat_relay_ready session=%s generation=%s",
            self._session_id,
            self.generation,
        )

    async def _heartbeat_loop(self) -> None:
        """Prove the relay is alive while the caller sends no audio.

        Muted mic and human handoff both stop caller PCM by design;
        the unit's idle bound exists for a dead API/tab, and this beat
        is what tells the two apart.
        """
        while not self._closed and not self._ended.is_set():
            await asyncio.sleep(self._heartbeat_seconds)
            if self._closed or self._ended.is_set():
                return
            await self._publish_control({"type": "heartbeat"})

    async def _watchdog_loop(self) -> None:
        """End the call by name when the unit goes silent.

        Answer audio and transcripts are traffic too, but a quiet call
        produces neither — the unit's heartbeat is the proof of life,
        and its absence means workers died mid-call. Without this the
        browser kept talking into a dead channel until the lease cap.
        """
        interval = max(0.05, min(5.0, self._unit_heartbeat_timeout / 3))
        while not self._closed and not self._ended.is_set():
            await asyncio.sleep(interval)
            if self._closed or self._ended.is_set():
                return
            if time.monotonic() - self._last_out_at > self._unit_heartbeat_timeout:
                logger.warning(
                    "voice.pipecat_unit_silent session=%s generation=%s",
                    self._session_id,
                    self.generation,
                )
                self.ended_reason = self.ended_reason or "relay_lost"
                self._ready.set()
                self._ended.set()
                return

    async def _read_out(self) -> None:
        """Answer audio and transcript frames from the unit, to the browser.

        An idle-read ``TimeoutError`` (the shared client's socket
        timeout, which bounds stuck publishes) is a resubscribe, not a
        dead bus: the out-channel is quiet between unit heartbeats by
        design, and ending the call for it would cut healthy quiet
        calls. Only a real bus failure ends the call ``relay_lost``
        (the unit-silence watchdog covers a unit that truly died).
        """
        while not self._closed and not self._ended.is_set():
            try:
                if self._pubsub is None:
                    self._pubsub = self._redis.pubsub()
                    await self._pubsub.subscribe(out_channel(self._session_id, self.generation))
                async for message in self._pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    decoded = decode_message(message.get("data"))
                    if decoded is None:
                        continue
                    self._last_out_at = time.monotonic()
                    kind, payload = decoded
                    if kind == "audio":
                        if self._handed_off or self._muted:
                            # Barge-in/handoff silences our side immediately,
                            # even for audio already in flight on the bus.
                            continue
                        self.counts["audio_out"] = self.counts.get("audio_out", 0) + 1
                        await self._send_audio(payload)
                        continue
                    payload = self._reassembler.feed(payload)
                    if payload is None:
                        continue  # chunked JSON still arriving
                    if payload.get("generation") != self.generation:
                        # A previous incarnation's frame (its ``ended`` above
                        # all): not this call's business, however it arrived.
                        continue
                    frame_type = payload.get("type")
                    if frame_type == "heartbeat":
                        continue  # proof of life; _last_out_at already moved
                    if frame_type == "ready":
                        self._ready.set()
                    elif frame_type == "playback_stop":
                        # The unit flushed its paced queue (barge-in,
                        # handoff, provider failure): the browser must
                        # discard speech it already scheduled. Audio
                        # after this frame on the channel is the next
                        # answer, so an interrupt's mute ends here.
                        self._muted = False
                        self._mute_epoch += 1
                        await self._send_playback_stop()
                    elif frame_type in ("transcript", "visual_focus"):
                        if self._send_transcript is not None:
                            # Generation is bus-internal; the browser's frame
                            # contract does not change.
                            frame = {k: v for k, v in payload.items() if k != "generation"}
                            with contextlib.suppress(Exception):
                                await self._send_transcript(frame)
                    elif frame_type == "ended":
                        await self._send_playback_stop()
                        self.ended_reason = str(payload.get("reason") or "ended")
                        self._ready.set()
                        self._ended.set()
                        return
                return  # listen ended: unsubscribed, nothing more comes
            except asyncio.CancelledError:
                raise
            except (TimeoutError, RedisTimeoutError):
                # Idle socket bound, not a dead bus (see docstring):
                # drop the timed-out subscription and resubscribe. The
                # brief pause bounds a pathological instant-raise loop;
                # close()/the watchdog still end the call by name.
                if self._pubsub is not None:
                    with contextlib.suppress(Exception):
                        await self._pubsub.aclose()
                    self._pubsub = None
                await asyncio.sleep(0.25)
            except Exception:  # noqa: BLE001 - a dead bus ends the call, visibly
                logger.warning(
                    "voice.pipecat_relay_read_failed session=%s",
                    self._session_id,
                    exc_info=True,
                )
                self.ended_reason = self.ended_reason or "relay_lost"
                self._ready.set()
                self._ended.set()
                return

    async def _send_playback_stop(self) -> None:
        """Tell the browser to discard scheduled answer speech now."""
        if self._send_transcript is not None:
            with contextlib.suppress(Exception):
                await self._send_transcript({"type": "playback_stop"})

    async def _publish_audio(self, pcm: bytes) -> None:
        # Split at the sender so one caller frame can never exceed
        # the protocol cap and be dropped whole at the unit.
        for message in encode_audio_messages(pcm):
            await self._redis.publish(in_channel(self._session_id, self.generation), message)

    async def _publish_control(self, payload: dict) -> None:
        with contextlib.suppress(Exception):
            for message in encode_json_messages({**payload, "generation": self.generation}):
                await self._redis.publish(in_channel(self._session_id, self.generation), message)

    async def push_audio(self, pcm: bytes) -> None:
        """Caller PCM to the unit. Before ready it is discarded."""
        if self.closed:
            raise VoiceRuntimeUnavailable("the call is closed")
        if self._handed_off:
            return
        if len(pcm) > MAX_CALLER_FRAME_BYTES:
            self.counts["oversize_frames_dropped"] = (
                self.counts.get("oversize_frames_dropped", 0) + 1
            )
            logger.warning(
                "voice.pipecat_caller_frame_oversize session=%s bytes=%s cap=%s",
                self._session_id,
                len(pcm),
                MAX_CALLER_FRAME_BYTES,
            )
            return
        if not self._ready.is_set():
            dropped = self.counts.get("pre_ready_frames_dropped", 0) + 1
            self.counts["pre_ready_frames_dropped"] = dropped
            if dropped == 1:
                logger.info("voice.pipecat_pre_ready_audio_discarded session=%s", self._session_id)
            return
        self.counts["audio_in"] = self.counts.get("audio_in", 0) + 1
        try:
            await self._publish_audio(pcm)
        except Exception as exc:  # noqa: BLE001 - named, never raw
            # A dead bus mid-call ends the call by name (the route
            # closes 1011 and records it); a raw Redis exception here
            # crashed the socket handler instead.
            logger.warning(
                "voice.pipecat_relay_publish_failed session=%s",
                self._session_id,
                exc_info=True,
            )
            self.ended_reason = self.ended_reason or "relay_lost"
            self._ready.set()
            self._ended.set()
            raise VoiceRuntimeUnavailable("the Pipecat relay bus was lost") from exc

    async def pump(self) -> str:
        """Wait until the unit ends the call. The reader does the work."""
        await self._ended.wait()
        return "closed"

    async def interrupt(self) -> None:
        """Barge-in: silence playback here now, cancel synthesis there."""
        if self._closed:
            return
        self._muted = True
        self._mute_epoch += 1
        epoch = self._mute_epoch
        # Silence the browser's scheduled speech immediately, without
        # waiting for the unit's own playback_stop to round-trip.
        await self._send_playback_stop()
        await self._publish_control({"type": "interrupt"})

        # Unmute for the NEXT answer. The unit's playback_stop ends
        # the mute the moment its queue is flushed (audio after that
        # frame is new speech); this timer is only the fallback for
        # a unit that never sends one, and the epoch keeps a stale
        # timer from unmuting a later interrupt.
        def _unmute() -> None:
            if self._mute_epoch == epoch:
                self._muted = False

        asyncio.get_running_loop().call_later(INTERRUPT_MUTE_SECONDS, _unmute)

    async def handoff(self) -> None:
        """A human takes the call: silence the assistant for good."""
        if self._closed:
            return
        self._handed_off = True
        await self._send_playback_stop()
        await self._publish_control({"type": "handoff"})

    def set_visual_context(self, ref) -> None:
        """Forward the screen reference; facts resolve in workers, fresh."""
        if self._closed or ref is None:
            return
        payload = asdict(ref) if is_dataclass(ref) else {"deck": getattr(ref, "deck", None)}
        try:
            asyncio.get_running_loop().create_task(
                self._publish_control({"type": "visual_context", "ref": payload})
            )
        except RuntimeError:  # pragma: no cover - no loop means no call
            pass

    async def _mark_finished(self) -> bool:
        """One finished-mark attempt; True when it landed, never raises."""
        try:
            await self._redis.set(
                finished_key(self.generation), "1", ex=FINISHED_MARKER_TTL_SECONDS
            )
        except Exception:  # noqa: BLE001 - bounded retry in close() decides
            logger.warning(
                "voice.pipecat_relay_finished_mark_failed generation=%s",
                self.generation,
                exc_info=True,
            )
            return False
        return True

    async def close(self) -> None:
        """End the relay: tell the unit, stop reading, release the bus.

        Closing ends this generation — every caller of ``close()``
        (ready timeout, refusal, takeover by a newer generation,
        normal hangup) means this incarnation will never serve again —
        so the generation is marked finished first, with the same
        key/TTL the unit uses. The ``close`` frame itself
        rides pub/sub with no replay: a duplicate unit parked in the
        claim loop can acquire after the frame passed (the owner's
        ended+finished settle exhausted against a Redis blip, claim
        released, nothing marked), subscribe too late to see it, and
        ready a call already closed, holding the single slot until
        idle. The mark is what its post-claim re-check refuses on. It
        cannot kill a live successor: it names only this generation,
        and a refusal ``ended`` is blocked while an owner of this
        generation holds the claim, so an owner still serving hears
        the ``close`` frame and ends itself. The mark write is retried
        a bounded number of times before the frame goes out (and once
        more after it, if it still has not landed): a single swallowed
        failure followed by a successful publish on a channel the
        duplicate has not subscribed to yet would leave neither mark
        nor frame for its re-checks. The ``close`` frame is always
        published a second time — after that post-publish attempt
        when one was needed, whether it landed or not: a duplicate
        that subscribed in the gap hears the close directly, and one
        suppressed publish failure (including when the marker landed
        before the first publish, after the duplicate's pre-``ready``
        check) does not strand it. A bus that stays down past that
        bound still never blocks or raises out of close — the frames
        go out and the relay releases its bus — but the guarantee is
        exactly that bound, not absolute. The residual windows are:
        the marker landing after the duplicate's pre-``ready`` check
        AND both ``close`` publishes failing or being missed; or
        every marker attempt failing and both ``close`` publishes
        failing or being missed while that pre-``ready`` read succeeds
        finding no marker.
        (The pre-``ready`` read itself failing is fail-closed on the
        unit side.)
        """
        if self._closed:
            return
        self._closed = True
        marked = False
        for attempt in range(FINISHED_MARK_ATTEMPTS):
            if attempt:
                await asyncio.sleep(FINISHED_MARK_BACKOFF_SECONDS * attempt)
            if await self._mark_finished():
                marked = True
                break
        await self._send_playback_stop()
        await self._publish_control({"type": "close"})
        if not marked:
            await self._mark_finished()
        # Always publish close a second time — after the post-publish
        # marker attempt when one was needed. The first frame may have
        # failed silently (publish failures are suppressed) or passed
        # before the duplicate subscribed, and the marker may have
        # landed only after the duplicate's pre-ready check; this
        # second frame is what a duplicate in that gap hears.
        await self._publish_control({"type": "close"})
        self._ended.set()
        if self._heartbeat is not None:
            self._heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._heartbeat
            self._heartbeat = None
        if self._watchdog is not None:
            self._watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._watchdog
            self._watchdog = None
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader
            self._reader = None
        if self._pubsub is not None:
            # aclose runs even when unsubscribe fails: it is what
            # returns the connection to the pool (see close_pubsub).
            await close_pubsub(self._pubsub, out_channel(self._session_id, self.generation))
            self._pubsub = None
        if self._owns_redis:
            with contextlib.suppress(Exception):
                await self._redis.aclose()


async def build_pipecat_call(
    *,
    session_id,
    tenant_id,
    user_id,
    send_audio: AudioSender,
    send_transcript: TranscriptSender | None = None,
    voice_config: dict | None = None,
) -> PipecatRelayCall:
    """Open one relayed call and return it ready (or raise, honestly)."""
    call = PipecatRelayCall(
        session_id=uuid.UUID(str(session_id)),
        tenant_id=tenant_id,
        user_id=user_id,
        send_audio=send_audio,
        send_transcript=send_transcript,
        voice_config=voice_config,
    )
    await call.start()
    return call
