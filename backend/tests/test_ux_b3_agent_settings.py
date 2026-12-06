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


class _OpenAIStubResponse:
    """The provider's own voice/model matrix, as documented in its TTS guide.

    ``tts-1`` speaks 9 voices; ``gpt-4o-mini-tts`` speaks all 13, including
    ``marin`` and ``cedar``. Anything else is refused with a 400.
    """

    TTS1_VOICES = {"alloy", "ash", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer"}
    MINI_TTS_VOICES = TTS1_VOICES | {"ballad", "verse", "marin", "cedar"}

    def __init__(self, status_code: int, content: bytes = b"fake-audio") -> None:
        self.status_code = status_code
        self.content = content
        self.headers = {"content-type": "audio/mpeg"}


def _fake_tts_client(monkeypatch):
    import httpx

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

        async def post(self, url, **kwargs):
            payload = kwargs.get("json") or {}
            model = payload.get("model")
            voice = payload.get("voice")
            allowed = (
                _OpenAIStubResponse.TTS1_VOICES
                if model == "tts-1"
                else _OpenAIStubResponse.MINI_TTS_VOICES
                if model == "gpt-4o-mini-tts"
                else set()
            )
            if voice not in allowed:
                return _OpenAIStubResponse(400, b'{"error": "voice not supported"}')
            return _OpenAIStubResponse(200)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)


async def test_preview_of_the_default_voice_succeeds(monkeypatch):
    """Bug 3, cause 3: previewing ``marin`` must return audio, not unavailable.

    Uses the REAL default TTS model (no override): with the ``tts-1``
    default the provider refuses ``marin`` and the preview raises
    ``StorageUnavailableError`` — the exact "sample unavailable" the UX
    pass saw. With the fixed default the same call returns audio.
    """
    from app.core.config import Settings
    from app.modules.voice.routers import sessions as sessions_router

    settings = Settings(environment="local", ai_api_key_primary="test-key")
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    # The test is about the model/voice matrix, not the URL guard (which has
    # its own tests): the sandbox DNS resolves api.openai.com to a filtered
    # address, so let the configured public URL through untouched.
    monkeypatch.setattr("app.core.net_guard.assert_public_url", lambda url: url)
    _fake_tts_client(monkeypatch)

    audio, media_type = await sessions_router._synthesize_preview("marin")
    assert audio == b"fake-audio"
    assert media_type == "audio/mpeg"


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
    """The configured default model must speak the configured default voice.

    ``marin`` is the default voice everywhere (settings, catalog, call
    fallback); a default TTS model that refuses it makes every default
    preview fail.
    """
    from app.core.config import Settings
    from app.modules.voice.application.voice_profile import DEFAULT_VOICE_ID

    settings = Settings(environment="local")
    assert settings.ai_tts_model == "gpt-4o-mini-tts"
    assert DEFAULT_VOICE_ID in _OpenAIStubResponse.MINI_TTS_VOICES
