"""The wire between the API's audio socket and the Pipecat unit in workers.

Workers have no public ingress, so the browser keeps its existing door:
PCM over the API websocket (``/voice/sessions/{id}/stream``, ticket
authenticated exactly as before). When ``VOICE_RUNTIME=pipecat`` the API
relays frames to the workers process over Redis pub/sub and the Pipecat
pipeline lives there — concurrency 1, memory-gated, beside the pools it
must never starve. When the unit moves to its own service (Northflank
upgrade), only this transport changes; the pipeline does not.

Every relay connection is one *incarnation* of a session, named by a
generation (creation time + random suffix) the relay mints when the
socket opens. A reconnect or takeover of the same session is a NEW
generation, and everything on the bus is scoped to it, so a frame from
a dead incarnation can never land in — or kill — its replacement:

* ``voice:pipecat:sessions`` — session-start announcements (JSON,
  carrying the generation).
* ``voice:pipecat:in:{session_id}:{generation}`` — API -> workers:
  caller PCM and control (interrupt, visual context, close). Control
  JSON repeats the generation and the unit drops anything else.
* ``voice:pipecat:out:{session_id}:{generation}`` — workers -> API:
  answer PCM, transcript frames, ready/ended. JSON repeats the
  generation and the relay drops anything else, so a stale ``ended``
  from the previous incarnation cannot close the new call.
* ``voice:pipecat:claim:{session_id}`` — the session's ownership lock
  (one per session, not per generation): its value is
  ``{generation}:{owner_token}``. Exactly one workers process owns a
  call; a newer generation may take over by asking the old incarnation
  to close on its own in-channel, and the owner heartbeats the claim
  so a dead workers process frees the session in seconds, not an hour.
  Release and renewal are compare-and-act on the owner token: an old
  incarnation can never delete or extend a successor's claim.

Every message is one prefix byte plus a payload: ``A`` + raw PCM16 mono
24 kHz (the rate the browser already sends and plays), or ``J`` + a JSON
object with a ``type``. Redis pub/sub is fire-and-forget, so the API
waits for the unit's ``ready`` before forwarding audio (buffering a
bounded head of the caller's first words) and the unit subscribes to the
in-channel BEFORE it builds the pipeline or says ready — no frame (and
no ready-timeout ``close``) is published into a channel nobody is
listening to yet.

Size caps are enforced at the SENDER, never by silent drops at the
receiver: audio is split into bounded messages
(:func:`encode_audio_messages`) and a JSON payload over the cap (a long
transcript with render blocks is the real case) travels as base64
chunks (:func:`encode_json_messages`) that the receiver reassembles
(:class:`JsonReassembler`). A message that still arrives over a cap —
a foreign publisher, a bug — is dropped WITH a log line naming its
size, so the drop is never invisible.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import time
import uuid
from typing import Any

logger = logging.getLogger(__name__)

SESSIONS_CHANNEL = "voice:pipecat:sessions"

#: PCM16 mono at this rate in both directions — the browser's existing
#: contract (frontend resamples mic input to 24 kHz and plays 24 kHz).
PCM_RATE = 24000

_AUDIO = b"A"
_JSON = b"J"

#: One JSON message on the bus. A payload bigger than this is chunked by
#: the sender (see :func:`encode_json_messages`), never sent whole to be
#: dropped at the far end.
MAX_JSON_BYTES = 64 * 1024
#: One audio message is a browser frame (tens of ms); a megabyte of "PCM"
#: in one message is not a frame. Senders split at
#: :data:`AUDIO_CHUNK_BYTES`, far under this receiver cap.
MAX_AUDIO_BYTES = 256 * 1024
#: Sender-side audio split: 16 KB is ~340 ms of PCM16 24 kHz — small
#: enough that one message can never balloon a queue, large enough that
#: Redis message overhead stays noise. (Answer audio is paced in 20 ms
#: frames by the pipeline, so it never reaches even this.)
AUDIO_CHUNK_BYTES = 16 * 1024
#: Raw JSON bytes per chunk envelope; base64 inflates by 4/3, so the
#: encoded envelope stays well under :data:`MAX_JSON_BYTES`.
JSON_CHUNK_RAW_BYTES = 32 * 1024
#: Reassembly bounds: a transcript with blocks is kilobytes, not
#: megabytes. Past these the chunk set is refused with a log line.
MAX_JSON_CHUNKS = 64
MAX_REASSEMBLED_JSON_BYTES = MAX_JSON_CHUNKS * JSON_CHUNK_RAW_BYTES
#: Chunk sets held at once per receiver; a set abandoned mid-flight
#: (publisher died) is evicted oldest-first past this, and by age.
MAX_PENDING_CHUNK_SETS = 4
CHUNK_SET_TTL_SECONDS = 30.0
CHUNK_TYPE = "__json_chunk__"
#: Socket bound on the voice Redis client. A half-dead connection
#: (Redis frozen, no RST) must fail a publish/get/set in bounded time
#: instead of hanging it forever — a hung publish holds the relay's
#: shielded close, the unit's admission lock, or the single call slot.
#: Above the unit's 15 s out-channel heartbeat, so a healthy quiet
#: call is never cut by it; idle pub/sub reads that do raise
#: ``TimeoutError`` are resubscribed by their listeners, not fatal.
VOICE_REDIS_SOCKET_TIMEOUT_SECONDS = 30.0


def new_generation() -> str:
    """One incarnation's name: creation time first, random suffix after.

    The fixed-width nanosecond prefix makes generations orderable — a
    takeover is only ever by a strictly newer incarnation, so a delayed
    duplicate announcement from a superseded relay cannot take the
    session back. The random suffix keeps two relays that open in the
    same nanosecond (or on skewed clocks) from colliding.
    """
    return f"{time.time_ns():020d}-{uuid.uuid4().hex}"


def valid_generation(value: object) -> bool:
    """Shape check for a generation off the bus; anything else is dropped."""
    if not isinstance(value, str):
        return False
    stamp, sep, suffix = value.partition("-")
    return (
        sep == "-"
        and len(stamp) == 20
        and stamp.isdigit()
        and len(suffix) == 32
        and all(char in "0123456789abcdef" for char in suffix)
    )


def generation_is_newer(candidate: str, incumbent: str) -> bool:
    """True when ``candidate`` was minted after ``incumbent``.

    Compares the creation stamps only; equal stamps are not a takeover
    (the incumbent keeps the session and the duplicate is refused).
    """
    if not (valid_generation(candidate) and valid_generation(incumbent)):
        return False
    return candidate[:20] > incumbent[:20]


def in_channel(session_id: object, generation: str) -> str:
    return f"voice:pipecat:in:{session_id}:{generation}"


def out_channel(session_id: object, generation: str) -> str:
    return f"voice:pipecat:out:{session_id}:{generation}"


def claim_key(session_id: object) -> str:
    return f"voice:pipecat:claim:{session_id}"


#: How long a finished marker outlives its generation. Long enough for
#: a delayed duplicate announcement (or a duplicate parked in the claim
#: loop) to meet it; short enough that markers never accumulate.
#: Writers: the unit (atomically with its ``ended``) and the relay
#: itself when it closes its own generation — one TTL, one format.
FINISHED_MARKER_TTL_SECONDS = 300


def finished_key(generation: str) -> str:
    """Redis marker that this incarnation already ran and finished.

    The unit remembers finished generations in-process, but a delayed
    duplicate announcement can land on a DIFFERENT workers process that
    never saw the call; this key (short TTL) is what stops it from
    resurrecting a dead incarnation there. The relay also writes it
    when it closes: the relay is the authority on its own generation,
    and its ``close`` frame rides pub/sub with no replay, so the mark
    is the only trace a duplicate acquiring after the close can see.
    """
    return f"voice:pipecat:finished:{generation}"


def claim_value(generation: str, owner_token: str) -> str:
    """What the claim lock holds: whose incarnation, which owner."""
    return f"{generation}:{owner_token}"


def parse_claim_value(raw: object) -> tuple[str, str] | None:
    """(generation, owner_token) from a claim value, or None if foreign.

    Redis may hand back bytes (binary client) or text; a value that is
    not a generation plus a token was not written by this protocol and
    is treated as an incumbent nobody may take over from blindly.
    """
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(raw, str):
        return None
    generation, sep, owner_token = raw.partition(":")
    if sep != ":" or not valid_generation(generation) or not owner_token:
        return None
    return generation, owner_token


def encode_audio(pcm: bytes) -> bytes:
    """One audio message. Oversize raises — split with the plural form.

    Raising at the sender is the point: the old behaviour published the
    whole buffer and the receiver silently dropped it over the cap, so
    a long Sawtak sentence simply never reached the caller.
    """
    if len(pcm) > MAX_AUDIO_BYTES:
        raise ValueError(
            f"audio message of {len(pcm)} bytes exceeds the {MAX_AUDIO_BYTES}-byte "
            "cap; split it with encode_audio_messages"
        )
    return _AUDIO + pcm


def encode_audio_messages(pcm: bytes, *, chunk_bytes: int = AUDIO_CHUNK_BYTES) -> list[bytes]:
    """PCM as bounded audio messages, in order, none over the cap."""
    if not pcm:
        return []
    chunk = max(2, min(chunk_bytes, MAX_AUDIO_BYTES))
    chunk -= chunk % 2  # never split a 16-bit sample across messages
    return [encode_audio(pcm[start : start + chunk]) for start in range(0, len(pcm), chunk)]


def encode_json(payload: dict[str, Any]) -> bytes:
    """One JSON message. Oversize raises — chunk with the plural form."""
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError(
            f"JSON payload of {len(raw)} bytes exceeds the {MAX_JSON_BYTES}-byte "
            "cap; chunk it with encode_json_messages"
        )
    return _JSON + raw


def encode_json_messages(payload: dict[str, Any]) -> list[bytes]:
    """A JSON payload as one message, or bounded chunk envelopes.

    A long transcript frame (answer text plus render blocks) is the
    payload that used to vanish: published whole, dropped whole at the
    receiver's cap, no log anywhere. Chunked, it arrives intact; the
    receiver's :class:`JsonReassembler` hands back the original dict.
    """
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) <= MAX_JSON_BYTES:
        return [_JSON + raw]
    if len(raw) > MAX_REASSEMBLED_JSON_BYTES:
        raise ValueError(
            f"JSON payload of {len(raw)} bytes exceeds the "
            f"{MAX_REASSEMBLED_JSON_BYTES}-byte reassembly cap"
        )
    chunk_id = uuid.uuid4().hex
    pieces = [
        raw[start : start + JSON_CHUNK_RAW_BYTES]
        for start in range(0, len(raw), JSON_CHUNK_RAW_BYTES)
    ]
    return [
        encode_json(
            {
                "type": CHUNK_TYPE,
                "chunk_id": chunk_id,
                "index": index,
                "count": len(pieces),
                "data": base64.b64encode(piece).decode("ascii"),
            }
        )
        for index, piece in enumerate(pieces)
    ]


class JsonReassembler:
    """Rebuilds chunked JSON payloads; passes plain payloads through.

    One per receiving channel. ``feed`` returns the payload dict when it
    is complete, or None while chunks are still arriving (or when a
    chunk set is malformed/oversize — logged, never silent).
    """

    def __init__(self) -> None:
        self._pending: dict[str, dict[str, Any]] = {}

    def feed(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        if payload.get("type") != CHUNK_TYPE:
            return payload
        chunk_id = payload.get("chunk_id")
        index = payload.get("index")
        count = payload.get("count")
        data = payload.get("data")
        if (
            not isinstance(chunk_id, str)
            or not chunk_id
            or len(chunk_id) > 64
            or not isinstance(index, int)
            or not isinstance(count, int)
            or not isinstance(data, str)
            or count < 1
            or count > MAX_JSON_CHUNKS
            or index < 0
            or index >= count
        ):
            logger.warning(
                "voice.pipecat_json_chunk_malformed chunk_id=%s index=%s count=%s",
                chunk_id,
                index,
                count,
            )
            return None
        try:
            piece = base64.b64decode(data.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError):
            logger.warning("voice.pipecat_json_chunk_bad_base64 chunk_id=%s", chunk_id)
            self._pending.pop(chunk_id, None)
            return None
        if len(piece) > JSON_CHUNK_RAW_BYTES:
            logger.warning(
                "voice.pipecat_json_chunk_oversize chunk_id=%s bytes=%s cap=%s",
                chunk_id,
                len(piece),
                JSON_CHUNK_RAW_BYTES,
            )
            self._pending.pop(chunk_id, None)
            return None
        self._evict_stale()
        entry = self._pending.get(chunk_id)
        if entry is None:
            if len(self._pending) >= MAX_PENDING_CHUNK_SETS:
                oldest = min(self._pending, key=lambda key: self._pending[key]["at"])
                logger.warning(
                    "voice.pipecat_json_chunk_set_evicted chunk_id=%s held=%s",
                    oldest,
                    len(self._pending[oldest]["parts"]),
                )
                del self._pending[oldest]
            entry = {"count": count, "parts": {}, "at": time.monotonic(), "bytes": 0}
            self._pending[chunk_id] = entry
        if entry["count"] != count:
            logger.warning("voice.pipecat_json_chunk_count_changed chunk_id=%s", chunk_id)
            self._pending.pop(chunk_id, None)
            return None
        if index not in entry["parts"]:
            entry["parts"][index] = piece
            entry["bytes"] += len(piece)
            if entry["bytes"] > MAX_REASSEMBLED_JSON_BYTES:
                logger.warning(
                    "voice.pipecat_json_reassembly_oversize chunk_id=%s bytes=%s cap=%s",
                    chunk_id,
                    entry["bytes"],
                    MAX_REASSEMBLED_JSON_BYTES,
                )
                self._pending.pop(chunk_id, None)
                return None
        if len(entry["parts"]) < count:
            return None
        raw = b"".join(entry["parts"][i] for i in range(count))
        self._pending.pop(chunk_id, None)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            logger.warning("voice.pipecat_json_reassembly_unparsable chunk_id=%s", chunk_id)
            return None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("type"), str):
            logger.warning("voice.pipecat_json_reassembly_bad_shape chunk_id=%s", chunk_id)
            return None
        return parsed

    def _evict_stale(self) -> None:
        now = time.monotonic()
        stale = [
            chunk_id
            for chunk_id, entry in self._pending.items()
            if now - entry["at"] > CHUNK_SET_TTL_SECONDS
        ]
        for chunk_id in stale:
            logger.warning(
                "voice.pipecat_json_chunk_set_expired chunk_id=%s held=%s of %s",
                chunk_id,
                len(self._pending[chunk_id]["parts"]),
                self._pending[chunk_id]["count"],
            )
            del self._pending[chunk_id]


def decode_message(raw: object) -> tuple[str, Any] | None:
    """One pub/sub message as ``("audio", bytes)`` / ``("json", dict)``.

    Returns None for anything malformed — a bad frame on a shared bus is
    dropped, never raised into a live call.
    """
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return None
    prefix, payload = bytes(raw[:1]), bytes(raw[1:])
    if prefix == _AUDIO:
        if not payload:
            return None
        if len(payload) > MAX_AUDIO_BYTES:
            # Senders split; an oversize message here is a foreign
            # publisher or a bug, and the drop is named in the log.
            logger.warning(
                "voice.pipecat_audio_message_oversize bytes=%s cap=%s",
                len(payload),
                MAX_AUDIO_BYTES,
            )
            return None
        return ("audio", payload)
    if prefix == _JSON:
        if len(payload) > MAX_JSON_BYTES:
            logger.warning(
                "voice.pipecat_json_message_oversize bytes=%s cap=%s",
                len(payload),
                MAX_JSON_BYTES,
            )
            return None
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("type"), str):
            return None
        return ("json", parsed)
    return None


#: The workers unit's presence key: written only by a unit constructed
#: under ``VOICE_RUNTIME=pipecat`` in workers, refreshed while it listens,
#: TTL-bounded so a dead unit's presence expires instead of lying. This is
#: what lets the API readiness probe prove the flag is on BOTH services
#: instead of discovering the workers half at the first call's timeout.
UNIT_PRESENCE_KEY = "voice:pipecat:unit:presence"
UNIT_PRESENCE_TTL_SECONDS = 45
UNIT_PRESENCE_REFRESH_SECONDS = 15.0

#: Bounds for the shop carrier config on the announcement: it is composed
#: server-side, but the bus is shared, so the receiver re-validates shape
#: and size instead of trusting the publisher.
_VOICE_CONFIG_KEYS = ("dialect", "language", "shop_name", "greeting")
_VOICE_CONFIG_MAX_CHARS = {"dialect": 32, "language": 16, "shop_name": 80, "greeting": 300}


def sanitise_voice_config(raw: object) -> dict[str, str]:
    """The shop carrier config from an announcement, or {} when unusable.

    Only the four known string fields survive, each length-capped and
    single-line. Anything else — a foreign publisher, a future field this
    unit does not know — is dropped, never interpreted.
    """
    if not isinstance(raw, dict):
        return {}
    config: dict[str, str] = {}
    for key in _VOICE_CONFIG_KEYS:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            config[key] = " ".join(value.split())[: _VOICE_CONFIG_MAX_CHARS[key]]
    return config


def session_start_payload(
    *,
    session_id: object,
    tenant_id: object,
    user_id: object,
    generation: str,
    voice_config: dict | None = None,
) -> dict:
    """The announcement the API publishes; ids and carrier config, never credentials.

    The workers unit re-resolves the caller through the same tenant
    context builder every request uses, so this payload proves nothing
    by itself — it names whose permissions to re-check. The generation
    names this incarnation of the session; repeat announcements of the
    same call carry the same generation, a reconnect carries a newer
    one. ``voice_config`` is the shop's carrier config (dialect, shop
    name, composed greeting — see ``voice_profile.pipecat_call_config``);
    the personality block never rides the bus because the brain composes
    it in the workers process itself.
    """
    payload = {
        "type": "session_start",
        "session_id": str(session_id),
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "generation": generation,
    }
    config = sanitise_voice_config(voice_config)
    if config:
        payload["voice_config"] = config
    return payload


def parse_session_start_voice_config(payload: object) -> dict[str, str]:
    """The sanitised carrier config from an announcement ({} when absent)."""
    if not isinstance(payload, dict):
        return {}
    return sanitise_voice_config(payload.get("voice_config"))


def parse_session_start(
    payload: object,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str] | None:
    """(session, tenant, user, generation) from an announcement, or None.

    An announcement without a well-formed generation is refused: there
    is no incarnation to scope channels or the claim to, and guessing
    one would re-open the stale-frame hole generations exist to close.
    """
    if not isinstance(payload, dict) or payload.get("type") != "session_start":
        return None
    generation = payload.get("generation")
    if not valid_generation(generation):
        return None
    try:
        return (
            uuid.UUID(str(payload["session_id"])),
            uuid.UUID(str(payload["tenant_id"])),
            uuid.UUID(str(payload["user_id"])),
            generation,
        )
    except (KeyError, TypeError, ValueError):
        return None


async def close_pubsub(pubsub, channel: str) -> None:
    """Unsubscribe and ALWAYS close, releasing the pooled connection.

    The two steps are independently suppressed: ``aclose`` is what
    returns the connection to the client's pool, so a failing
    unsubscribe (the bus is exactly what just broke) must never skip
    it. The announcement loop resubscribes after every failure and
    each call/relay owns a subscription, so one stranded connection
    per cycle would accumulate in the long-lived client's pool until
    the pool bound left the unit/relay deaf even after Redis
    recovered — only a process restart would clear it.
    """
    try:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe(channel)
    finally:
        with contextlib.suppress(Exception):
            await pubsub.aclose()


def make_voice_redis():
    """A binary-safe Redis client for the audio relay.

    The shared client decodes responses as text, which would corrupt (or
    refuse) PCM bytes. Same URL, same instance — only the decoding
    differs. Commands carry a socket timeout (the shared client's
    rule, ``app.core.redis``): the health check cannot interrupt a
    publish already stuck on a half-dead connection, and an unbounded
    publish hangs the relay's close, the unit's admission lock and
    the call slot with it. No retry-on-timeout: a retried publish
    would duplicate audio/control frames — a timed-out command fails
    visibly and its caller already names that failure.
    """
    from redis.asyncio import from_url

    from app.core.config import get_settings

    return from_url(
        get_settings().redis_url,
        decode_responses=False,
        socket_timeout=VOICE_REDIS_SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=10.0,
        health_check_interval=15,
    )
