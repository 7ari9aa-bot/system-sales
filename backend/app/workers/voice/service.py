"""The Pipecat voice unit inside ``system-workers``: one call, gated.

Topology (HAMED's constraint: trial on the workers, own service only
when Northflank is upgraded): the API keeps the browser websocket and
relays PCM over Redis pub/sub; this unit owns the Pipecat pipeline.
It is NOT a stream pool — no stream, no DB claim connection per event —
and it deliberately stays out of the workers ``tasks`` list so a voice
failure can never crash-loop the message/webhook pools (the PP-OCR
unit's precedent).

Resource contract, sized for 0.2 vCPU / 512 MB shared with the pools:

* **Concurrency 1.** One live call per workers process. A second call
  is refused with a named reason (``busy``), never queued into stale
  audio and never allowed to fan out. This is a trial bound, recorded
  in code, not a setting an operator can silently raise past the box.
* **Memory headroom gate.** Before a pipeline is built the cgroup free
  memory is read — free against the working set
  (``current - inactive_file``), because ``memory.current`` counts the
  reclaimable page cache the cold Pipecat/onnxruntime import fills as
  usage and a gate on it refuses calls that fit. Under the configured
  floor — or unknown, which is refused rather than waved through —
  the call is refused instead of risking an OOM kill that takes the
  pools down with it, and the refusal logs the numeric reading
  (limit/current/cache/working set/free/RSS/required). The gate is
  read again after the cold build and after pipeline start, against a
  smaller reserve the pools must always keep, and then DURING the
  call: two consecutive readings under the reserve end the call
  safely with a named ``memory_pressure`` reason.
* **Lazy everything.** Pipecat, Silero and onnxruntime are
  imported on the first accepted call, after the config refusals
  (Sawtak key/voice/model, Deepgram key/model/language/endpoint)
  have had their say. With
  ``VOICE_RUNTIME`` off or ``gpt_live`` this service is not even
  constructed by the entrypoint.
* **Claim lock with incarnations.** A Redis ``SET NX`` per session
  holds ``{generation}:{owner_token}``: exactly one workers process
  owns a call even if the service scales later. The owner heartbeats
  the claim (compare-and-renew on its token) and releases it
  compare-and-delete, so a dead process frees the session within the
  short TTL and an old incarnation can never delete a successor's
  claim. A reconnect is a newer generation: it asks the incumbent
  incarnation to close on its own in-channel and takes over; channels
  are generation-scoped, so the old call's late frames cannot reach
  the new one. An ``ended`` for a generation is published only in the
  same WATCH transaction that marks the generation finished, and
  only by its current owner (or when no owner of that generation
  holds the claim): an ex-owner whose claim a successor took can
  therefore never end the successor's call, and an ``ended`` can
  never reach the relay without the finished mark that stops a
  delayed duplicate resurrecting the call as a zombie. The relay
  closing its own generation marks it finished too (bounded retries
  before its no-replay ``close`` frame, one more after it): if the
  owner's settle exhausted against a Redis blip and released the
  claim unmarked while the relay hit its ready timeout, that mark is
  what the waiting duplicate's re-check refuses on. The duplicate's
  post-subscribe re-check and its last re-check immediately before
  publishing ``ready`` are fail-closed — a bus error reading the
  marker at either point refuses by name instead of readying a call
  whose close frame may already have passed — while the earlier
  checks stay fail-open so a transient error cannot kill a legitimate
  takeover. The residual windows are narrower, not zero: the marker
  lands after that pre-``ready`` check and both of the relay's
  ``close`` publishes fail or are missed; or every relay marker
  attempt fails and both ``close`` publishes fail or are missed
  while the pre-``ready`` read succeeds finding no marker. Either
  leaves the ready call to end by idle instead.
* **Subscribed before building.** The unit subscribes to the call's
  in-channel as soon as it owns the claim, before the (cold, slow)
  pipeline build. A relay that gives up waiting for ``ready`` and
  publishes ``close`` during that build is therefore heard, and the
  slot is freed instead of being held until the idle timeout.
* **Same brain.** Turns run through ``browser_call._turn_runner`` —
  ``run_voice_turn`` over the call's thread, tenant context re-resolved
  per turn under the same permissions as chat. No second brain, no
  parallel tools, no separate memory.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Callable

from redis.exceptions import TimeoutError as RedisTimeoutError

from app.modules.voice.runtime.pipecat_protocol import (
    FINISHED_MARKER_TTL_SECONDS,
    SESSIONS_CHANNEL,
    JsonReassembler,
    claim_key,
    claim_value,
    close_pubsub,
    decode_message,
    encode_audio_messages,
    encode_json,
    encode_json_messages,
    finished_key,
    generation_is_newer,
    in_channel,
    make_voice_redis,
    out_channel,
    parse_claim_value,
    parse_session_start,
    parse_session_start_voice_config,
)
from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
from app.workers.voice.stt import DeepgramConfig

logger = logging.getLogger(__name__)

#: One call at a time in this process. Fixed, not a setting: the box is
#: shared with the pools and this bound is the trial's safety contract.
MAX_CONCURRENT_CALLS = 1
#: Claim lock lifetime, heartbeat-renewed by the owning incarnation.
#: Short on purpose: a workers process that dies mid-call frees the
#: session for a reconnect within seconds (the relay's ready timeout
#: can still win), instead of blocking it for the longest call cap.
CLAIM_TTL_SECONDS = 15
#: How often the owner renews its claim. Well under the TTL, so one
#: lost renewal (a Redis blip) does not hand the session away.
CLAIM_HEARTBEAT_SECONDS = 5.0
#: How long a newer generation waits to take over from an incumbent
#: (asking it to close, or for its claim to expire if its process is
#: gone) before refusing the reconnect by name. Under the relay's
#: ready timeout, so the refusal — not a hang — is what the caller gets.
TAKEOVER_WAIT_SECONDS = 18.0
#: A call with no relay traffic for this long is over (tab died, API
#: restarted): the pipeline is closed and the slot freed.
IDLE_TIMEOUT_SECONDS = 120.0
#: Free memory the pools must still have AFTER the pipeline is built
#: and started. The pre-build floor reserves room to build; once built,
#: only a reserve this small is demanded, so a call that legitimately
#: consumed its reservation is not refused for having used it.
POST_BUILD_RESERVE_MB = 64
#: Finished generations are remembered this long so a delayed duplicate
#: announcement cannot resurrect (or take back) a session. Same span as
#: the bus marker's TTL (one definition, in the protocol module).
FINISHED_GENERATION_MEMORY_SECONDS = float(FINISHED_MARKER_TTL_SECONDS)
#: Teardown retries for the atomic ended+finished transaction when
#: the bus fails it (not when ownership was lost — that is final).
#: The claim is still held throughout, so a waiting duplicate cannot
#: acquire in the gap; the bound stays far inside the claim TTL.
END_SETTLE_ATTEMPTS = 3
END_SETTLE_BACKOFF_SECONDS = 0.25
#: How often free memory is re-read DURING a call. The pre/post-build
#: gates cannot see pressure that arrives mid-call (a pool spike, a
#: leak); two consecutive readings under the reserve end the call
#: safely with a named reason instead of risking an OOM that takes
#: the pools with it.
MEMORY_CHECK_INTERVAL_SECONDS = 5.0
MEMORY_BREACH_LIMIT = 2
#: How often the unit proves it is alive on the call's out channel.
#: The relay ends the call ``relay_lost`` when these stop: a workers
#: process dying mid-call must not leave the browser talking into a
#: channel nobody reads until the lease cap.
UNIT_HEARTBEAT_SECONDS = 15.0


class VoiceUnitUnavailable(Exception):
    """The unit cannot take this call; the reason is named, no secrets."""


class _ClaimOwnership:
    """One incarnation's claim state, shared by its tasks.

    The heartbeat records ``lost`` the moment renewal proves a
    successor holds the claim, before cancelling the call: teardown
    then knows not to publish ``ended`` (it would land on the
    successor's generation channel and close its live call) and not
    to mark finished. ``ended_reason``/``ended_published``/
    ``finished_marked`` track the atomic ended+finished transaction
    so teardown can retry exactly what the bus failed — a failure is
    distinguished from ownership loss, never conflated with it.
    """

    __slots__ = ("expected", "lost", "ended_reason", "ended_published", "finished_marked")

    def __init__(self, expected: str) -> None:
        self.expected = expected
        self.lost = False
        self.ended_reason: str | None = None
        self.ended_published = False
        self.finished_marked = False


class PipecatVoiceService:
    """Redis-facing front door to the Pipecat pipeline. One per process."""

    def __init__(
        self,
        settings,
        *,
        redis_client=None,
        free_memory_mb: Callable[[], float | None] | None = None,
        memory_snapshot: Callable | None = None,
        session_factory: Callable | None = None,
        claim_ttl_seconds: int = CLAIM_TTL_SECONDS,
        claim_heartbeat_seconds: float = CLAIM_HEARTBEAT_SECONDS,
        takeover_wait_seconds: float = TAKEOVER_WAIT_SECONDS,
        start_timeout_seconds: float = 10.0,
        memory_check_interval_seconds: float = MEMORY_CHECK_INTERVAL_SECONDS,
        idle_timeout_seconds: float = IDLE_TIMEOUT_SECONDS,
        heartbeat_seconds: float = UNIT_HEARTBEAT_SECONDS,
    ) -> None:
        self._settings = settings
        self._redis = redis_client if redis_client is not None else make_voice_redis()
        self._owns_redis = redis_client is None
        if free_memory_mb is None and memory_snapshot is None:
            # Production reads the full cgroup snapshot so a refusal
            # logs the numbers behind it (limit/current/cache/working
            # set/RSS), not just a verdict. Tests inject the bare
            # free-memory callable and keep the same gate arithmetic.
            from app.workers.ocr.service import cgroup_memory_snapshot

            memory_snapshot = cgroup_memory_snapshot
        self._free_memory_mb = free_memory_mb
        self._memory_snapshot = memory_snapshot
        # Tests inject a fake pipeline session; production builds the
        # real Pipecat one (lazy import inside the factory).
        self._session_factory = session_factory
        self._claim_ttl = claim_ttl_seconds
        self._claim_heartbeat = claim_heartbeat_seconds
        self._takeover_wait = takeover_wait_seconds
        self._start_timeout = start_timeout_seconds
        self._memory_check_interval = memory_check_interval_seconds
        self._idle_timeout = idle_timeout_seconds
        self._heartbeat_seconds = heartbeat_seconds
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_CALLS)
        #: Serialises busy-check + slot acquisition: without it two
        #: racing calls can both pass the check and one queues inside
        #: the semaphore into stale audio instead of refusing busy.
        self._admission_lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._subscribed = asyncio.Event()
        self._call_tasks: set[asyncio.Task] = set()
        #: The pipeline tasks inside each _handle_call, tracked so
        #: stop() can cancel the call itself, not only its wrapper.
        self._inner_call_tasks: set[asyncio.Task] = set()
        self._active_generations: set[str] = set()
        self._finished_generations: dict[str, float] = {}
        self._stopping = False
        self._probe_refusal: str | None = None
        self._probed = False
        self._preload_task: asyncio.Task | None = None
        self._presence_task: asyncio.Task | None = None
        #: One Sawtak client for the unit's life: its pooled HTTP
        #: connection survives between calls, so no call pays a fresh
        #: TLS handshake for its greeting.
        self._sawtak_client: SawtakClient | None = None
        self.counts: dict[str, int] = {}

    # -- lifecycle -----------------------------------------------------

    async def start(self) -> None:
        """Subscribe for session announcements. Refusals are logged now.

        A misconfigured unit (no Sawtak key, no Deepgram key) still
        subscribes so each call attempt gets a named refusal on its out
        channel instead of a 20-second ready timeout — the operator
        sees the reason in the log and the caller is refused promptly.

        A failed start leaves nothing running: the listen task is
        cancelled and awaited before the failure propagates, so the
        entrypoint never holds an orphan listener it believes is down.
        """
        for refusal in self._config_refusals():
            logger.warning("voice.pipecat_unit_unavailable reason=%s", refusal)
        self._stopping = False
        self._subscribed.clear()
        self._task = asyncio.create_task(self._listen(), name="pipecat-voice-unit")
        try:
            # Start is not done until the subscription is live: an
            # announcement published into the gap would be lost (pub/sub
            # has no replay) and the caller would wait out the ready
            # timeout for a unit that was merely still subscribing.
            await asyncio.wait_for(self._subscribed.wait(), timeout=self._start_timeout)
        except BaseException:
            task, self._task = self._task, None
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            raise
        logger.info("voice.pipecat_unit_started concurrency=%s", MAX_CONCURRENT_CALLS)
        # Presence for the API readiness probe: this unit exists only
        # under VOICE_RUNTIME=pipecat in workers, so its refreshed key
        # proves the flag is on both services before a call discovers
        # otherwise at the ready timeout.
        self._presence_task = asyncio.create_task(
            self._presence_loop(), name="pipecat-voice-presence"
        )
        # Warm preload: import Pipecat + load Silero NOW, in a thread so
        # the pools never wait on it, instead of inside the first call's
        # setup (11.5 s cold, production 2026-12-19). Memory-gated on
        # the same floor a call must pass: a box without headroom keeps
        # the lazy path and refuses calls by name as before.
        if self._session_factory is None and not self._config_refusals():
            self._preload_task = asyncio.create_task(
                self._warm_preload(), name="pipecat-voice-preload"
            )

    async def _warm_preload(self) -> None:
        """Probe the audio stack ahead of the first call, if memory allows."""
        refusal = self._memory_refusal(stage="pre_build")
        if refusal:
            logger.info("voice.pipecat_preload_skipped reason=memory_gate")
            return
        started = time.perf_counter()
        try:
            from app.workers.voice.pipeline import probe_audio_stack

            probe_refusal = await asyncio.to_thread(probe_audio_stack)
        except Exception:  # noqa: BLE001 - preload never costs the unit
            logger.warning("voice.pipecat_preload_failed", exc_info=True)
            return
        self._probe_refusal = probe_refusal
        self._probed = True
        logger.info(
            "voice.pipecat_preload_done ms=%s refusal=%s memory=%s",
            int((time.perf_counter() - started) * 1000),
            probe_refusal,
            self._memory_snapshot_detail(),
        )

    async def _presence_loop(self) -> None:
        """Refresh the unit presence key; failures never cost the unit."""
        import json as _json

        from app.modules.voice.runtime.pipecat_protocol import (
            UNIT_PRESENCE_KEY,
            UNIT_PRESENCE_REFRESH_SECONDS,
            UNIT_PRESENCE_TTL_SECONDS,
        )

        while not self._stopping:
            try:
                payload = _json.dumps(
                    {
                        "runtime": "pipecat",
                        "concurrency": MAX_CONCURRENT_CALLS,
                        "config_refusals": self._config_refusals(),
                    }
                )
                await self._redis.set(UNIT_PRESENCE_KEY, payload, ex=UNIT_PRESENCE_TTL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - presence is a probe, not the call path
                logger.warning("voice.pipecat_presence_failed", exc_info=True)
            await asyncio.sleep(UNIT_PRESENCE_REFRESH_SECONDS)

    async def stop(self) -> None:
        self._stopping = True
        if self._presence_task is not None:
            self._presence_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._presence_task
            self._presence_task = None
            from app.modules.voice.runtime.pipecat_protocol import UNIT_PRESENCE_KEY

            with contextlib.suppress(Exception):
                await self._redis.delete(UNIT_PRESENCE_KEY)
        if self._preload_task is not None:
            self._preload_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._preload_task
            self._preload_task = None
        if self._sawtak_client is not None:
            with contextlib.suppress(Exception):
                await self._sawtak_client.aclose()
            self._sawtak_client = None
        # Listener first: an announcement landing during shutdown must
        # not spawn a call task after the snapshot below is taken.
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        # Then every call, wrapper and inner pipeline task alike,
        # until none remain (a wrapper may register its inner task
        # while the first batch is being cancelled).
        while self._call_tasks or self._inner_call_tasks:
            tasks = list(self._call_tasks) + list(self._inner_call_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._call_tasks.difference_update(tasks)
            self._inner_call_tasks.difference_update(tasks)
        if self._owns_redis:
            with contextlib.suppress(Exception):
                await self._redis.aclose()

    def _config_refusals(self) -> list[str]:
        refusals = []
        sawtak = SawtakConfig.from_settings(self._settings).refusal()
        if sawtak:
            refusals.append(sawtak)
        stt = DeepgramConfig.from_settings(self._settings).refusal()
        if stt:
            refusals.append(stt)
        return refusals

    def _memory_refusal(self, *, stage: str = "pre_build") -> str | None:
        """Why memory forbids this call at this stage, or None.

        Unknown free memory refuses (fail closed): the gate exists to
        protect the pools on a 512 MB box, and "could not measure" is
        not evidence of headroom. An operator who genuinely runs
        unbounded disables the gate explicitly with a floor of 0 —
        a recorded choice, not an accident of a missing cgroup file.
        """
        floor = int(getattr(self._settings, "voice_pipecat_min_free_memory_mb", 192) or 0)
        if floor <= 0:
            return None
        required = floor if stage == "pre_build" else min(POST_BUILD_RESERVE_MB, floor)
        snapshot = self._memory_snapshot() if self._memory_snapshot is not None else None
        if snapshot is not None:
            free = snapshot.free_mb
            detail = f" [{snapshot.describe()} required_mb={required}]"
        elif self._memory_snapshot is not None:
            free = None
            detail = f" [snapshot=unknown required_mb={required}]"
        else:
            free = self._free_memory_mb()
            detail = f" [required_mb={required}]"
        if free is None:
            return (
                "workers free memory is unknown; Pipecat voice is refused "
                "rather than risking the pools (set "
                "VOICE_PIPECAT_MIN_FREE_MEMORY_MB=0 only on a box that is "
                f"genuinely unbounded){detail}"
            )
        if free < required:
            return (
                f"workers memory headroom {free:.0f} MB is under the {required} MB "
                f"floor ({stage}); Pipecat voice is refused so the pools "
                f"keep their memory{detail}"
            )
        return None

    def _memory_snapshot_detail(self) -> str:
        """The numeric memory reading for an admission log line."""
        if self._memory_snapshot is None:
            return "snapshot=injected"
        snapshot = self._memory_snapshot()
        return snapshot.describe() if snapshot is not None else "snapshot=unknown"

    # -- announcement loop ----------------------------------------------

    async def _listen(self) -> None:
        """Session announcements, with reconnect backoff. Never raises."""
        backoff = 1.0
        while not self._stopping:
            pubsub = self._redis.pubsub()
            try:
                await pubsub.subscribe(SESSIONS_CHANNEL)
                self._subscribed.set()
                backoff = 1.0
                reassembler = JsonReassembler()
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    decoded = decode_message(message.get("data"))
                    if decoded is None or decoded[0] != "json":
                        continue
                    payload = reassembler.feed(decoded[1])
                    if payload is None:
                        continue
                    parsed = parse_session_start(payload)
                    if parsed is None:
                        continue
                    session_id, tenant_id, user_id, generation = parsed
                    if self._stopping:
                        continue  # shutdown: spawn nothing new
                    if generation in self._active_generations:
                        continue  # repeat announcement of a call in hand
                    if generation in self._finished_generations:
                        # Delayed duplicate of a finished call. Published,
                        # not silent — on the single workers process this
                        # branch is the ONLY place the duplicate lands, so
                        # a silent continue leaves the relay re-announcing
                        # until its ready timeout for a call already over.
                        await self._end_unowned_generation(
                            session_id,
                            generation,
                            "finished: this connection already ended",
                        )
                        continue
                    self._active_generations.add(generation)
                    task = asyncio.create_task(
                        self._handle_call(
                            session_id,
                            tenant_id,
                            user_id,
                            generation,
                            voice_config=parse_session_start_voice_config(payload),
                        ),
                        name=f"pipecat-call-{session_id}",
                    )
                    self._call_tasks.add(task)
                    task.add_done_callback(self._call_tasks.discard)
            except asyncio.CancelledError:
                raise
            except (TimeoutError, RedisTimeoutError):
                # The shared client carries a socket timeout so a stuck
                # command cannot hang forever; an idle announcement
                # subscription therefore raises periodically. That is
                # the bound working, not a failure: resubscribe at once
                # (a brief pause only bounds a pathological instant-
                # raise loop), with no backoff growth and no warning.
                # Announcements are re-published by the relay until
                # ready/ended, so the resubscribe gap loses nothing.
                await asyncio.sleep(0.25)
            except Exception:  # noqa: BLE001 - reconnect, pools unaffected
                logger.warning("voice.pipecat_unit_listen_failed", exc_info=True)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            finally:
                # aclose even when unsubscribe fails, or every backoff
                # cycle strands one pooled connection (see close_pubsub).
                await close_pubsub(pubsub, SESSIONS_CHANNEL)

    async def _publish_out(self, session_id, generation: str, payload: dict) -> None:
        with contextlib.suppress(Exception):
            for message in encode_json_messages({**payload, "generation": generation}):
                await self._redis.publish(out_channel(session_id, generation), message)

    # -- claim ownership --------------------------------------------------

    async def _claim_compare_act(self, session_id, expected: str, *, renew: bool) -> bool:
        """Renew or release the claim iff it still holds ``expected``.

        Compare-and-act under WATCH: an incarnation that was superseded
        (or whose claim expired and was re-taken) must not extend or
        delete its successor's ownership.
        """
        from redis.exceptions import WatchError

        key = claim_key(session_id)
        for _ in range(5):
            try:
                async with self._redis.pipeline() as pipe:
                    await pipe.watch(key)
                    current = await pipe.get(key)
                    if isinstance(current, (bytes, bytearray)):
                        current = bytes(current).decode("utf-8", "replace")
                    if current != expected:
                        await pipe.unwatch()
                        return False
                    pipe.multi()
                    if renew:
                        pipe.expire(key, self._claim_ttl)
                    else:
                        pipe.delete(key)
                    await pipe.execute()
                    return True
            except WatchError:
                continue
        return False

    async def _refuse_if_finished(
        self,
        session_id,
        generation: str,
        ownership: _ClaimOwnership | None = None,
        *,
        fail_closed: bool = False,
    ) -> bool:
        """Publish ``ended: finished`` and return True if already finished.

        A finished incarnation stays finished on EVERY workers process,
        not only the one that ran it: a delayed duplicate announcement
        landing elsewhere must not resurrect it. (Local memory alone
        could not promise that once the service scales past one
        process.) Published, not silent: the relay re-announces until
        ready/ended, and a finished generation will never ready —
        silence would leave it waiting out the whole ready timeout for
        a call already over. Only an owner (atomically with its
        ``ended``) or the relay closing its own generation marks
        finished, so this cannot refuse a generation still
        legitimately running — and the refusal ``ended`` below is
        blocked while an owner of this generation holds the claim,
        so a mark landing during live service cannot kill it either.
        A bus error reading the marker is not proof of finished, so
        the early checks proceed and let the claim (which the bus just
        answered) decide — a transient error there must not kill a
        legitimate takeover, and the later checks back them. The
        post-subscribe check and the last check immediately before
        ``ready`` pass ``fail_closed``: by then a relay close may
        already have marked the generation and sent its no-replay
        frame past the not-yet-existing subscription, or the marker
        may have landed during the build/start after that frame was
        missed, so unknown there refuses by name
        (``relay_unavailable``) rather than readying a possibly-closed
        call.
        """
        try:
            finished = await self._redis.get(finished_key(generation))
        except Exception:  # noqa: BLE001 - handled per fail_closed below
            if not fail_closed:
                return False
            logger.warning(
                "voice.pipecat_finished_check_unavailable session=%s generation=%s",
                session_id,
                generation,
                exc_info=True,
            )
            if ownership is not None:
                await self._end_owned_call(session_id, generation, ownership, "relay_unavailable")
            else:
                await self._end_unowned_generation(session_id, generation, "relay_unavailable")
            return True
        if finished is None:
            return False
        logger.info(
            "voice.pipecat_finished_generation_refused session=%s generation=%s",
            session_id,
            generation,
        )
        # The refusal ended obeys the same invariant as every ended:
        # atomic with the finished mark, and never while a live owner
        # of this generation holds the claim (a stale/poisoned marker
        # must not kill the successor serving the call).
        if ownership is not None:
            await self._end_owned_call(
                session_id, generation, ownership, "finished: this connection already ended"
            )
        else:
            await self._end_unowned_generation(
                session_id, generation, "finished: this connection already ended"
            )
        return True

    async def _publish_ended_atomically(
        self, session_id, generation: str, reason: str, *, expected: str | None
    ) -> str:
        """Publish ``ended`` and mark finished in ONE WATCH transaction.

        Returns ``"published"``, ``"blocked"`` (a live owner forbids
        it) or ``"failed"`` (the bus failed; nothing was published or
        marked, so the caller may retry — failure is never conflated
        with ownership loss).

        ``expected`` is the caller's exact claim value when it owns
        the call: the transaction aborts unless the claim still holds
        it at the marking instant, so an ex-owner — heartbeat found a
        successor after a Redis stall past the TTL, or a newer
        generation took over — publishes nothing and marks nothing.
        Its ``ended`` would otherwise land on the successor's
        generation channel, close the relay, and the relay's ``close``
        would end the successor itself; its finished marker would
        poison the next announcement the same way. Historical
        ownership (at acquire time) is not enough.

        ``expected=None`` is a refusal by a non-owner (superseded,
        busy, already finished): the transaction aborts only while an
        owner OF THIS GENERATION holds the claim, whose live call the
        ended would kill. Marking finished here is what stops a
        delayed duplicate of the refused generation acquiring later
        and readying a call the relay already closed.

        Either way the ended and the mark are inseparable: an ended
        reaching the relay without the mark is exactly the zombie
        window (duplicate acquires, re-check finds nothing, pipeline
        readies a closed call and holds the slot until idle), and a
        mark without the ended would silence a relay still waiting.
        """
        from redis.exceptions import WatchError

        key = claim_key(session_id)
        messages = encode_json_messages(
            {"type": "ended", "reason": reason, "generation": generation}
        )
        for _ in range(5):
            try:
                async with self._redis.pipeline() as pipe:
                    await pipe.watch(key)
                    current = await pipe.get(key)
                    if isinstance(current, (bytes, bytearray)):
                        current = bytes(current).decode("utf-8", "replace")
                    if expected is not None:
                        blocked = current != expected
                    else:
                        incumbent = parse_claim_value(current)
                        blocked = incumbent is not None and incumbent[0] == generation
                    if blocked:
                        await pipe.unwatch()
                        logger.info(
                            "voice.pipecat_ended_not_published_not_owner session=%s generation=%s",
                            session_id,
                            generation,
                        )
                        return "blocked"
                    pipe.multi()
                    pipe.set(
                        finished_key(generation),
                        "1",
                        ex=int(FINISHED_GENERATION_MEMORY_SECONDS),
                    )
                    for message in messages:
                        pipe.publish(out_channel(session_id, generation), message)
                    await pipe.execute()
                    return "published"
            except WatchError:
                # The claim changed under us (a heartbeat renewal, a
                # takeover): re-read and let the check above decide.
                continue
            except Exception:  # noqa: BLE001 - bus down: nothing sent/marked
                logger.warning(
                    "voice.pipecat_ended_publish_failed session=%s generation=%s",
                    session_id,
                    generation,
                    exc_info=True,
                )
                return "failed"
        return "failed"

    async def _end_owned_call(
        self, session_id, generation: str, ownership: _ClaimOwnership, reason: str
    ) -> str:
        """End a call we own(d): atomic ended+finished, state recorded.

        The first reason wins and a published ended is never repeated
        (pipeline teardown follows several early-return refusals).
        ``blocked`` records the ownership loss the heartbeat may not
        have seen yet; ``failed`` leaves the reason pending for
        teardown's bounded retry while the claim is still held.
        """
        if ownership.ended_published:
            return "published"
        if ownership.ended_reason is None:
            ownership.ended_reason = reason
        if ownership.lost:
            return "blocked"
        status = await self._publish_ended_atomically(
            session_id, generation, ownership.ended_reason, expected=ownership.expected
        )
        if status == "published":
            ownership.ended_published = True
            ownership.finished_marked = True
        elif status == "blocked":
            ownership.lost = True
        return status

    async def _end_unowned_generation(self, session_id, generation: str, reason: str) -> str:
        """Refuse a generation we do not own, atomically (see above)."""
        return await self._publish_ended_atomically(session_id, generation, reason, expected=None)

    async def _acquire_claim(self, session_id, generation: str, owner_token: str) -> bool:
        """Own the session, taking over from an older incarnation if any.

        Returns True when this incarnation owns the claim. A newer
        generation asks the incumbent to close on the incumbent's own
        in-channel and waits for the claim to free (or expire, if the
        incumbent's process is gone); an older or duplicate generation
        is refused ``superseded`` on its own out-channel and never
        disturbs the incumbent.
        """
        expected = claim_value(generation, owner_token)
        deadline = time.monotonic() + self._takeover_wait
        while True:
            try:
                claimed = await self._redis.set(
                    claim_key(session_id), expected, nx=True, ex=self._claim_ttl
                )
            except Exception:  # noqa: BLE001 - no bus, no call, named
                logger.warning("voice.pipecat_claim_failed session=%s", session_id, exc_info=True)
                await self._end_unowned_generation(session_id, generation, "relay_unavailable")
                return False
            if claimed:
                return True
            try:
                raw_incumbent = await self._redis.get(claim_key(session_id))
            except Exception:  # noqa: BLE001 - no bus, no call, named
                logger.warning("voice.pipecat_claim_failed session=%s", session_id, exc_info=True)
                await self._end_unowned_generation(session_id, generation, "relay_unavailable")
                return False
            incumbent = parse_claim_value(raw_incumbent)
            if incumbent is None and raw_incumbent is not None:
                # A claim this protocol did not write (the pre-generation
                # unit held ``"1"`` for up to an hour): its owner cannot
                # heartbeat, answer a takeover, or be identified, and
                # waiting out its TTL would block the session long after
                # that process is gone. Compare-and-delete exactly the
                # foreign value seen, then retry the claim.
                foreign = (
                    bytes(raw_incumbent).decode("utf-8", "replace")
                    if isinstance(raw_incumbent, (bytes, bytearray))
                    else str(raw_incumbent)
                )
                logger.warning(
                    "voice.pipecat_legacy_claim_cleared session=%s generation=%s",
                    session_id,
                    generation,
                )
                try:
                    await self._claim_compare_act(session_id, foreign, renew=False)
                except Exception:  # noqa: BLE001 - no bus, no call, named
                    logger.warning(
                        "voice.pipecat_claim_failed session=%s", session_id, exc_info=True
                    )
                    await self._end_unowned_generation(session_id, generation, "relay_unavailable")
                    return False
                if time.monotonic() >= deadline:
                    # The foreign value keeps changing (or the delete
                    # keeps losing): this loop obeys the same deadline
                    # as every other takeover wait, never spins past it.
                    await self._end_unowned_generation(
                        session_id,
                        generation,
                        "busy: the previous connection did not release the session",
                    )
                    return False
                await asyncio.sleep(0.25)
                continue
            if incumbent is not None and incumbent[0] == generation:
                # Same incarnation, another owner. If that owner is alive
                # it readies/ends the relay itself and this duplicate
                # must stay silent; if it died mid-setup (workers
                # restart) its claim lapses within the TTL and THIS unit
                # must take the call over — the relay is still
                # re-announcing the same generation inside its ready
                # window. Wait for the claim to free, bounded by the
                # same takeover deadline; never publish an ending for a
                # generation a live owner may still be opening.
                if time.monotonic() >= deadline:
                    logger.info(
                        "voice.pipecat_call_claimed_elsewhere session=%s generation=%s",
                        session_id,
                        generation,
                    )
                    return False
                await asyncio.sleep(0.25)
                continue
            if incumbent is not None and not generation_is_newer(generation, incumbent[0]):
                await self._end_unowned_generation(
                    session_id, generation, "superseded by a newer connection"
                )
                return False
            if time.monotonic() >= deadline:
                await self._end_unowned_generation(
                    session_id,
                    generation,
                    "busy: the previous connection did not release the session",
                )
                return False
            if incumbent is not None:
                # Ask the old incarnation — on ITS channel, addressed to
                # ITS generation — to close and release the claim.
                with contextlib.suppress(Exception):
                    await self._redis.publish(
                        in_channel(session_id, incumbent[0]),
                        encode_json(
                            {
                                "type": "close",
                                "generation": incumbent[0],
                                "reason": "superseded",
                                "superseded_by": generation,
                            }
                        ),
                    )
            await asyncio.sleep(0.25)

    async def _heartbeat_claim(
        self, session_id, generation: str, ownership: _ClaimOwnership, call_task
    ):
        """Renew the claim while the call lives; end it if ownership is lost."""
        while True:
            await asyncio.sleep(self._claim_heartbeat)
            try:
                renewed = await self._claim_compare_act(session_id, ownership.expected, renew=True)
            except Exception:  # noqa: BLE001 - a blip is not a takeover
                logger.warning(
                    "voice.pipecat_claim_heartbeat_failed session=%s generation=%s",
                    session_id,
                    generation,
                    exc_info=True,
                )
                continue
            if not renewed:
                logger.warning(
                    "voice.pipecat_claim_lost session=%s generation=%s",
                    session_id,
                    generation,
                )
                # Record the loss BEFORE cancelling: teardown must
                # publish no ``ended`` and mark nothing finished, or
                # it kills the successor now serving this generation.
                ownership.lost = True
                call_task.cancel()
                return

    async def _handle_call(
        self,
        session_id: uuid.UUID,
        tenant_id,
        user_id,
        generation: str,
        voice_config: dict | None = None,
    ) -> None:
        """Claim, gate, build, run one call. Every refusal is published."""
        owner_token = uuid.uuid4().hex
        expected = claim_value(generation, owner_token)
        ownership = _ClaimOwnership(expected)
        owned_claim = False
        try:
            if await self._refuse_if_finished(session_id, generation):
                return
            if not await self._acquire_claim(session_id, generation, owner_token):
                return
            owned_claim = True
            # Re-check finished AFTER acquiring: a duplicate can wait
            # inside the claim loop for the whole takeover window while
            # the incumbent finishes, marks the generation finished and
            # releases the claim — the pre-wait check is stale by then.
            # Without this, the waiter builds a pipeline and publishes
            # ``ready`` for a call the relay already closed (zombie
            # takeover), holding the single slot until idle if the
            # close was lost. A legitimate takeover from a dead owner
            # is unaffected: a dead owner never marked finished.
            if await self._refuse_if_finished(session_id, generation, ownership):
                return
            # Subscribe to this incarnation's in-channel BEFORE any gate
            # or build work: a ``close`` published while the pipeline is
            # still building (relay ready-timeout, takeover) is buffered
            # by the subscription instead of being lost until idle.
            pubsub = self._redis.pubsub()
            try:
                await pubsub.subscribe(in_channel(session_id, generation))
            except Exception:  # noqa: BLE001 - no bus, no call, named
                logger.warning(
                    "voice.pipecat_subscribe_failed session=%s generation=%s",
                    session_id,
                    generation,
                    exc_info=True,
                )
                await self._end_owned_call(session_id, generation, ownership, "relay_unavailable")
                with contextlib.suppress(Exception):
                    await pubsub.aclose()
                return
            # Re-check finished once more, now subscribed: a relay
            # close before this subscription existed (frames lost, no
            # replay) usually left its finished mark behind for this
            # check, but its pre-publish mark attempts may have failed
            # with the post-publish attempt landing only later — that
            # interleaving is caught by the pre-ready re-check, not
            # here. A close after this check is heard by a drain
            # before ready, refused by that pre-ready re-check if it
            # lands after the last drain, or heard by the relay loop
            # after ready. This check is fail-closed: if reading the
            # marker errors here, unknown is not waved through into a
            # build — the call is refused ``relay_unavailable``. The
            # earlier checks stay fail-open precisely because this
            # check and the pre-ready re-check back them.
            if await self._refuse_if_finished(session_id, generation, ownership, fail_closed=True):
                await close_pubsub(pubsub, in_channel(session_id, generation))
                return
            call_task = asyncio.create_task(
                self._run_claimed_call(
                    session_id,
                    tenant_id,
                    user_id,
                    generation,
                    pubsub,
                    ownership,
                    voice_config=voice_config,
                ),
                name=f"pipecat-pipeline-{session_id}",
            )
            self._inner_call_tasks.add(call_task)
            call_task.add_done_callback(self._inner_call_tasks.discard)
            heartbeat = asyncio.create_task(
                self._heartbeat_claim(session_id, generation, ownership, call_task),
                name=f"pipecat-claim-heartbeat-{session_id}",
            )
            try:
                await call_task
            except Exception:  # noqa: BLE001 - never a silent hang
                # A failure escaping the claimed-call path (a bus error
                # in the first drain, a gate that raised) must still end
                # the relay by name: silence leaves it re-announcing
                # into a generation this unit is about to remember as
                # finished, hanging until the ready timeout.
                logger.exception(
                    "voice.pipecat_call_unexpected_failure session=%s generation=%s",
                    session_id,
                    generation,
                )
                await self._end_owned_call(session_id, generation, ownership, "pipeline_failed")
            except asyncio.CancelledError:
                # The heartbeat cancelling the call (claim lost) is a
                # normal end for this incarnation; only a cancellation
                # of THIS task (shutdown) propagates.
                if asyncio.current_task().cancelling():
                    raise
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await heartbeat
                # aclose even when unsubscribe fails (see close_pubsub).
                await close_pubsub(pubsub, in_channel(session_id, generation))
        finally:
            self._active_generations.discard(generation)
            now = time.monotonic()
            if owned_claim and not ownership.finished_marked and not ownership.lost:
                # Settle the atomic ended+finished before releasing
                # the claim, retrying a bus failure a bounded number
                # of times while the claim is still held: a waiting
                # duplicate cannot acquire in the gap, and once the
                # transaction lands its finished re-check refuses it.
                # Ownership loss (``blocked``) is final and retries
                # nothing — the successor's call is not ours to end.
                # If every retry fails, nothing was published or
                # marked (the transaction is atomic), so no local
                # finished mark is recorded either: the relay never
                # got an ended, is still re-announcing, and a later
                # takeover is legitimate, not a zombie. Recording a
                # local mark here would poison exactly that takeover.
                # The one way that takeover stops being legitimate is
                # the relay giving up meanwhile (ready timeout): its
                # close() marks the generation finished itself, and
                # the waiting duplicate's re-check refuses on that.
                with contextlib.suppress(Exception):
                    await self._claim_compare_act(session_id, expected, renew=True)
                for attempt in range(END_SETTLE_ATTEMPTS):
                    if attempt:
                        await asyncio.sleep(END_SETTLE_BACKOFF_SECONDS * attempt)
                    status = await self._end_owned_call(
                        session_id, generation, ownership, ownership.ended_reason or "closed"
                    )
                    if status != "failed":
                        break
            if owned_claim and ownership.finished_marked:
                # Only the CURRENT owner marks finished — in local
                # memory AND on the bus, in the same transaction as
                # the ended. A duplicate that was refused (claimed
                # elsewhere, superseded, bus down) must not poison a
                # generation that is still legitimately retrying, and
                # neither may an ex-owner whose claim a successor
                # legitimately took while Redis stalled: the local
                # mark alone used to silence every re-announcement on
                # this process for five minutes, including the one
                # that should have taken over from a dead owner, and
                # the bus mark would kill the successor's live call
                # from a third process.
                self._finished_generations[generation] = now
            stale = [
                gen
                for gen, finished_at in self._finished_generations.items()
                if now - finished_at > FINISHED_GENERATION_MEMORY_SECONDS
            ]
            for gen in stale:
                del self._finished_generations[gen]
            # Compare-and-delete: only our own claim is ever released.
            with contextlib.suppress(Exception):
                await self._claim_compare_act(session_id, expected, renew=False)

    async def _run_claimed_call(
        self,
        session_id,
        tenant_id,
        user_id,
        generation,
        pubsub,
        ownership: _ClaimOwnership,
        voice_config: dict | None = None,
    ) -> None:
        refusals = self._config_refusals()
        if refusals:
            self.counts["refused_config"] = self.counts.get("refused_config", 0) + 1
            await self._end_owned_call(session_id, generation, ownership, refusals[0])
            return
        memory_refusal = self._memory_refusal(stage="pre_build")
        if memory_refusal:
            self.counts["refused_memory"] = self.counts.get("refused_memory", 0) + 1
            logger.warning(
                "voice.pipecat_call_refused_memory session=%s refusal=%s",
                session_id,
                memory_refusal,
            )
            await self._end_owned_call(session_id, generation, ownership, memory_refusal)
            return
        async with self._admission_lock:
            if self._semaphore.locked():
                self.counts["refused_busy"] = self.counts.get("refused_busy", 0) + 1
                logger.info("voice.pipecat_call_busy session=%s", session_id)
                await self._end_owned_call(
                    session_id,
                    generation,
                    ownership,
                    "busy: one Pipecat call at a time on workers",
                )
                return
            await self._semaphore.acquire()
        try:
            await self._run_pipeline(
                session_id,
                tenant_id,
                user_id,
                generation,
                pubsub,
                ownership,
                voice_config=voice_config,
            )
        finally:
            self._semaphore.release()

    async def _drain_pending_control(
        self, pubsub, generation: str, visual: dict, reassembler
    ) -> bool:
        """True when a ``close`` for this incarnation is already queued.

        Runs between build stages: the subscription was live throughout,
        so a close published during the cold build or pipeline start is
        waiting here. A queued visual reference is kept, not dropped.
        """
        while True:
            try:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.01)
            except (TimeoutError, RedisTimeoutError):
                return False  # idle read bound: no queued close
            if message is None:
                return False
            decoded = decode_message(message.get("data"))
            if decoded is None or decoded[0] != "json":
                continue
            payload = reassembler.feed(decoded[1])
            if payload is None:
                continue
            if payload.get("generation") != generation:
                continue
            if payload.get("type") == "close":
                return True
            if payload.get("type") == "visual_context":
                visual["ref"] = _visual_ref_from_payload(payload.get("ref"))

    async def _run_pipeline(
        self,
        session_id,
        tenant_id,
        user_id,
        generation,
        pubsub,
        ownership: _ClaimOwnership,
        voice_config: dict | None = None,
    ) -> None:
        visual: dict = {"ref": None}
        reassembler = JsonReassembler()
        end_reason = "closed"

        async def send_audio(pcm: bytes) -> None:
            if ownership.lost:
                return
            # Split at the sender: one message never exceeds the
            # protocol cap, so answer audio cannot be dropped whole
            # at the relay for being a long sentence.
            for message in encode_audio_messages(pcm):
                await self._redis.publish(out_channel(session_id, generation), message)

        async def send_transcript(frame: dict) -> None:
            if ownership.lost:
                return
            # Chunked at the sender: a long answer with render blocks
            # arrives intact instead of vanishing over the JSON cap.
            for message in encode_json_messages({**frame, "generation": generation}):
                await self._redis.publish(out_channel(session_id, generation), message)

        async def send_playback_stop() -> None:
            if ownership.lost:
                return
            await self._publish_out(session_id, generation, {"type": "playback_stop"})

        if await self._drain_pending_control(pubsub, generation, visual, reassembler):
            logger.info(
                "voice.pipecat_call_closed_before_build session=%s generation=%s",
                session_id,
                generation,
            )
            await self._end_owned_call(session_id, generation, ownership, "closed")
            return
        try:
            session = self._build_session(
                session_id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                voice_config=voice_config,
                visual=visual,
                send_audio=send_audio,
                send_transcript=send_transcript,
                send_playback_stop=send_playback_stop,
            )
        except VoiceUnitUnavailable as exc:
            await self._end_owned_call(session_id, generation, ownership, str(exc))
            return
        except Exception:  # noqa: BLE001 - refused, named, pools safe
            logger.exception("voice.pipecat_build_failed session=%s", session_id)
            await self._end_owned_call(session_id, generation, ownership, "pipeline_unavailable")
            return

        try:
            # The cold build may have outlasted the relay's ready
            # timeout: its close is queued on the subscription made
            # before building. Honour it instead of saying ready to a
            # caller who already left and holding the slot until idle.
            if await self._drain_pending_control(pubsub, generation, visual, reassembler):
                logger.info(
                    "voice.pipecat_call_closed_during_build session=%s generation=%s",
                    session_id,
                    generation,
                )
                await self._end_owned_call(session_id, generation, ownership, "closed")
                return
            memory_refusal = self._memory_refusal(stage="post_build")
            if memory_refusal:
                self.counts["refused_memory"] = self.counts.get("refused_memory", 0) + 1
                logger.warning(
                    "voice.pipecat_call_refused_memory_post_build session=%s refusal=%s",
                    session_id,
                    memory_refusal,
                )
                await self._end_owned_call(session_id, generation, ownership, memory_refusal)
                return
            await session.start()
            if await self._drain_pending_control(pubsub, generation, visual, reassembler):
                logger.info(
                    "voice.pipecat_call_closed_during_start session=%s generation=%s",
                    session_id,
                    generation,
                )
                await self._end_owned_call(session_id, generation, ownership, "closed")
                return
            memory_refusal = self._memory_refusal(stage="post_build")
            if memory_refusal:
                self.counts["refused_memory"] = self.counts.get("refused_memory", 0) + 1
                logger.warning(
                    "voice.pipecat_call_refused_memory_post_start session=%s refusal=%s",
                    session_id,
                    memory_refusal,
                )
                await self._end_owned_call(session_id, generation, ownership, memory_refusal)
                return
            if ownership.lost:
                return
            # Last finished re-check, immediately before ready and
            # fail-closed: the relay's marker can land after the
            # post-subscribe check — including after its first close
            # frame, when the pre-publish mark attempts failed and the
            # post-publish attempt succeeds — while that close frame
            # is missed. Without this, the duplicate builds through
            # every earlier check and readies a closed call, holding
            # the single slot until idle. A marker landing after this
            # check is inside the documented residual windows only if
            # both relay close publishes also fail or are missed (or
            # every marker attempt fails and both closes fail or are
            # missed while this read succeeds finding no marker).
            if await self._refuse_if_finished(session_id, generation, ownership, fail_closed=True):
                return
            if ownership.lost:
                return
            await self._publish_out(session_id, generation, {"type": "ready"})
            self.counts["calls"] = self.counts.get("calls", 0) + 1
            logger.info(
                "voice.pipecat_call_ready session=%s generation=%s memory=%s",
                session_id,
                generation,
                self._memory_snapshot_detail(),
            )
            # Greeting only now: ready is committed, so the first
            # sound can never belong to a refused call.
            greet = getattr(session, "greet", None)
            if greet is not None:
                await greet()
            end_reason = await self._relay_with_watchers(
                session_id,
                generation,
                session,
                visual,
                pubsub,
                reassembler,
                send_playback_stop,
                ownership,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one call dies, the unit lives
            logger.exception("voice.pipecat_call_failed session=%s", session_id)
            end_reason = "pipeline_failed"
        finally:
            with contextlib.suppress(Exception):
                await session.close()
            # Carrier minutes into the budget ledger, once per call,
            # before the ended frame: the spend already happened.
            await self._book_carrier_usage(session_id, tenant_id, session)
            # Atomic ended+finished, owner-only: an ex-owner cancelled
            # by its heartbeat publishes nothing here, so the relay
            # serving the successor is never closed by our teardown.
            # A bus failure leaves the reason pending for _handle_call's
            # bounded teardown retry under the still-held claim.
            await self._end_owned_call(session_id, generation, ownership, end_reason)

    async def _relay_with_watchers(
        self,
        session_id,
        generation,
        session,
        visual,
        pubsub,
        reassembler,
        send_playback_stop,
        ownership: _ClaimOwnership,
    ) -> str:
        """Relay caller frames until close/idle, a fatal provider
        failure, or memory pressure during the call. Returns the
        named reason the call ended."""
        relay_task = asyncio.create_task(
            self._relay_in(session_id, generation, session, visual, pubsub, reassembler),
            name=f"pipecat-relay-in-{session_id}",
        )
        reason: dict[str, str] = {}

        async def watch_fatal() -> None:
            wait_fatal = getattr(session, "wait_fatal", None)
            if wait_fatal is None:
                return
            reason["value"] = await wait_fatal()
            relay_task.cancel()

        async def watch_memory() -> None:
            breaches = 0
            while True:
                await asyncio.sleep(self._memory_check_interval)
                refusal = self._memory_refusal(stage="post_build")
                if refusal is None:
                    breaches = 0
                    continue
                breaches += 1
                logger.warning(
                    "voice.pipecat_memory_pressure session=%s breaches=%s refusal=%s",
                    session_id,
                    breaches,
                    refusal,
                )
                if breaches >= MEMORY_BREACH_LIMIT:
                    self.counts["ended_memory"] = self.counts.get("ended_memory", 0) + 1
                    reason["value"] = f"memory_pressure: {refusal}"
                    with contextlib.suppress(Exception):
                        await send_playback_stop()
                    relay_task.cancel()
                    return

        async def watch_heartbeat() -> None:
            while True:
                await asyncio.sleep(self._heartbeat_seconds)
                if ownership.lost:
                    return
                await self._publish_out(session_id, generation, {"type": "heartbeat"})

        watchers = [
            asyncio.create_task(watch_fatal(), name="pipecat-fatal-watch"),
            asyncio.create_task(watch_memory(), name="pipecat-memory-watch"),
            asyncio.create_task(watch_heartbeat(), name="pipecat-heartbeat"),
        ]
        try:
            await relay_task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                relay_task.cancel()
                raise
            # A watcher cancelled the relay: the call ends by the
            # watcher's named reason, not as a shutdown.
        finally:
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)
        return reason.get("value", "closed")

    async def _relay_in(
        self, session_id, generation, session, visual: dict, pubsub, reassembler
    ) -> None:
        """Caller frames from the bus into the pipeline, until close/idle."""
        last_traffic = time.monotonic()
        while True:
            try:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            except (TimeoutError, RedisTimeoutError):
                message = None  # idle read bound: the idle check decides
            if message is None:
                if time.monotonic() - last_traffic > self._idle_timeout:
                    logger.info("voice.pipecat_call_idle session=%s", session_id)
                    return
                continue
            last_traffic = time.monotonic()
            decoded = decode_message(message.get("data"))
            if decoded is None:
                continue
            kind, payload = decoded
            if kind == "audio":
                await session.queue_audio(payload)
                continue
            payload = reassembler.feed(payload)
            if payload is None:
                continue
            if payload.get("generation") != generation:
                # Another incarnation's control, however it arrived:
                # it does not interrupt, hand off, or close this call.
                continue
            frame_type = payload.get("type")
            if frame_type == "close":
                return
            if frame_type == "interrupt":
                await session.interrupt()
            elif frame_type == "handoff":
                handoff = getattr(session, "handoff", None)
                if handoff is not None:
                    await handoff()
                else:
                    await session.interrupt()
                visual["handed_off"] = True
            elif frame_type == "visual_context":
                visual["ref"] = _visual_ref_from_payload(payload.get("ref"))

    def _shared_sawtak_client(self) -> SawtakClient:
        if self._sawtak_client is None:
            self._sawtak_client = SawtakClient(SawtakConfig.from_settings(self._settings))
        return self._sawtak_client

    def _build_session(
        self,
        *,
        session_id,
        tenant_id,
        user_id,
        visual,
        send_audio,
        send_transcript,
        send_playback_stop,
        voice_config: dict | None = None,
    ):
        if self._session_factory is not None:
            # Test seam: hand the carrier config only to factories that
            # declare it, so existing fakes keep their exact signature.
            import inspect

            kwargs = {}
            params = inspect.signature(self._session_factory).parameters
            if "voice_config" in params or any(
                param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
            ):
                kwargs["voice_config"] = voice_config
            return self._session_factory(
                session_id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                visual=visual,
                send_audio=send_audio,
                send_transcript=send_transcript,
                send_playback_stop=send_playback_stop,
                **kwargs,
            )
        # Probe the native stack once: a broken Pipecat install
        # refuses every call with the same named reason instead of
        # dying inside the first pipeline.
        if not self._probed:
            from app.workers.voice.pipeline import probe_audio_stack

            self._probe_refusal = probe_audio_stack()
            self._probed = True
        if self._probe_refusal:
            raise VoiceUnitUnavailable(self._probe_refusal)

        from app.modules.voice.application.browser_call import _prepare_context, _turn_runner
        from app.modules.voice.application.prefetch import VoicePrefetch
        from app.workers.voice.pipeline import build_call_session

        prefetch = VoicePrefetch(_prepare_context(tenant_id, user_id))
        prefetch.warm()
        # Warm Sawtak's pooled TLS connection at call open too: the
        # first sentence's TTFA should measure synthesis, not a
        # handshake. Fire-and-forget; failure changes nothing.
        import asyncio as _asyncio
        import contextlib as _contextlib

        with _contextlib.suppress(RuntimeError):
            _asyncio.ensure_future(self._shared_sawtak_client().warm())
        turn_runner = _turn_runner(
            session_id, tenant_id, user_id, send_transcript, visual, prefetch
        )

        async def on_turn_metrics(metrics: dict) -> None:
            from app.modules.voice.application.turn_metrics import persist_turn_metrics

            assistant_message_id = metrics.pop("assistant_message_id", None)
            await persist_turn_metrics(
                tenant_id=tenant_id,
                assistant_message_id=assistant_message_id,
                metrics=metrics,
                interruption_state=(
                    str(metrics.get("interruption_reason")) if metrics.get("interrupted") else None
                ),
            )

        return build_call_session(
            session_id=session_id,
            turn_runner=turn_runner,
            send_audio=send_audio,
            send_playback_stop=send_playback_stop,
            send_transcript=send_transcript,
            sawtak_client=self._shared_sawtak_client(),
            stt_config=DeepgramConfig.from_settings(self._settings),
            voice_config=voice_config,
            on_turn_metrics=on_turn_metrics,
        )

    async def _book_carrier_usage(self, session_id, tenant_id, session) -> None:
        """Book this call's STT/TTS minutes into ai_usage, once, at call end.

        Carrier minutes were the last spend invisible to the budget cap:
        the brain's tokens booked, Deepgram/Sawtak minutes did not. Priced
        at the operator per-minute rates, bucketed to the session's agent
        when resolvable (else the platform bucket), best-effort — booking
        must never break call teardown.
        """
        usage_seconds = getattr(session, "usage_seconds", None)
        if usage_seconds is None:
            return
        try:
            stt_seconds, tts_seconds = usage_seconds()
            if stt_seconds <= 0 and tts_seconds <= 0:
                return
            from decimal import Decimal

            from app.modules.ai.usage import PLATFORM_BUCKET, book_usage_best_effort
            from app.modules.voice.application.turn_metrics import carrier_cost

            cost, stt_minutes, tts_minutes = carrier_cost(
                stt_seconds=stt_seconds,
                tts_seconds=tts_seconds,
                stt_cost_per_minute=Decimal(
                    str(getattr(self._settings, "ai_stt_cost_per_minute", 0.01))
                ),
                tts_cost_per_minute=Decimal(
                    str(getattr(self._settings, "ai_tts_cost_per_minute", 0.01))
                ),
            )
            agent_id = await self._agent_id_for_session(session_id, tenant_id)
            # book_usage_best_effort wants a caller session for its
            # fallback; the booking itself commits on its own session.
            from app.core.db import get_sessionmaker

            async with get_sessionmaker()() as booking_session:
                await book_usage_best_effort(
                    booking_session,
                    uuid.UUID(str(tenant_id)),
                    agent_id=agent_id if agent_id is not None else PLATFORM_BUCKET,
                    cost=cost,
                )
            logger.info(
                "voice.pipecat_carrier_booked session=%s stt_minutes=%s "
                "tts_minutes=%s cost=%s agent_bucket=%s",
                session_id,
                round(float(stt_minutes), 3),
                round(float(tts_minutes), 3),
                cost,
                agent_id is not None,
            )
        except Exception:  # noqa: BLE001 - booking never breaks teardown
            logger.warning(
                "voice.pipecat_carrier_booking_failed session=%s",
                session_id,
                exc_info=True,
            )

    async def _agent_id_for_session(self, session_id, tenant_id):
        """The agent this voice session speaks as, via its thread, or None."""
        try:
            from sqlalchemy import select

            from app.core.db import bind_tenant, get_sessionmaker
            from app.modules.ai.models import AIChatThread
            from app.modules.voice.domain.models import VoiceSessionRow

            async with get_sessionmaker()() as session:
                await bind_tenant(session, uuid.UUID(str(tenant_id)))
                row = (
                    await session.execute(
                        select(VoiceSessionRow).where(
                            VoiceSessionRow.id == uuid.UUID(str(session_id)),
                            VoiceSessionRow.tenant_id == uuid.UUID(str(tenant_id)),
                        )
                    )
                ).scalar_one_or_none()
                if row is None or row.ai_chat_thread_id is None:
                    return None
                thread = (
                    await session.execute(
                        select(AIChatThread).where(
                            AIChatThread.id == row.ai_chat_thread_id,
                            AIChatThread.tenant_id == uuid.UUID(str(tenant_id)),
                        )
                    )
                ).scalar_one_or_none()
                return thread.agent_id if thread is not None else None
        except Exception:  # noqa: BLE001 - bucket fallback is the platform bucket
            logger.warning("voice.carrier_agent_resolve_failed", exc_info=True)
            return None


def _visual_ref_from_payload(payload):
    """Rebuild the screen reference the API relayed, or None.

    References only — deck/item ids the turn runner resolves into fresh
    tenant-scoped facts under the caller's permissions, exactly as the
    GPT-Live path does with the frame it parsed off the socket.
    """
    if not isinstance(payload, dict):
        return None
    from app.modules.voice.application.visual_context import VisualContextRef

    try:
        return VisualContextRef(
            deck=payload.get("deck"),
            item_id=payload.get("item_id"),
            left_id=payload.get("left_id"),
            right_id=payload.get("right_id"),
            query=str(payload.get("query") or ""),
            count=payload.get("count"),
            position=payload.get("position"),
            state=str(payload.get("state") or "ready"),
            closed=bool(payload.get("closed")),
        )
    except Exception:  # noqa: BLE001 - a bad ref is no ref, never a crash
        return None
