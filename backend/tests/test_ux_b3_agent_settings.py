"""UX pass 2026-12-06, bug 3 — agent settings cannot save.

Failing-first proofs for the three server-side causes, all reproduced against
the unfixed code:

1. ``GET /ai/agents`` serialises through ``AgentOut``, which omits the
   agent-config fields (``voice_id`` / ``personality`` / ``voice_settings`` /
   ``autonomy`` / ``memory_auto_save`` / ``handoff_rules`` / ``channels``) even
   though the columns exist (migrations fe2026120513/fe2026120514) and the
   PATCH accepts them. The settings page probes exactly those keys
   (``supportsAgentConfig``), so it concludes the server cannot save and
   disables every save button.
2. The page's save-verification re-reads ``GET /ai/agents/{agent_id}`` — a
   route that does not exist (only ``/prompt`` does), so the re-read 404s and
   the save is reported unstored even when the PATCH persisted.
3. Voice previews synthesise through the TTS endpoint with the configured
   model, whose default is ``tts-1`` — and ``tts-1`` speaks only 9 voices.
   ``marin`` (the default voice, and the one the UX pass tapped) is refused
   with a 400, so the preview is reported unavailable. OpenAI's own TTS
   guide: ``gpt-4o-mini-tts`` speaks all 13 ``/audio/speech`` voices
   including ``marin`` and ``cedar``; ``tts-1``/``tts-1-hd`` speak only
   alloy, ash, coral, echo, fable, onyx, nova, sage, shimmer.

4. Saved is not live until published (settings audit 2026-12-06, §5.4/G7):
   the runtime executes the PUBLISHED version, and the settings page had no
   Publish control at all. The chain test below pins PATCH -> publish ->
   live version; the button itself is frontend (PublishBar).
"""

from __future__ import annotations

from fastapi import Response

from app.modules.ai.models import Agent


def _agent_row(tenant_id, **overrides):
    values = {
        "tenant_id": tenant_id,
        "kind": "sales_intelligence",
        "name": "Sales Intelligence Agent",
        "personality": {"tone_preset": "friendly", "warmth": "more"},
        "voice_id": "marin",
        "voice_settings": {"speed": "slow", "auto_play": False},
        "autonomy": {"refund": "confirm"},
        "memory_auto_save": True,
        "handoff_rules": "سلّم للمشرف لما العميل يطلب استرجاع",
        "channels": ["whatsapp"],
    }
    values.update(overrides)
    return Agent(**values)


async def test_list_agents_carries_the_config_fields(db, tenant_ctx):
    """Bug 3, cause 1: the list rows must carry what the page saves.

    ``system_prompt``/``persona_prompt`` stay off the list on purpose (the
    list is tenant-readable by every member; the prompts are the tenant's
    business secret and live behind the settings:read detail route).
    """
    from app.modules.ai.routers.agents import list_agents

    agent = _agent_row(tenant_ctx.tenant_id)
    db.add(agent)
    await db.flush()

    rows = await list_agents(tenant_ctx)
    assert len(rows) == 1
    row = rows[0].model_dump()
    assert row["voice_id"] == "marin"
    assert row["personality"] == {"tone_preset": "friendly", "warmth": "more"}
    assert row["voice_settings"] == {"speed": "slow", "auto_play": False}
    assert row["autonomy"] == {"refund": "confirm"}
    assert row["memory_auto_save"] is True
    assert row["handoff_rules"] == "سلّم للمشرف لما العميل يطلب استرجاع"
    assert row["channels"] == ["whatsapp"]
    assert "system_prompt" not in row
    assert "persona_prompt" not in row


async def test_patch_then_relist_round_trip(db, tenant_ctx):
    """Bug 3, cause 1 end to end: save -> reload -> the values persist.

    The PATCH already accepts the fields; the list is what drops them, so a
    save that "worked" reads back as if nothing was stored.
    """
    from app.modules.ai.routers.agents import list_agents, update_agent
    from app.modules.ai.schemas import AgentUpdateRequest

    agent = _agent_row(tenant_ctx.tenant_id, voice_id="pearl", personality={})
    db.add(agent)
    await db.flush()
    version = agent.version

    updated = await update_agent(
        agent.id,
        AgentUpdateRequest(
            voice_id="quartz",
            personality={"tone_preset": "professional", "warmth": "less"},
            voice_settings={"speed": "fast"},
        ),
        tenant_ctx,
        Response(),
        if_match=f'"{version}"',
    )
    assert updated.voice_id == "quartz"

    rows = await list_agents(tenant_ctx)
    assert len(rows) == 1
    row = rows[0].model_dump()
    assert row["voice_id"] == "quartz"
    assert row["personality"] == {"tone_preset": "professional", "warmth": "less"}
    assert row["voice_settings"] == {"speed": "fast"}


def test_single_agent_detail_route_is_registered():
    """Bug 3, cause 2: GET /ai/agents/{agent_id} must exist.

    The settings page re-reads the agent it just PATCHed through this route
    to verify the save; without it the re-read 404s and every save is
    reported unstored. Checked on the agents router itself (the router
    main mounts under /api/v1/ai): building the whole app's OpenAPI schema
    here costs minutes, and the regenerated lock (745 ops, --check OK)
    already proves the route is in the served schema.
    """
    from app.modules.ai.routers.agents import router as agents_router

    paths = {
        (route.path, method)
        for route in agents_router.routes
        for method in getattr(route, "methods", set())
    }
    # The router carries its own /ai prefix (main mounts it under /api/v1).
    assert ("/ai/agents/{agent_id}", "GET") in paths


async def test_get_single_agent_returns_the_detail_contract(db, tenant_ctx):
    """Bug 3, cause 2: the detail route returns the full row, prompts included."""
    from app.modules.ai.routers.agents import get_agent

    agent = _agent_row(tenant_ctx.tenant_id, system_prompt="Be helpful.")
    db.add(agent)
    await db.flush()

    detail = await get_agent(agent.id, tenant_ctx, Response())
    assert detail.id == agent.id
    assert detail.voice_id == "marin"
    assert detail.personality == {"tone_preset": "friendly", "warmth": "more"}
    assert detail.system_prompt == "Be helpful."
    assert detail.version == agent.version


async def test_preview_of_the_default_voice_succeeds(monkeypatch):
    """Bug 3, cause 3 (round 3): previewing ``marin`` must return audio, not
    unavailable.

    ``marin`` is not a ``tts-1`` voice: it previews through the live
    gateway, not ``/audio/speech``. The V1 version of this test routed it
    through TTS with ``gpt-4o-mini-tts`` — a model the gateway does not
    carry — so it passed against a stub while production 400d every tap.
    Here the preview opens a speaking live session and returns the WAV.
    """
    import base64

    from app.modules.voice.routers import sessions as sessions_router
    from app.modules.voice.runtime.gpt_live import GptLiveConfig, GptLiveProvider

    class _SpeakingTransport:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.closed = False
            self._events = [
                {"type": "session.started", "session": {"id": "b3-preview"}},
                {
                    "type": "session.output_audio.delta",
                    "delta": base64.b64encode(b"\x01\x02\x03\x04").decode(),
                },
                {"type": "session.output_transcript.done"},
            ]

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

        async def recv_event(self) -> dict:
            return self._events.pop(0)

        async def close(self) -> None:
            self.closed = True

    transport = _SpeakingTransport()
    config = GptLiveConfig(api_key="fake-key", model="openai/gpt-live-1.1", voice="marin")
    provider = GptLiveProvider(config, lambda _config: transport)
    monkeypatch.setattr(sessions_router, "_preview_provider", lambda: provider)
    from app.core.config import get_settings

    # Previews are the GPT-Live catalog: they open only under that runtime.
    monkeypatch.setattr(get_settings(), "voice_runtime", "gpt_live", raising=False)

    audio, media_type = await sessions_router._synthesize_preview("marin")
    assert media_type == "audio/wav"
    assert audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"
    assert audio[44:] == b"\x01\x02\x03\x04"
    assert transport.sent[0]["session"]["audio"]["output"]["voice"] == "marin"
    assert transport.closed is True


async def test_publish_snapshots_the_saved_settings(db, tenant_ctx):
    """Saved is not live until published: the publish route snapshots the
    PATCHed row, so the version the runtime will serve carries the new
    voice and personality — not the pre-edit ones.

    Regression cover for the page's new Publish button (the route itself
    predates this fix, so this passes on base too; it pins the chain the
    button relies on: PATCH -> publish -> live version).
    """
    from types import SimpleNamespace

    from app.modules.ai.routers.agents import publish_agent_version, update_agent
    from app.modules.ai.schemas import AgentUpdateRequest

    agent = _agent_row(tenant_ctx.tenant_id, voice_id="pearl", personality={})
    db.add(agent)
    await db.flush()

    await update_agent(
        agent.id,
        AgentUpdateRequest(
            voice_id="quartz",
            personality={"tone_preset": "professional"},
        ),
        tenant_ctx,
        Response(),
        if_match=None,
    )

    # The route reads ctx.user_id (the publisher); the fixture ctx carries
    # the user object instead, so hand the route the shape it reads.
    ctx = SimpleNamespace(session=db, tenant_id=tenant_ctx.tenant_id, user_id=tenant_ctx.user.id)
    version = await publish_agent_version(agent.id, ctx)
    assert version.agent_id == agent.id
    assert version.voice_id == "quartz"
    assert version.personality == {"tone_preset": "professional"}
    assert version.status == "published"


def test_default_tts_model_speaks_the_default_voice():
    """The default voice must have a working preview path.

    ``marin`` is the default voice everywhere (settings, catalog, call
    fallback) — but it is NOT a ``tts-1`` voice, so it previews through
    the live gateway, not ``/audio/speech``. The V1 version of this test
    asserted the default TTS model speaks ``marin`` (via
    ``gpt-4o-mini-tts``) — a model the gateway does not carry, so the
    assertion passed while production failed every tap. The contract now:
    the default TTS model is the gateway-listed ``tts-1``, and the default
    voice is routed to the Realtime preview path.
    """
    from app.core.config import Settings
    from app.modules.voice.application.voice_profile import DEFAULT_VOICE_ID
    from app.modules.voice.routers.sessions import _TTS_VOICES

    settings = Settings(environment="local")
    assert settings.ai_tts_model == "tts-1"
    assert DEFAULT_VOICE_ID == "marin"
    assert DEFAULT_VOICE_ID not in _TTS_VOICES
