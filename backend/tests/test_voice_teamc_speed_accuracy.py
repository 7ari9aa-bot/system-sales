"""Team C: voice/chat speed + accuracy defects, fake provider only.

These pin mechanism, not live speed: no audible proof on HAMED's device
is claimed here. Incident seeds ride as shapes: white 17 / beige 18 /
total 35, low stock 8 complete, net 450 with its period, a supplier with
no assumed period, and first useful audio from a streamed part.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid

from app.modules.voice.application.client_delegation import (
    ClientDelegationService,
    _partial_frame,
)
from app.modules.voice.application.live_loop import LiveCallLoop


class _Provider:
    def __init__(self, events=None):
        self.events = list(events or [])
        self.frames: list[tuple[str, str]] = []

    async def create_session(self, config):
        return "prov_1"

    async def stream_audio(self, session_id, pcm):
        pass

    async def next_event(self, session_id):
        return self.events.pop(0)

    async def close_session(self, session_id):
        pass

    async def append_thinking(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("thinking", content))
        return "e"

    async def append_commentary(self, session_id, *, delegation_id, content, event_id=None):
        self.frames.append(("commentary", content))
        return "e"


def _created(delegation_id="item_1"):
    return {
        "type": "session.delegation.created",
        "delegation": {"id": delegation_id, "target": "client"},
    }


def test_partial_carries_capability_and_limitations():
    """Net 450 must arrive labelled net with its period; a supplier total
    must arrive with its all-time limitation, or the voice model guesses
    the metric and invents a period out loud."""
    kind, content = _partial_frame(
        {
            "name": "si_sales_metrics",
            "status": "ok",
            "result": {
                "capability": "get_metric:net_sales",
                "status": "ok",
                "summary": {
                    "value": "450",
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-12",
                },
                "limitations": [],
            },
        }
    )
    assert kind == "commentary"
    assert "get_metric:net_sales" in content and "450" in content
    assert "2026-12-01" in content

    kind, content = _partial_frame(
        {
            "name": "si_finance",
            "status": "ok",
            "result": {
                "capability": "suppliers_summary",
                "status": "ok",
                "summary": {"totals": {"owed": "5000"}},
                "limitations": ["purchases and owed are all-time, not limited to a period"],
            },
        }
    )
    assert kind == "commentary"
    assert "suppliers_summary" in content and "all-time" in content


async def test_first_partial_ms_is_first_spoken_not_first_thinking():
    provider = _Provider()

    async def runner(transcript, key, *, on_partial=None):
        # An error part first (thinking, unheard), then the useful part.
        await on_partial({"name": "si_x", "status": "error", "result": {"x": 1}})
        await asyncio.sleep(0.05)
        await on_partial(
            {"name": "si_inventory", "status": "ok", "result": {"summary": {"available": 17}}}
        )
        return "الأبيض 17"

    service = ClientDelegationService(provider, runner)
    outcome = await service.on_event("s", _created(), transcript="الأبيض كام؟")
    assert outcome == "answered"
    assert service.last_timing["first_partial_ms"] >= 50
    assert service.last_timing["spoken_partials"] == 1


async def test_partial_send_failure_never_costs_the_answer():
    class DeadPartial(_Provider):
        async def append_commentary(self, session_id, *, delegation_id, content, event_id=None):
            if "جزء من الإجابة" in content:
                raise RuntimeError("socket gone")
            return await super().append_commentary(
                session_id, delegation_id=delegation_id, content=content
            )

    provider = DeadPartial()

    async def runner(transcript, key, *, on_partial=None):
        # No runtime guard here: the sink itself must absorb the failure.
        await on_partial(
            {"name": "si_inventory", "status": "ok", "result": {"summary": {"available": 17}}}
        )
        return "الأبيض 17"

    service = ClientDelegationService(provider, runner)
    outcome = await service.on_event("s", _created(), transcript="الأبيض كام؟")
    assert outcome == "answered"
    assert "17" in provider.frames[-1][1]


async def test_first_audio_stamped_mid_turn_from_streamed_part():
    """Audio from a partial lands while the turn still runs; the timing
    must record THAT byte, not the final part's."""
    delta = {
        "type": "session.output_audio.delta",
        "delta": base64.b64encode(b"\x01\x02" * 4).decode(),
    }
    provider = _Provider([_created(), delta, delta])
    release = asyncio.Event()

    async def runner(transcript, key, *, on_partial=None):
        await on_partial(
            {"name": "si_inventory", "status": "ok", "result": {"summary": {"available": 17}}}
        )
        await release.wait()
        return "الأبيض 17 والبيج 18، الإجمالي 35"

    delegations = ClientDelegationService(provider, runner)
    loop = LiveCallLoop(
        provider,
        delegations,
        audio_sink=lambda pcm: None,
        transcript_provider=lambda: "الأبيض والبيج كام؟",
    )
    await loop.start(voice_session_id="11111111-1111-1111-1111-111111111111", config={})
    assert await loop.pump() == "delegating"
    await asyncio.sleep(0.03)
    assert await loop.pump() == "audio"  # first useful byte, mid-turn
    await asyncio.sleep(0.05)
    release.set()
    await loop.settle()
    timing = loop.last_turn_latency
    assert timing is not None
    assert timing["first_audio_ms"] < timing["speech_end_to_reply_ms"]
    assert timing["speech_end_to_audio_ms"] == timing["first_audio_ms"]
    assert timing["first_partial_ms"] <= timing["first_audio_ms"] + 5


async def test_single_tool_call_handed_over_before_stream_ends(monkeypatch):
    """One tool call, arguments complete mid-stream, then a slow tail:
    the call must be handed over at argument completion, not stream end."""
    import httpx

    import app.modules.ai.providers as providers
    from app.modules.ai.providers import AIProvider

    chunks = [
        {
            "choices": [
                {
                    "delta": {
                        "reasoning": "thinking",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "c1",
                                "function": {
                                    "name": "si_inventory",
                                    "arguments": '{"view":"low_stock"}',
                                },
                            }
                        ],
                    }
                }
            ]
        },
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    began = time.perf_counter()
    handed: list[float] = []

    class SlowTail(httpx.AsyncByteStream):
        async def __aiter__(self):
            lines = body.split("\n\n")
            yield lines[0].encode() + b"\n\n"
            await asyncio.sleep(0.25)
            for line in lines[1:]:
                if line.strip():
                    yield line.encode() + b"\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=SlowTail())

    async def on_tool_call(call) -> None:
        handed.append(time.perf_counter() - began)
        assert call.arguments == {"view": "low_stock"}

    monkeypatch.setattr(providers, "assert_provider_base_url", lambda url: url)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIProvider().chat_stream(
            base_url="https://gateway.example.com/v1",
            api_key="test",
            model="strong",
            messages=[{"role": "user", "content": "المخزون القليل؟"}],
            tools=[{"type": "function", "function": {"name": "si_inventory"}}],
            on_tool_call=on_tool_call,
            _client=client,
        )
    total = time.perf_counter() - began
    assert handed and handed[0] < total - 0.15
    assert result.first_tool_call_ms is not None and result.first_tool_call_ms < 150
    # Reasoning is a first token too.
    assert result.first_token_ms is not None and result.first_token_ms <= result.first_tool_call_ms


async def test_snapshot_never_sliced_and_numbers_all_visible(monkeypatch):
    from app.modules.ai.agents.sales_intelligence import snapshot as snap
    from app.modules.ai.agents.sales_intelligence import tools as si_tools

    async def huge_metrics(session, tenant_id, names, **kw):
        return {
            "summary": {"net_sales": 450, "blob": "x" * 8000},
            "facts": [{"value": 999}],
        }

    async def fake_stock(session, tenant_id, **kw):
        return {
            "summary": {
                "counts": {"low_stock": 8},
                "total_units": {"available": 35},
                "low_stock_by_product": [{"title": "قميص", "variants": [{"available": 2}]}],
                "items": [{"blob": "y" * 4000}],
                "stagnant": [{"blob": "z" * 4000}],
            },
            "facts": [],
            "limitations": ["low_stock_by_product lists EVERY low variant (8)"],
        }

    async def fake_status(session, tenant_id, **kw):
        return {"summary": {"sources": []}}

    monkeypatch.setattr(si_tools, "_several_metrics", huge_metrics)
    monkeypatch.setattr(si_tools, "_si_stock_status", fake_stock)
    monkeypatch.setattr(si_tools, "_si_data_status", fake_status)

    built = await snap.build_snapshot(
        object(), uuid.uuid4(), actor_permissions={"finance:read", "inventory:read"}
    )
    # The sales head alone busts the bound: no snapshot, never sliced JSON
    # with pre-approved numbers the model never saw.
    assert built is None

    async def small_metrics(session, tenant_id, names, **kw):
        return {"summary": {"net_sales": 450, "orders_count": 2}, "facts": []}

    monkeypatch.setattr(si_tools, "_several_metrics", small_metrics)
    built = await snap.build_snapshot(
        object(), uuid.uuid4(), actor_permissions={"finance:read", "inventory:read"}
    )
    assert built is not None
    text, numbers = built
    parsed = json.loads(text)
    assert parsed["stock"]["summary"]["counts"]["low_stock"] == 8
    assert "items" not in parsed["stock"]["summary"]
    assert "450" in numbers and "8" in numbers and "35" in numbers
    assert len(text) <= snap.MAX_SNAPSHOT_CHARS
