"""The private reasoning pass is switched off for the model that spends its wait in it.

Measured against the production gateway (alibaba/qwen3.8-omni-flash, Vercel AI Gateway): the
same one-line answer cost 126 output tokens and 4.1s with thinking, and 56 tokens and 1.8s with
``enable_thinking: false``. The chat timing report showed a real turn writing 1,733 output tokens
in 29.2s for a three-sentence answer, so the owner waits on tokens he never sees.

Two things must hold, and each has its own test below: the flag actually reaches the request, and
a provider that refuses the field by name still answers instead of failing the whole turn.
"""

from __future__ import annotations

import httpx

from app.modules.ai.gateway import _skips_private_thinking
from app.modules.ai.providers import AIProvider

BASE_URL = "https://api.test/v1"


def _body(content="تمام"):
    return {
        "model": "alibaba/qwen3.8-omni-flash",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4},
    }


async def test_the_flag_reaches_a_qwen3_request():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen.append(json.loads(request.content))
        return httpx.Response(200, json=_body())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIProvider().chat(
            base_url=BASE_URL,
            api_key="k",
            model="alibaba/qwen3.8-omni-flash",
            messages=[{"role": "user", "content": "hi"}],
            disable_thinking=True,
            _client=client,
        )

    assert seen[0]["enable_thinking"] is False


async def test_no_flag_unless_asked():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen.append(json.loads(request.content))
        return httpx.Response(200, json=_body())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await AIProvider().chat(
            base_url=BASE_URL,
            api_key="k",
            model="gpt-test",
            messages=[{"role": "user", "content": "hi"}],
            _client=client,
        )

    assert "enable_thinking" not in seen[0]


async def test_a_provider_that_refuses_the_field_still_answers():
    """A 400 that names enable_thinking drops the flag and retries, instead of failing the turn."""
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content)
        payloads.append(payload)
        if "enable_thinking" in payload:
            return httpx.Response(
                400,
                json={"error": {"message": "Unrecognized request argument: enable_thinking"}},
            )
        return httpx.Response(200, json=_body("رد عادي"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIProvider().chat(
            base_url=BASE_URL,
            api_key="k",
            model="alibaba/qwen3.8-omni-flash",
            messages=[{"role": "user", "content": "hi"}],
            disable_thinking=True,
            _client=client,
        )

    assert result.content == "رد عادي"
    assert "enable_thinking" in payloads[0]
    assert "enable_thinking" not in payloads[1]


async def test_a_400_about_something_else_is_not_retried():
    """Only the thinking field is retried away; a real bad request still surfaces."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": {"message": "messages is required"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        try:
            await AIProvider().chat(
                base_url=BASE_URL,
                api_key="k",
                model="alibaba/qwen3.8-omni-flash",
                messages=[{"role": "user", "content": "hi"}],
                disable_thinking=True,
                _client=client,
            )
        except Exception:
            pass

    assert calls["n"] == 1


def test_only_the_qwen3_family_is_switched():
    assert _skips_private_thinking("alibaba/qwen3.8-omni-flash") is True
    assert _skips_private_thinking("Qwen3-Max") is True
    assert _skips_private_thinking("gpt-4.1") is False
    assert _skips_private_thinking(None) is False
