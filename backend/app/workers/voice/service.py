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
  memory is read; under the configured floor the call is refused
  instead of risking an OOM kill that takes the pools down with it.
* **Lazy everything.** Pipecat, Silero, RNNoise and onnxruntime are
  imported on the first accepted call, after the config refusals
  (Sawtak key/voice, STT credential) have had their say. With
  ``VOICE_RUNTIME`` off or ``gpt_live`` this service is not even
  constructed by the entrypoint.
* **Claim lock.** A Redis ``SET NX`` per session means exactly one
  workers process owns a call even if the service scales later; the
  loser stays silent and the winner's ``ready`` is the only one.
* **Same brain.** Turns run through ``browser_call._turn_runner`` —
  ``run_voice_turn`` over the call's thread, tenant context re-resolved
  per turn under the same permissions as chat. No second brain, no
  parallel tools, no separate memory.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable

from app.modules.voice.runtime.pipecat_protocol import (
    SESSIONS_CHANNEL,
    claim_key,
    decode_message,
    encode_audio,
    encode_json,
    in_channel,
    make_voice_redis,
    out_channel,
    parse_session_start,
)
from app.workers.voice.sawtak_tts import SawtakClient, SawtakConfig
from app.workers.voice.stt import SttClient, SttConfig

logger = logging.getLogger(__name__)

#: One call at a time in this process. Fixed, not a setting: the box is
#: shared with the pools and this bound is the trial's safety contract.
MAX_CONCURRENT_CALLS = 1
#: Claim lock lifetime; renewed by the call's own lifetime, released on
#: close. Long enough for the longest call cap, short enough that a
#: dead workers process frees the session for a reconnect.
CLAIM_TTL_SECONDS = 3600
#: A call with no relay traffic for this long is over (tab died, API
#: restarted): the pipeline is closed and the slot freed.
IDLE_TIMEOUT_SECONDS = 120.0


class VoiceUnitUnavailable(Exception):
    """The unit cannot take this call; the reason is named, no secrets."""


class PipecatVoiceService:
    """Redis-facing front door to the Pipecat pipeline. One per process."""

    def __init__(
        self,
        settings,
        *,
        redis_client=None,
        free_memory_mb: Callable[[], float | None] | None = None,
        session_factory: Callable | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis_client if redis_client is not None else make_voice_redis()
        self._owns_redis = redis_client is None
        if free_memory_mb is None:
            from app.workers.ocr.service import cgroup_free_memory_mb

            free_memory_mb = cgroup_free_memory_mb
        self._free_memory_mb = free_memory_mb
        # Tests inject a fake pipeline session; production builds the
        # real Pipecat one (lazy import inside the factory).
        self._session_factory = session_factory
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_CALLS)
        self._task: asyncio.Task | None = None
        self._subscribed = asyncio.Event()
        self._call_tasks: set[asyncio.Task] = set()
        self._stopping = False
        self._probe_refusal: str | None = None
        self._probed = False
        self.counts: dict[str, int] = {}

    # -- lifecycle -----------------------------------------------------

    async def start(self) -> None:
        """Subscribe for session announcements. Refusals are logged now.

        A misconfigured unit (no Sawtak key, no STT credential) still
        subscribes so each call attempt gets a named refusal on its out
        channel instead of a 20-second ready timeout — the operator
        sees the reason in the log and the caller is refused promptly.
        """
        for refusal in self._config_refusals():
            logger.warning("voice.pipecat_unit_unavailable reason=%s", refusal)
        self._task = asyncio.create_task(self._listen(), name="pipecat-voice-unit")
        # Start is not done until the subscription is live: an
        # announcement published into the gap would be lost (pub/sub
        # has no replay) and the caller would wait out the ready
        # timeout for a unit that was merely still subscribing.
        await asyncio.wait_for(self._subscribed.wait(), timeout=10.0)
        logger.info("voice.pipecat_unit_started concurrency=%s", MAX_CONCURRENT_CALLS)

    async def stop(self) -> None:
        self._stopping = True
        for task in list(self._call_tasks):
            task.cancel()
        if self._call_tasks:
            await asyncio.gather(*self._call_tasks, return_exceptions=True)
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        if self._owns_redis:
            with contextlib.suppress(Exception):
                await self._redis.aclose()

    def _config_refusals(self) -> list[str]:
        refusals = []
        sawtak = SawtakConfig.from_settings(self._settings).refusal()
        if sawtak:
            refusals.append(sawtak)
        stt = SttConfig.from_settings(self._settings).refusal()
        if stt:
            refusals.append(stt)
        return refusals

    def _memory_refusal(self) -> str | None:
        floor = int(getattr(self._settings, "voice_pipecat_min_free_memory_mb", 192) or 0)
        if floor <= 0:
            return None
        free = self._free_memory_mb()
        if free is not None and free < floor:
            return (
                f"workers memory headroom {free:.0f} MB is under the {floor} MB floor; "
                "Pipecat voice is refused so the pools keep their memory"
            )
        return None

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
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    decoded = decode_message(message.get("data"))
                    if decoded is None or decoded[0] != "json":
                        continue
                    parsed = parse_session_start(decoded[1])
                    if parsed is None:
                        continue
                    session_id, tenant_id, user_id = parsed
                    task = asyncio.create_task(
                        self._handle_call(session_id, tenant_id, user_id),
                        name=f"pipecat-call-{session_id}",
                    )
                    self._call_tasks.add(task)
                    task.add_done_callback(self._call_tasks.discard)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - reconnect, pools unaffected
                logger.warning("voice.pipecat_unit_listen_failed", exc_info=True)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            finally:
                with contextlib.suppress(Exception):
                    await pubsub.unsubscribe(SESSIONS_CHANNEL)
                    await pubsub.aclose()

    async def _publish_out(self, session_id, payload: dict) -> None:
        with contextlib.suppress(Exception):
            await self._redis.publish(out_channel(session_id), encode_json(payload))

    async def _handle_call(self, session_id: uuid.UUID, tenant_id, user_id) -> None:
        """Claim, gate, build, run one call. Every refusal is published."""
        # Exactly one owner per session, even across processes.
        try:
            claimed = await self._redis.set(
                claim_key(session_id), "1", nx=True, ex=CLAIM_TTL_SECONDS
            )
        except Exception:  # noqa: BLE001 - no bus, no call, named
            logger.warning("voice.pipecat_claim_failed session=%s", session_id, exc_info=True)
            await self._publish_out(session_id, {"type": "ended", "reason": "relay_unavailable"})
            return
        if not claimed:
            logger.info("voice.pipecat_call_claimed_elsewhere session=%s", session_id)
            return
        try:
            await self._run_claimed_call(session_id, tenant_id, user_id)
        finally:
            with contextlib.suppress(Exception):
                await self._redis.delete(claim_key(session_id))

    async def _run_claimed_call(self, session_id, tenant_id, user_id) -> None:
        refusals = self._config_refusals()
        if refusals:
            self.counts["refused_config"] = self.counts.get("refused_config", 0) + 1
            await self._publish_out(session_id, {"type": "ended", "reason": refusals[0]})
            return
        if self._semaphore.locked():
            self.counts["refused_busy"] = self.counts.get("refused_busy", 0) + 1
            logger.info("voice.pipecat_call_busy session=%s", session_id)
            await self._publish_out(
                session_id,
                {"type": "ended", "reason": "busy: one Pipecat call at a time on workers"},
            )
            return
        memory_refusal = self._memory_refusal()
        if memory_refusal:
            self.counts["refused_memory"] = self.counts.get("refused_memory", 0) + 1
            logger.warning("voice.pipecat_call_refused_memory session=%s", session_id)
            await self._publish_out(session_id, {"type": "ended", "reason": memory_refusal})
            return
        async with self._semaphore:
            await self._run_pipeline(session_id, tenant_id, user_id)

    async def _run_pipeline(self, session_id, tenant_id, user_id) -> None:
        visual: dict = {"ref": None}

        async def send_audio(pcm: bytes) -> None:
            await self._redis.publish(out_channel(session_id), encode_audio(pcm))

        async def send_transcript(frame: dict) -> None:
            await self._redis.publish(out_channel(session_id), encode_json(frame))

        try:
            session = self._build_session(
                session_id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                visual=visual,
                send_audio=send_audio,
                send_transcript=send_transcript,
            )
        except VoiceUnitUnavailable as exc:
            await self._publish_out(session_id, {"type": "ended", "reason": str(exc)})
            return
        except Exception:  # noqa: BLE001 - refused, named, pools safe
            logger.exception("voice.pipecat_build_failed session=%s", session_id)
            await self._publish_out(session_id, {"type": "ended", "reason": "pipeline_unavailable"})
            return

        pubsub = self._redis.pubsub()
        try:
            # Subscribe BEFORE ready: no caller frame lands in a channel
            # nobody is listening to yet.
            await pubsub.subscribe(in_channel(session_id))
            await session.start()
            await self._publish_out(session_id, {"type": "ready"})
            self.counts["calls"] = self.counts.get("calls", 0) + 1
            logger.info("voice.pipecat_call_ready session=%s", session_id)
            await self._relay_in(session_id, session, visual, pubsub)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one call dies, the unit lives
            logger.exception("voice.pipecat_call_failed session=%s", session_id)
            await self._publish_out(session_id, {"type": "ended", "reason": "pipeline_failed"})
        finally:
            with contextlib.suppress(Exception):
                await session.close()
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(in_channel(session_id))
                await pubsub.aclose()
            await self._publish_out(session_id, {"type": "ended", "reason": "closed"})

    async def _relay_in(self, session_id, session, visual: dict, pubsub) -> None:
        """Caller frames from the bus into the pipeline, until close/idle."""
        import time

        last_traffic = time.monotonic()
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message is None:
                if time.monotonic() - last_traffic > IDLE_TIMEOUT_SECONDS:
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

    def _build_session(
        self, *, session_id, tenant_id, user_id, visual, send_audio, send_transcript
    ):
        if self._session_factory is not None:
            return self._session_factory(
                session_id=session_id,
                tenant_id=tenant_id,
                user_id=user_id,
                visual=visual,
                send_audio=send_audio,
                send_transcript=send_transcript,
            )
        # Probe the native stack once: a broken Pipecat/RNNoise install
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
        turn_runner = _turn_runner(
            session_id, tenant_id, user_id, send_transcript, visual, prefetch
        )
        return build_call_session(
            session_id=session_id,
            turn_runner=turn_runner,
            send_audio=send_audio,
            sawtak_client=SawtakClient(SawtakConfig.from_settings(self._settings)),
            stt_client=SttClient(SttConfig.from_settings(self._settings)),
        )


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
