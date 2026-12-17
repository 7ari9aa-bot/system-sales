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
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

SESSIONS_CHANNEL = "voice:pipecat:sessions"

#: PCM16 mono at this rate in both directions — the browser's existing
#: contract (frontend resamples mic input to 24 kHz and plays 24 kHz).
PCM_RATE = 24000

_AUDIO = b"A"
_JSON = b"J"

#: A control/announcement payload is small JSON; anything bigger is a bug
#: or an attack on the channel, and is dropped rather than parsed.
MAX_JSON_BYTES = 64 * 1024
#: One audio message is a browser frame (tens of ms); a megabyte of "PCM"
#: in one message is not a frame.
MAX_AUDIO_BYTES = 256 * 1024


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
    return _AUDIO + pcm


def encode_json(payload: dict[str, Any]) -> bytes:
    return _JSON + json.dumps(payload, ensure_ascii=False).encode("utf-8")


def decode_message(raw: object) -> tuple[str, Any] | None:
    """One pub/sub message as ``("audio", bytes)`` / ``("json", dict)``.

    Returns None for anything malformed — a bad frame on a shared bus is
    dropped, never raised into a live call.
    """
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return None
    prefix, payload = bytes(raw[:1]), bytes(raw[1:])
    if prefix == _AUDIO:
        if not payload or len(payload) > MAX_AUDIO_BYTES:
            return None
        return ("audio", payload)
    if prefix == _JSON:
        if len(payload) > MAX_JSON_BYTES:
            return None
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("type"), str):
            return None
        return ("json", parsed)
    return None


def session_start_payload(
    *, session_id: object, tenant_id: object, user_id: object, generation: str
) -> dict:
    """The announcement the API publishes; ids only, never credentials.

    The workers unit re-resolves the caller through the same tenant
    context builder every request uses, so this payload proves nothing
    by itself — it names whose permissions to re-check. The generation
    names this incarnation of the session; repeat announcements of the
    same call carry the same generation, a reconnect carries a newer
    one.
    """
    return {
        "type": "session_start",
        "session_id": str(session_id),
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "generation": generation,
    }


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


def make_voice_redis():
    """A binary-safe Redis client for the audio relay.

    The shared client decodes responses as text, which would corrupt (or
    refuse) PCM bytes. Same URL, same instance — only the decoding
    differs. Pub/sub needs no socket timeout games: the health check
    keeps the connection honest and a dead bus ends the call visibly.
    """
    from redis.asyncio import from_url

    from app.core.config import get_settings

    return from_url(
        get_settings().redis_url,
        decode_responses=False,
        socket_connect_timeout=10.0,
        health_check_interval=15,
    )
