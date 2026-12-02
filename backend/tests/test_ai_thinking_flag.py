"""The private reasoning pass is switched off where the answer is only being written out.

Measured against the production gateway (alibaba/qwen3.8-omni-flash, Vercel AI Gateway) WITH the
tools offered, which is the real shape of the call: 162 output tokens and 3.8s with reasoning,
68 tokens and 2.1s with ``reasoning.effort=none``. ``enable_thinking`` is not the working switch —
it is silently ignored once tools are in the request, so the first attempt changed nothing in
production — and switching reasoning off while tools are offered makes the model skip the tools
altogether. That is why the switch is only used on the rounds where no tools are offered.

Two things must hold, and each has its own test below: the field actually reaches the request, and
a provider that refuses it by name still answers instead of failing the whole turn.
"""

from __future__ import annotations

import httpx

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
            disable_reasoning=True,
            _client=client,
        )

    assert seen[0]["reasoning"] == {"effort": "none"}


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

    assert "reasoning" not in seen[0]


async def test_a_provider_that_refuses_the_field_still_answers():
    """A 400 that names reasoning drops the field and retries, instead of failing the turn."""
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content)
        payloads.append(payload)
        if "reasoning" in payload:
            return httpx.Response(
                400,
                json={"error": {"message": "Unrecognized request argument: reasoning"}},
            )
        return httpx.Response(200, json=_body("رد عادي"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIProvider().chat(
            base_url=BASE_URL,
            api_key="k",
            model="alibaba/qwen3.8-omni-flash",
            messages=[{"role": "user", "content": "hi"}],
            disable_reasoning=True,
            _client=client,
        )

    assert result.content == "رد عادي"
    assert "reasoning" in payloads[0]
    assert "reasoning" not in payloads[1]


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
                disable_reasoning=True,
                _client=client,
            )
        except Exception:
            pass

    assert calls["n"] == 1


def test_the_answer_round_is_the_only_one_that_drops_reasoning():
    """Guard on the wiring, because the runner itself needs a database to drive.

    The rule is narrow and easy to undo by accident: reasoning goes off exactly where the tools
    are withdrawn. Turning it off on a tool-offering round makes the model answer with no data;
    leaving it on in the answer round is the wait the owner feels. A real runner test needs a
    seeded database, so this guard pins the call sites instead, and the live measurement on
    production is what proves the effect.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app/modules/ai/runtime.py").read_text("utf-8")
    assert "disable_reasoning=final_step," in src
    assert src.count("disable_reasoning=True,") == 2, "the two answer-only calls carry it"
    # no tool-offering call may switch reasoning off
    for line_no, line in enumerate(src.splitlines(), 1):
        if "disable_reasoning=" in line and "final_step" not in line and "True" not in line:
            raise AssertionError(f"unexpected reasoning switch at runtime.py:{line_no}")
