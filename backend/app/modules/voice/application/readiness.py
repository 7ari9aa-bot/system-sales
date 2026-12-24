"""Voice readiness: one checklist proving the whole path, before a call tries.

A Pipecat call needs the flag on BOTH services (API relay + workers unit),
Sawtak and Deepgram configured in workers, Redis carrying the relay, and a
frontend origin the browser may actually connect from. Each missing piece
used to surface as the same 20-second ready timeout on a live call. This
builder turns them into named checks an operator (or the settings screen)
can read without opening a paid session. Booleans and refusal names only —
never a key, never a secret value.
"""

from __future__ import annotations

import json


def parse_unit_presence(raw: object) -> dict | None:
    """The workers unit's presence payload, or None when absent/unusable."""
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8", "replace")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _cors_explicit(settings) -> bool:
    origins = [
        origin.strip()
        for origin in str(getattr(settings, "cors_origins", "") or "").split(",")
        if origin.strip()
    ]
    return bool(origins) and "*" not in origins


def build_voice_readiness(
    settings,
    *,
    unit_presence: dict | None,
    redis_reachable: bool,
) -> dict:
    """The checklist for the runtime this process is configured for."""
    from app.modules.voice.runtime.selector import VoiceRuntime, resolve_voice_runtime

    try:
        runtime = resolve_voice_runtime(settings)
        runtime_error = None
    except Exception as exc:  # noqa: BLE001 - the refusal IS the check result
        runtime = None
        runtime_error = str(exc)

    checks: dict[str, dict] = {}

    def check(name: str, ok: bool, detail: str) -> None:
        checks[name] = {"ok": bool(ok), "detail": detail}

    check(
        "api_runtime",
        runtime is not None and runtime is not VoiceRuntime.OFF,
        runtime_error or f"VOICE_RUNTIME={runtime.value if runtime else 'unknown'} on the API",
    )
    check(
        "kill_switch",
        not getattr(settings, "ai_kill_switch", False),
        "AI_KILL_SWITCH engaged" if getattr(settings, "ai_kill_switch", False) else "not engaged",
    )
    check(
        "redis",
        redis_reachable,
        "relay bus reachable" if redis_reachable else "relay bus unreachable from the API",
    )
    check(
        "frontend_origin",
        _cors_explicit(settings),
        "CORS_ORIGINS lists explicit origins"
        if _cors_explicit(settings)
        else "CORS_ORIGINS is unset or '*' — set the frontend origin explicitly",
    )

    if runtime is VoiceRuntime.PIPECAT:
        refusals = []
        if unit_presence is not None:
            raw_refusals = unit_presence.get("config_refusals")
            if isinstance(raw_refusals, list):
                refusals = [str(item) for item in raw_refusals]
        check(
            "workers_unit",
            unit_presence is not None,
            "workers unit present (VOICE_RUNTIME=pipecat there too)"
            if unit_presence is not None
            else "no workers unit presence — VOICE_RUNTIME=pipecat must be set on workers too",
        )
        check(
            "workers_config",
            unit_presence is not None and not refusals,
            "; ".join(refusals) if refusals else "Sawtak + Deepgram configured in workers",
        )
    elif runtime is VoiceRuntime.GPT_LIVE:
        check(
            "gateway_key",
            bool(str(getattr(settings, "gpt_live_api_key", "") or "").strip()),
            "gateway key set"
            if str(getattr(settings, "gpt_live_api_key", "") or "").strip()
            else "GPT_LIVE_API_KEY is not set",
        )

    ready = all(item["ok"] for item in checks.values())
    return {
        "ready": ready,
        "runtime": runtime.value if runtime else None,
        "checks": checks,
    }
