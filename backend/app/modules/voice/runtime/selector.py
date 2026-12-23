"""Which live-voice runtime may open a call: one env var, fail closed.

HAMED's direction (2026-12-16): Pipecat with Silero VAD and
Sawtak Arabi TTS replaces GPT-Live as the voice runtime, running on the
workers for trial. The GPT-Live code is NOT deleted — it is disabled,
and ``VOICE_RUNTIME=gpt_live`` brings it back exactly as it was. The
default is ``off``: no runtime opens a call until an operator chooses
one in the environment, and the Pipecat stack is never imported while
it is off. Deploying this code WITHOUT setting ``VOICE_RUNTIME``
therefore turns live voice off entirely — GPT-Live included, by
HAMED's decision. Whoever deploys it sets ``VOICE_RUNTIME`` explicitly
on BOTH services (``pipecat`` for the new runtime, ``gpt_live`` to
keep the old one) as part of the deploy, never after discovering the
silence.

An unrecognised value is refused, never treated as a fallback: a typo in
Northflank must not quietly resurrect a runtime nobody chose (or bill a
provider nobody approved).
"""

from __future__ import annotations

import enum


class VoiceRuntime(enum.StrEnum):
    OFF = "off"
    GPT_LIVE = "gpt_live"
    PIPECAT = "pipecat"


class VoiceRuntimeUnavailable(Exception):
    """No voice runtime may open this call, and the reason is named.

    Raised for ``off``, for an unrecognised ``VOICE_RUNTIME``, and by the
    Pipecat relay when the workers unit does not answer. The stream
    route turns it into a refused socket (1011) exactly like an
    unconfigured GPT-Live gateway — never a silent, listening call.
    """


def resolve_voice_runtime(settings=None) -> VoiceRuntime:
    """The runtime the environment chose, or a refusal naming the value."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    raw = str(getattr(settings, "voice_runtime", "off") or "off").strip().lower()
    try:
        return VoiceRuntime(raw)
    except ValueError:
        raise VoiceRuntimeUnavailable(
            f"VOICE_RUNTIME={raw!r} is not one of off|gpt_live|pipecat; voice is refused"
        ) from None


def require_voice_runtime(settings=None) -> VoiceRuntime:
    """Resolve, and refuse ``off`` — for doors that open a paid call.

    The v1 AI kill switch (AI_KILL_SWITCH) refuses here too: it is the
    operator emergency stop for every LIVE AI surface, and a live voice
    call is the most expensive one. It used to stop gateway chat/embed
    calls only, so flipping it mid-incident left GPT-Live/Pipecat calls
    opening and billing. Every door that can open a call (stream ticket,
    browser call builder, voice preview) already passes through here.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    if getattr(settings, "ai_kill_switch", False):
        raise VoiceRuntimeUnavailable(
            "AI service is stopped by the operator kill switch (AI_KILL_SWITCH)"
        )
    runtime = resolve_voice_runtime(settings)
    if runtime is VoiceRuntime.OFF:
        raise VoiceRuntimeUnavailable(
            "voice runtime is off (set VOICE_RUNTIME=pipecat or gpt_live to enable voice)"
        )
    return runtime
