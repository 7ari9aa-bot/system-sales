"""The wire between the API's audio socket and the Pipecat unit in workers.

Workers have no public ingress, so the browser keeps its existing door:
PCM over the API websocket (``/voice/sessions/{id}/stream``, ticket
authenticated exactly as before). When ``VOICE_RUNTIME=pipecat`` the API
relays frames to the workers process over Redis pub/sub and the Pipecat
pipeline lives there — concurrency 1, memory-gated, beside the pools it
must never starve. When the unit moves to its own service (Northflank
upgrade), only this transport changes; the pipeline does not.

Channels (one call each, so a frame can never land in another shop's
call):

* ``voice:pipecat:sessions`` — session-start announcements (JSON).
* ``voice:pipecat:in:{session_id}`` — API -> workers: caller PCM and
  control (interrupt, visual context, close).
* ``voice:pipecat:out:{session_id}`` — workers -> API: answer PCM,
  transcript frames, ready/ended.
* ``voice:pipecat:claim:{session_id}`` — a short-lived lock key: exactly
  one workers process owns a call even if the service is scaled later.

Every message is one prefix byte plus a payload: ``A`` + raw PCM16 mono
24 kHz (the rate the browser already sends and plays), or ``J`` + a JSON
object with a ``type``. Redis pub/sub is fire-and-forget, so the API
waits for the unit's ``ready`` before forwarding audio (buffering a
bounded head of the caller's first words) and the unit subscribes to the
in-channel BEFORE it says ready — no frame is published into a channel
nobody is listening to yet.
"""

from __future__ import annotations

import json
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


def in_channel(session_id: object) -> str:
    return f"voice:pipecat:in:{session_id}"


def out_channel(session_id: object) -> str:
    return f"voice:pipecat:out:{session_id}"


def claim_key(session_id: object) -> str:
    return f"voice:pipecat:claim:{session_id}"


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


def session_start_payload(*, session_id: object, tenant_id: object, user_id: object) -> dict:
    """The announcement the API publishes; ids only, never credentials.

    The workers unit re-resolves the caller through the same tenant
    context builder every request uses, so this payload proves nothing
    by itself — it names whose permissions to re-check.
    """
    return {
        "type": "session_start",
        "session_id": str(session_id),
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
    }


def parse_session_start(payload: object) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID] | None:
    """(session, tenant, user) UUIDs from an announcement, or None."""
    if not isinstance(payload, dict) or payload.get("type") != "session_start":
        return None
    try:
        return (
            uuid.UUID(str(payload["session_id"])),
            uuid.UUID(str(payload["tenant_id"])),
            uuid.UUID(str(payload["user_id"])),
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
