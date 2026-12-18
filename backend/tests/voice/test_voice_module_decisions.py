"""Every voice module has a recorded decision: it is on the live path, or it is dead and named.

The audit's finding was not that some voice modules are unwired - it was that nobody could tell
which ones, because a module with zero callers looks exactly like a module with callers until you
go looking. ``tests/test_no_dead_modules.py`` proves reachability from the composition roots; this
file is the other half: it makes the *decision* explicit for each voice module, so that

* a module on the live path is named here with what runs it, and
* a module that is not has an entry in KNOWN_DEAD_MODULES with a reason, and
* a new voice module cannot land without either - adding a file under app/modules/voice fails this
  test until someone says what it is.

The parallel brain the audit found (merchant_intelligence, TurnOrchestrator, recovery, LiveKit SIP,
the voice metric registry) is kept, not deleted - it is written and tested ahead of its caller - but
it is now impossible to mistake it for the running assistant.
"""

from __future__ import annotations

import pathlib

import pytest

from tests.test_no_dead_modules import BACKEND_ROOT, KNOWN_DEAD_MODULES

VOICE_DIR = BACKEND_ROOT / "app" / "modules" / "voice"

#: What runs each module that IS on the live path. One line, naming the caller.
LIVE: dict[str, str] = {
    "app.modules.voice.routers.sessions": "the HTTP surface: create, interrupt, close, stream",
    "app.modules.voice.routers.visual": (
        "visual-first picture decks: customer-photo cards + owner photo upload, "
        "registered in main beside the sessions router"
    ),
    "app.modules.voice.application.session_manager": "session state machine, moved by the router",
    "app.modules.voice.application.session_thread": "thread/turn bookkeeping for a call",
    "app.modules.voice.application.transcript_sync": (
        "writes voice_turns rows and messages per turn"
    ),
    "app.modules.voice.application.live_loop": "the live turn loop inside the websocket stream",
    "app.modules.voice.application.browser_call": "browser call lifecycle and the turn runner",
    "app.modules.voice.application.prefetch": (
        "speculative context snapshot warmed by browser_call on partial transcripts, "
        "consumed by its turn runner"
    ),
    "app.modules.voice.application.control_registry": (
        "routes HTTP control commands to the live call"
    ),
    "app.modules.voice.application.session_events": "emits session events to the outbox",
    "app.modules.voice.application.limits": (
        "the ceilings on live calls per shop and on opens per caller"
    ),
    "app.modules.voice.application.call_health": (
        "reads why calls closed, summed per tenant, for the platform call-failure monitor"
    ),
    "app.modules.voice.application.session_reaper": (
        "closes calls that never reached audio, swept by the scheduler worker"
    ),
    "app.modules.voice.application.assistant_turn": "one assistant turn over the voice transport",
    "app.modules.voice.application.visual_context": (
        "the card on the owner's screen, resolved into turn facts by assistant_turn"
    ),
    "app.modules.voice.application.client_delegation": "client-side tool delegation from the loop",
    "app.modules.voice.application.transport": "transport abstraction used by the stream",
    "app.modules.voice.application.voice_profile": "shop persona -> provider session config",
    "app.modules.voice.runtime.selector": (
        "VOICE_RUNTIME resolution: off by default, gpt_live reversible, pipecat on workers"
    ),
    "app.modules.voice.runtime.pipecat_protocol": (
        "Redis relay wire between the API socket and the workers Pipecat unit"
    ),
    "app.modules.voice.application.pipecat_relay": (
        "API half of a Pipecat call, same interface as LiveCallLoop"
    ),
    "app.modules.voice.runtime.gpt_live": "the GPT-Live realtime provider",
    "app.modules.voice.runtime.gpt_live_transport": "provider websocket transport",
    "app.modules.voice.runtime.livekit": "livekit room plumbing for the browser",
    "app.modules.voice.runtime.stream_ticket": "stream tickets the browser presents",
    "app.modules.voice.infrastructure.sql_store": "voice session persistence",
    "app.modules.voice.infrastructure.stream_grants": "grants for a stream ticket",
    "app.modules.voice.security.capabilities": "channel capabilities and the VOICE_TOOLS table",
    "app.modules.voice.security.data_egress": (
        "what may leave as audio; enforced by GptLiveConfig (runtime/gpt_live.py) on every session"
    ),
    "app.modules.voice.domain.models": "session and turn models",
    "app.modules.voice.domain.states": "session states and the legal moves between them",
    "app.modules.voice.domain.personas": "persona defaults for a shop",
}

#: The parallel brain the audit named, and what each was built for. All are in KNOWN_DEAD_MODULES:
#: recorded with a reason, never deleted, dropped from that registry when a caller lands.
DEFERRED: dict[str, str] = {
    "app.modules.voice.application.merchant_intelligence": (
        "MerchantIntelligenceGateway: reader protocols over analytics/ops/knowledge/activity. Its "
        "metric names now map onto the live analytics registry (analytics_metric / "
        "NO_LIVE_EQUIVALENT in domain.metrics), so wiring it cannot reintroduce a second "
        "vocabulary."
    ),
    "app.modules.voice.application.turn_orchestrator": (
        "TurnOrchestrator: a second turn engine beside live_loop.run_voice_turn. Deferred until "
        "one of them wins; the live one is live_loop."
    ),
    "app.modules.voice.runtime.recovery": (
        "SessionRecovery: reconnect strategy. Deferred; the live path keeps the session via "
        "control_registry re-registration instead."
    ),
    "app.modules.voice.runtime.livekit_sip": (
        "SIP inbound planning: no SIP trunk is configured for this product yet."
    ),
    "app.modules.voice.domain.metrics": (
        "The voice metric registry, written ahead of its caller; its vocabulary is now pinned to "
        "the live analytics registry by tests/voice/test_voice_metric_vocabulary.py."
    ),
    "app.modules.voice.application.customer_context": "caller context assembly, unwired",
    "app.modules.voice.application.hardening": "abuse/limit hardening, unwired",
    "app.modules.voice.application.inbound_calls": "inbound call intake, no inbound number yet",
    "app.modules.voice.application.omnichannel": "channel fan-out, unwired",
    "app.modules.voice.runtime.providers": "provider registry, unwired",
    "app.modules.voice.domain.calls": "call aggregate, unused by the live session model",
    "app.modules.voice.domain.channels": "channel types, superseded by security.capabilities",
    "app.modules.voice.domain.contracts": "transport contracts, unwired",
    "app.modules.voice.domain.recording": "recording rules, no recorder yet",
    "app.modules.voice.domain.resilience": "resilience policy, unwired",
    "app.modules.voice.domain.routing": "call routing, unwired",
    "app.modules.voice.security.channel_identity": "channel identity resolution, unwired",
    "app.modules.voice.security.identity_verification": "caller verification, unwired",
}


def _module_files() -> list[str]:
    return sorted(
        str(path.relative_to(BACKEND_ROOT).with_suffix("")).replace("/", ".")
        for path in VOICE_DIR.rglob("*.py")
        if path.name != "__init__.py"
    )


def test_every_voice_module_has_a_recorded_decision() -> None:
    undecided = [
        module for module in _module_files() if module not in LIVE and module not in DEFERRED
    ]

    assert not undecided, (
        "voice modules with no recorded decision - say what runs it (LIVE) or record it as dead "
        "in KNOWN_DEAD_MODULES and explain it here (DEFERRED): " + ", ".join(undecided)
    )


def test_a_deferred_module_is_recorded_as_dead() -> None:
    """The decision and the reachability guard must agree, or one of them is lying."""
    unrecorded = [module for module in DEFERRED if module not in KNOWN_DEAD_MODULES]

    assert not unrecorded, "declared deferred but not in KNOWN_DEAD_MODULES: " + ", ".join(
        unrecorded
    )


def test_a_live_module_is_not_recorded_as_dead() -> None:
    stale = [module for module in LIVE if module in KNOWN_DEAD_MODULES]

    assert not stale, (
        "on the live path but still recorded as dead - drop the KNOWN_DEAD_MODULES entry: "
        + ", ".join(stale)
    )


def test_the_audits_parallel_brain_is_still_accounted_for() -> None:
    """The five the audit named by hand, pinned so a rename cannot quietly lose one."""
    named = {
        "app.modules.voice.application.merchant_intelligence",
        "app.modules.voice.application.turn_orchestrator",
        "app.modules.voice.runtime.recovery",
        "app.modules.voice.runtime.livekit_sip",
        "app.modules.voice.domain.metrics",
    }

    missing = named - set(DEFERRED)
    assert not missing, f"the audit's parallel brain is unaccounted for: {missing}"


def test_the_voice_tool_table_is_on_the_live_path() -> None:
    """VOICE_TOOLS is not dead: the capability check reads it, so it is not in the deferred set."""
    from app.modules.voice.security.capabilities import VOICE_TOOLS

    assert VOICE_TOOLS, "the voice tool table is empty"
    assert "app.modules.voice.security.capabilities" in LIVE
    assert "app.modules.voice.security.capabilities" not in KNOWN_DEAD_MODULES


@pytest.mark.parametrize("module", sorted(LIVE))
def test_a_live_decision_is_actually_reachable(module: str) -> None:
    """A module declared live here must not be in the dead registry - the reachability guard
    (tests/test_no_dead_modules.py) proves the rest."""
    assert module not in KNOWN_DEAD_MODULES


def test_the_voice_tree_is_not_empty() -> None:
    """Guards against the scan silently matching nothing after a move."""
    assert len(_module_files()) > 30
    assert VOICE_DIR.is_dir()
    assert pathlib.Path(BACKEND_ROOT / "app" / "modules" / "voice").exists()
