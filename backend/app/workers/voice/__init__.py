"""Pipecat live voice as a logical unit inside ``system-workers``.

Flag-gated (``VOICE_RUNTIME=pipecat``; default ``off`` = this package is
never imported by the workers entrypoint and Pipecat itself is never
imported anywhere), concurrency 1, cgroup memory-gated, Silero VAD +
RNNoise on the way in, the same assistant turn as chat in the middle,
Sawtak Arabi TTS on the way out. Audio arrives and leaves over Redis
pub/sub relayed by the API's existing websocket — workers have no
public ingress. See ``service.py`` for the resource contract and
``docs/PIPECAT_VOICE_WORKERS.md`` for operations.
"""

from app.workers.voice.service import PipecatVoiceService, VoiceUnitUnavailable

__all__ = ["PipecatVoiceService", "VoiceUnitUnavailable"]
