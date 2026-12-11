"""Voice latency root: streamed tool calls, pooled transport, snapshot.

Measured production shape (2026-12-11): tools 150-466ms, first model
round 5-10s, first useful speech >=5.2s. These tests pin the three
root changes: a complete tool call is handed over mid-stream (its read
starts while the model still writes), provider connections are pooled
instead of a fresh TLS handshake per round, and the bounded snapshot
is permission-gated measured facts, never a canned answer.
"""

from __future__ import annotations

import json
import time
import uuid

import httpx
import pytest

from app.modules.ai.providers import AIProvider, _pooled_client


def _tool_sse() -> bytes:
    chunks = [
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "c1",
                                "function": {"name": "si_inventory", "arguments": '{"view":'},
                            }
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"low_stock"}'}}]}}
            ]
        },
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 1,
                                "id": "c2",
                                "function": {
                                    "name": "si_sales_metrics",
                                    "arguments": '{"view":"value","days":1}',
                                },
                            }
                        ]
                    }
                }
            ]
        },
        {
            "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "prompt_tokens_details": {"cached_tokens": 80},
            },
        },
    ]
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


@pytest.mark.asyncio
async def test_complete_tool_call_handed_over_mid_stream(monkeypatch) -> None:
    events: list[tuple[str, float]] = []
    began = time.perf_counter()

    class SlowChunks(httpx.AsyncByteStream):
        async def __aiter__(self):
            import asyncio

            for line in _tool_sse().split(b"\n\n"):
                if not line.strip():
                    continue
                await asyncio.sleep(0.05)
                events.append(("chunk", time.perf_counter() - began))
                yield line + b"\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is True
        assert payload["tools"], "tool round must stream WITH its tools"
        assert payload["parallel_tool_calls"] is True
        return httpx.Response(200, content=SlowChunks())

    handed: list[tuple[str, dict, float]] = []

    async def on_tool_call(call) -> None:
        handed.append((call.name, call.arguments, time.perf_counter() - began))
        events.append((f"call:{call.name}", time.perf_counter() - began))

    import app.modules.ai.providers as providers

    monkeypatch.setattr(providers, "assert_provider_base_url", lambda url: url)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await AIProvider().chat_stream(
            base_url="https://gateway.example.com/v1",
            api_key="k",
            model="strong",
            messages=[{"role": "user", "content": "المخزون والمبيعات؟"}],
            tools=[{"type": "function", "function": {"name": "si_inventory"}}],
            on_tool_call=on_tool_call,
            _client=client,
        )

    total = time.perf_counter() - began
    assert [h[0] for h in handed] == ["si_inventory", "si_sales_metrics"]
    assert handed[0][1] == {"view": "low_stock"}
    # First call handed over BEFORE the stream finished: its read can
    # run while the model writes the second call.
    assert handed[0][2] < total - 0.05
    assert [c.name for c in result.tool_calls] == ["si_inventory", "si_sales_metrics"]
    assert result.first_tool_call_ms is not None
    assert result.cached_tokens == 80


@pytest.mark.asyncio
async def test_provider_client_is_pooled_per_loop(monkeypatch) -> None:
    for name in (
        "ALL_PROXY",
        "all_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    assert _pooled_client() is _pooled_client()


@pytest.mark.asyncio
async def test_snapshot_is_permission_gated_measured_facts(monkeypatch) -> None:
    from app.modules.ai.agents.sales_intelligence import snapshot as snap
    from app.modules.ai.agents.sales_intelligence import tools as si_tools

    async def fake_metrics(session, tenant_id, names, **kw):
        return {"summary": {"net_sales": 450, "orders_count": 2}, "facts": []}

    async def fake_stock(session, tenant_id, **kw):
        return {"summary": {"low_stock": 8}, "facts": []}

    async def fake_status(session, tenant_id, **kw):
        return {"summary": {"sources": []}}

    monkeypatch.setattr(si_tools, "_several_metrics", fake_metrics)
    monkeypatch.setattr(si_tools, "_si_stock_status", fake_stock)
    monkeypatch.setattr(si_tools, "_si_data_status", fake_status)

    # No finance/inventory permission: money and stock blocks absent.
    built = await snap.build_snapshot(object(), uuid.uuid4(), actor_permissions={"analytics:read"})
    assert built is not None
    text, numbers = built
    assert "net_sales" not in text
    assert "low_stock" not in text

    built = await snap.build_snapshot(
        object(),
        uuid.uuid4(),
        actor_permissions={"finance:read", "inventory:read"},
    )
    assert built is not None
    text, numbers = built
    assert "450" in numbers and "8" in numbers
    assert "as_of" in text
    assert len(text) <= snap.MAX_SNAPSHOT_CHARS
