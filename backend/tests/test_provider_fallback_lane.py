"""A rate-limited lane hands the SAME request to a second key, once.

Production fact this pins: the gateway's ceiling is per key and per model (5 requests/minute),
and one assistant answer costs 1-3 calls, so the fourth question inside a minute had no answer at
all — waiting cannot create capacity. The fix is the one the gateway vendors ship (Vercel AI
Gateway model fallbacks, LiteLLM router fallbacks): retry the identical request on a second
credential. These tests hold that behaviour and, just as important, that nothing changes when no
second lane is configured.
"""

from __future__ import annotations

import httpx
import pytest

from app.core.errors import ExternalProviderError
from app.modules.ai import providers
from app.modules.ai.providers import AIProvider

BASE_URL = "https://api.test/v1"
RATE_LIMITED = httpx.Response(
    429,
    headers={"retry-after": "120", "x-ratelimit-limit-requests": "5"},
    json={"error": {"message": "Rate limit exceeded"}},
)


def _ok(content="pong"):
    return httpx.Response(
        200,
        json={
            "model": "gpt-test",
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 4},
        },
    )


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    providers.forget_key_windows()
    monkeypatch.delenv("AI_GATEWAY_FALLBACK_KEY", raising=False)
    monkeypatch.delenv("AI_MODEL_FALLBACK", raising=False)
    yield
    providers.forget_key_windows()


async def test_a_closed_primary_lane_answers_on_the_second_lane(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_FALLBACK_KEY", "second-key")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        return (
            RATE_LIMITED
            if request.headers["authorization"] == "Bearer primary"
            else _ok("من المسار التاني")
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIProvider().chat(
            base_url=BASE_URL,
            api_key="primary",
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )

    assert result.content == "من المسار التاني"
    assert seen == ["Bearer primary", "Bearer second-key"]


async def test_the_second_lane_may_carry_its_own_model(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_FALLBACK_KEY", "second-key")
    monkeypatch.setenv("AI_MODEL_FALLBACK", "other-model")
    models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json

        models.append(_json.loads(request.content)["model"])
        return RATE_LIMITED if request.headers["authorization"] == "Bearer primary" else _ok()

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIProvider().chat(
            base_url=BASE_URL,
            api_key="primary",
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )

    assert models == ["gpt-test", "other-model"]


async def test_without_a_second_lane_the_call_still_fails_fast(monkeypatch):
    """No lane configured: the old behaviour must stay, including a clear error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return RATE_LIMITED

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError) as caught:
            await AIProvider().chat(
                base_url=BASE_URL,
                api_key="primary",
                model="gpt-test",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )

    assert "429" in str(caught.value)  # the provider's own refusal, never a silent success


async def test_a_second_lane_equal_to_the_primary_is_ignored(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_FALLBACK_KEY", "primary")
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return RATE_LIMITED

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError):
            await AIProvider().chat(
                base_url=BASE_URL,
                api_key="primary",
                model="gpt-test",
                messages=[{"role": "user", "content": "hi"}],
                _client=client,
            )

    assert calls == 1


async def test_a_short_wait_still_prefers_the_second_lane(monkeypatch):
    """A lane that answers now beats a queue ticket, even when the reset is only a few seconds.

    Production shape: the third question waited 44.5s for the primary window and the fourth failed
    outright. With an open lane the question must be answered on it immediately instead.
    """
    monkeypatch.setenv("AI_GATEWAY_FALLBACK_KEY", "second-key")
    short_reset = httpx.Response(429, headers={"retry-after": "5"})
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        return (
            short_reset
            if request.headers["authorization"] == "Bearer primary"
            else _ok("من المسار التاني")
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        started = __import__("time").monotonic()
        result = await AIProvider().chat(
            base_url=BASE_URL,
            api_key="primary",
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )
        elapsed = __import__("time").monotonic() - started

    assert result.content == "من المسار التاني"
    assert elapsed < 2  # it did not sit out the 5-second reset
    assert seen == ["Bearer primary", "Bearer second-key"]
