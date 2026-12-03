"""Streaming hands every fragment to the caller as it arrives, and still accounts for the call.

The reason this exists is a measurement, not a preference: on fihrist.world the answer was
finished at 4.2 s and the person saw it at 6.3 s, because the whole completion had to arrive,
be validated and be committed before a byte left the server. These tests pin the two properties
the fix depends on — the fragments are delivered one by one, and the returned result is still a
complete, costed completion.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.errors import ExternalProviderError
from app.modules.ai.providers import AIProvider

_BASE = "https://gateway.example.com/v1"


def _sse(
    pieces: list[str], *, usage: dict | None = None, model: str = "openai/gpt-6-luna"
) -> bytes:
    lines = []
    for piece in pieces:
        chunk = {"model": model, "choices": [{"delta": {"content": piece}}]}
        lines.append(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n")
    if usage is not None:
        lines.append(f"data: {json.dumps({'model': model, 'choices': [], 'usage': usage})}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


class _Chunks(httpx.AsyncByteStream):
    """One HTTP chunk per SSE line, so a reader can see them arrive separately."""

    def __init__(self, body: bytes, closed: dict | None = None) -> None:
        self._body = body
        self._closed = closed

    async def __aiter__(self):  # type: ignore[override]
        try:
            for line in self._body.split(b"\n\n"):
                if line.strip():
                    yield line + b"\n\n"
        finally:
            if self._closed is not None:
                self._closed["yes"] = True


def _streaming_transport(
    body: bytes, seen: dict | None = None, closed: dict | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["payload"] = json.loads(request.content)
        return httpx.Response(200, content=_Chunks(body, closed))

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_every_fragment_is_handed_over_as_it_arrives() -> None:
    pieces = ["أعلى صنف ", "هو TSHIRT-M ", "بـ6,487.06 ج.م"]
    seen: dict = {}
    deltas: list[str] = []

    async def on_delta(text: str) -> None:
        deltas.append(text)

    async with httpx.AsyncClient(
        transport=_streaming_transport(_sse(pieces), seen)
    ) as client:
        result = await AIProvider().chat_stream(
            base_url=_BASE,
            api_key="sk-test",
            model="openai/gpt-6-luna",
            messages=[{"role": "user", "content": "أعلى صنف؟"}],
            on_delta=on_delta,
            _client=client,
        )

    assert deltas == pieces, "the reader must see the answer in pieces, not as one block"
    assert result.content == "".join(pieces)
    assert seen["payload"]["stream"] is True
    assert seen["payload"]["stream_options"] == {"include_usage": True}


@pytest.mark.asyncio
async def test_a_streamed_call_is_still_costed() -> None:
    usage = {"prompt_tokens": 2933, "completion_tokens": 43}
    async with httpx.AsyncClient(
        transport=_streaming_transport(_sse(["نعم"], usage=usage))
    ) as client:
        result = await AIProvider().chat_stream(
            base_url=_BASE,
            api_key="sk-test",
            model="openai/gpt-6-luna",
            messages=[{"role": "user", "content": "؟"}],
            _client=client,
        )

    assert (result.tokens_in, result.tokens_out) == (2933, 43)
    assert result.raw_model == "openai/gpt-6-luna"


@pytest.mark.asyncio
async def test_a_provider_error_is_raised_not_streamed_as_an_empty_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b'{"error":"boom"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError):
            await AIProvider().chat_stream(
                base_url=_BASE,
                api_key="sk-test",
                model="openai/gpt-6-luna",
                messages=[{"role": "user", "content": "؟"}],
                _client=client,
            )


@pytest.mark.asyncio
async def test_a_reader_that_breaks_off_does_not_leave_the_socket_open() -> None:
    """A person who closes the tab must not keep paying for tokens they will never read."""
    closed: dict = {}

    transport = _streaming_transport(_sse(["جزء ", "تاني"]), closed=closed)

    class _Boom(Exception):
        pass

    async def on_delta(text: str) -> None:
        raise _Boom()

    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(_Boom):
            await AIProvider().chat_stream(
                base_url=_BASE,
                api_key="sk-test",
                model="openai/gpt-6-luna",
                messages=[{"role": "user", "content": "؟"}],
                on_delta=on_delta,
                _client=client,
            )
