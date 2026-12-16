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

import json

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


def test_reasoning_is_dropped_only_on_the_answer_round():
    """Guard on the wiring, because the runner itself needs a seeded database to drive.

    Measured on production (6b82b1f1): switching reasoning off on the first round made the
    model answer a sales question without calling any tool, so the figures gate rejected the
    draft and the owner got the canned «مفيش نتيجة واضحة» reply in 2.6s. The switch therefore
    keys off the one round that offers no tools — ``final_step``, where the schema is
    withdrawn in the same call — and never off a step count or a result already in hand:
    a drill-down round after a result still offers tools, and reasoning off there is the
    same tool-skipping failure one round later. Tool rounds keep the pass at "minimal".
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app/modules/ai/runtime.py").read_text("utf-8")
    # the answer round: tools withdrawn and reasoning dropped in the same call
    assert "tools=None if final_step else tools_schema" in src
    assert "disable_reasoning=final_step," in src
    assert 'reasoning_effort=None if final_step else "minimal",' in src
    # the empty-reply retry keeps the same pairing on whichever shape it retries
    assert "disable_reasoning=tools is None," in src
    assert 'reasoning_effort="minimal" if tools else None,' in src
    assert "_TOOL_MANDATE" not in src, "the unproven mandate line was removed"
    # the two answer-only calls (flattened-findings re-ask, correction) keep it unconditional
    assert src.count("disable_reasoning=True,") == 2


async def test_the_first_look_asks_for_minimal_effort_and_the_answer_round_none():
    """The effort ladder is what keeps the tool round fast without losing the tool call.

    Measured through the production gateway with the tools offered: 3.8s and 162 output tokens
    at the default effort, 1.7s and 90 tokens at "minimal", and at "none" the tool call survives
    in a synthetic prompt but not in the real one, where the model answered with no tool and the
    figures gate threw the draft away. So the first look asks for "minimal", never "none".
    """
    import httpx

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"content": "تم"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    call = {
        "base_url": "https://example.test/v1",
        "api_key": "k",
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "_client": client,
    }
    await AIProvider().chat(**call, reasoning_effort="minimal")
    await AIProvider().chat(**call, disable_reasoning=True, reasoning_effort="minimal")
    assert seen[0]["reasoning"] == {"effort": "minimal"}
    assert seen[1]["reasoning"] == {"effort": "none"}, "disabling wins over a level"
