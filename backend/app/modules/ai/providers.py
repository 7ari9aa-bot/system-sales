"""OpenAI-compatible HTTP providers.

Thin transport layer ONLY: build the request, parse the response, raise
``ExternalProviderError`` on anything unexpected. No tenant, DB or business
logic lives here — that is the gateway's and the runtime's job.

``_client`` is injectable so tests can pass an ``httpx.AsyncClient`` wired to
``httpx.MockTransport``; production code lets the provider own its client.

Egress (S6): every transport validates its ``base_url`` through
:func:`assert_provider_base_url` before the request is built — the URL can
arrive from tenant-supplied ``model_configs``, so a non-public target is
refused here rather than becoming an open proxy.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from app.core.errors import ExternalProviderError, ValidationError
from app.core.log_redaction import redact
from app.core.net_guard import assert_public_url as _net_guard_assert_public_url

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 120.0  # reasoning models with tool schemas can be slow
_VISION_TIMEOUT_SECONDS = 15.0  # the image tool budget (§19) is 8s; transport headroom


def assert_provider_base_url(url: str) -> str:
    """Egress guard for AI provider base URLs (S6) — net_guard, scoped to this file.

    The base_url can arrive from a tenant-supplied ``model_configs`` row, so
    the AI transports are exactly the open-proxy surface ``app.core.net_guard``
    exists for: without this check a tenant could point us at
    ``http://169.254.169.254`` (cloud metadata), ``http://localhost:8000``
    (our own API, past the edge) or any RFC1918 host and have us POST a
    deployment-scoped bearer key plus the prompt to it. Every external call
    this module makes — chat, embeddings, and both vision transports — passes
    through this function BEFORE the request is built.

    The rules are net_guard's own (same function, one source of truth):
    http/https only, no embedded credentials, no localhost/metadata hostname,
    and no literal or resolved private/loopback/link-local address.

    The ONE documented delta: a hostname that does not resolve AT ALL is
    allowed through — there is no address to smuggle a request to, and the
    HTTP connect that follows immediately fails closed on its own. net_guard's
    DNS-fail-closed rule targets webhook URLs that are STORED and resolved
    later at send time; here the connection happens in the next statement, so
    an unresolvable name can never complete the egress.
    """
    if not url or not isinstance(url, str):
        raise ValidationError("provider base_url is required")
    try:
        return _net_guard_assert_public_url(url)
    except ValidationError as exc:
        if "did not resolve" in str(exc):
            return url
        raise


@dataclass(slots=True)
class ToolCallRequest:
    """A function call the model asked for (OpenAI tool_calls entry)."""

    id: str
    name: str
    arguments: dict = field(default_factory=dict)
    thought_signature: str | None = None  # Gemini 3.x: echo back per call


@dataclass(slots=True)
class ChatCompletionResult:
    content: str | None
    tool_calls: list[ToolCallRequest]
    tokens_in: int
    tokens_out: int
    raw_model: str
    # Gemini 3.x: must be echoed back on the assistant tool-call message,
    # otherwise the next turn fails with 400 (missing thought_signature).
    thought_signature: str | None = None
    # What the model thought before answering, when the endpoint returns it. Kept APART from
    # ``content`` so it is never shown as the answer; the owner's assistant shows it on request.
    reasoning: str | None = None
    # Why generation stopped ("stop", "length", "tool_calls", ...). An empty
    # content with finish_reason="length" is a reasoning pass that ate the
    # whole output budget — evidence, not a mystery.
    finish_reason: str | None = None
    #: Listener-side clocks for THIS call, measured at the transport:
    #: first content/tool fragment, and first COMPLETE tool call. The
    #: 5-10s first round was argued about without this split.
    first_token_ms: int | None = None
    first_tool_call_ms: int | None = None
    cached_tokens: int = 0


# Think tags arrive with whitespace and attributes too — ``<think >``,
# ``<think lang="en">``, ``</think >`` — depending on the endpoint's
# template. Matching only the bare ``<think>`` leaked those blocks into
# the answer verbatim. The attribute run may not contain ``>``; a quoted
# ``>`` inside an attribute value would end the tag early, which still
# strips the block (the remainder is inside the block body either way).
_THINK_OPEN_TAG = r"<think(?:ing)?(?:\s[^>]*)?\s*/?>"
_THINK_CLOSE_TAG = r"</think(?:ing)?\s*>"
_THINK_BLOCK = re.compile(_THINK_OPEN_TAG + r".*?" + _THINK_CLOSE_TAG, re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(_THINK_OPEN_TAG, re.IGNORECASE)


def _answer_text(content: object) -> str | None:
    """The text the merchant should read, whichever shape the model replied in.

    The model is a per-shop setting and the platform default changes, so nothing here may
    assume one vendor. OpenAI-compatible endpoints return the content as a string, as a list
    of typed parts, or with the model's thinking inline in <think> tags. Only the answer is
    returned. Thinking is dropped, and a reply that was only thinking (or was cut off inside
    a <think> block) is ``None``, the same as no reply, so the caller's existing "no answer"
    handling applies instead of a half-thought being shown as an answer. Separate reasoning
    fields (``reasoning``, ``reasoning_content``) are never part of the answer; ``_reasoning_text``
    reads them into their own field.
    """
    if content is None:
        return None
    if isinstance(content, list):
        content = "".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type", "text") in ("text", "output_text")
        )
    if not isinstance(content, str):
        return None
    text = _THINK_BLOCK.sub("", content)
    unclosed = _THINK_OPEN.search(text)
    if unclosed is not None:
        # Cut off inside a think block: what precedes it is still the
        # answer the model wrote; only a reply that is ONLY thinking
        # (nothing before the tag) is no answer at all.
        text = text[: unclosed.start()]
    text = text.strip()
    return text or None


_THINK_INNER = re.compile(
    _THINK_OPEN_TAG + r"(.*?)(?:" + _THINK_CLOSE_TAG + r"|$)",
    re.DOTALL | re.IGNORECASE,
)


#: How much of a provider error body survives into logs/alerts. Enough for the
#: actionable sentence ("model not found"), never a payload dump.
_PROVIDER_BODY_LIMIT = 300


def _safe_provider_body(body: str, *, api_key: str = "") -> str:
    """A short, secret-free excerpt of a provider error body, for operators.

    A bare "HTTP 404" sent support hunting: the body says WHY (unknown model,
    wrong endpoint, quota) in one line. The excerpt prefers the structured
    error message when the body is JSON, collapses whitespace, runs the
    shared secret redactor over it, strips the exact key we sent if the
    provider echoed it back, and clips to a few hundred characters. It rides
    in ``details`` (internal, never in the API envelope) and in log/alert
    lines — never in the exception message the merchant can see.
    """
    text = (body or "").strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        candidates = [
            error.get("message") if isinstance(error, dict) else error,
            parsed.get("message"),
            parsed.get("detail"),
        ]
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                text = candidate.strip()
                break
    text = " ".join(text.split())
    if len(api_key) >= 8:
        # Exact-echo strip; a short key would mangle ordinary words that
        # merely contain it ("unknown" with key "k").
        text = text.replace(api_key, "[REDACTED]")
    return redact(text)[:_PROVIDER_BODY_LIMIT]


def _sanitised_provider_error(
    status_code: int, what: str, *, body: str = "", api_key: str = ""
) -> ExternalProviderError:
    """An error the client may see: status + generic text, never the provider body.

    Provider error bodies carry upstream detail (keys, quotas, model names, internal
    messages) that must not reach the merchant's screen or the SSE error frame — the
    raw body used to be interpolated into the ``ExternalProviderError`` message,
    which the error envelope returns verbatim. The status and a redacted body
    excerpt are kept in ``details`` (internal only) so support and ops alerts
    can tell a 404-unknown-model from a 429 without digging through logs.
    """
    details: dict = {"status_code": status_code}
    excerpt = _safe_provider_body(body, api_key=api_key)
    if excerpt:
        details["provider_body"] = excerpt
    return ExternalProviderError(
        f"{what} failed with HTTP {status_code}",
        details=details,
    )


class _StreamingAnswerFilter:
    """Strip model thinking from streamed deltas, the same way ``_answer_text``
    does for a whole reply.

    The non-streamed path never shows thinking; the streamed path used to forward
    ``delta.content`` verbatim, so a thinking model leaked its <think> blocks to the
    client piece by piece. A chunk boundary can split a tag (``<th`` + ``ink>``) or
    leave a ``<think>`` open across chunks, so the filter holds back an unclosed
    block and any trailing partial tag until the next chunk decides it.
    """

    # A trailing fragment that could still become a <think...> / </think...> tag:
    # a prefix of the tag name (any case), or the full name followed by
    # whitespace/attributes whose closing ``>`` has not arrived yet
    # (``<think lang="en"`` split across chunks). Without the second arm
    # that fragment was emitted as answer text before the block opened.
    _PARTIAL_TAG = re.compile(
        r"<(?:/?t(?:h(?:i(?:n(?:k(?:i(?:n(?:g)?)?)?)?)?)?)?"
        r"|/?think(?:ing)?(?:\s[^>]*)?)?$",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        self._buf = ""
        #: The answer emitted so far. ``flush`` returns this plus the tail — the
        #: first version returned only the leftover buffer, so a streamed reply
        #: that filled several chunks came back empty.
        self._answer = ""

    def feed(self, delta: str) -> str:
        """Return the answer text this delta makes safe to emit (possibly empty)."""
        self._buf += delta
        text = _THINK_BLOCK.sub("", self._buf)
        open_at = _THINK_OPEN.search(text)
        if open_at is not None:
            # Thinking is still open: emit only what precedes it, keep the rest.
            emittable, self._buf = text[: open_at.start()], text[open_at.start() :]
        else:
            emittable, self._buf = text, ""
        # Hold back a trailing partial tag; it may complete into a think tag
        # next chunk. The held fragment goes IN FRONT of the think remainder —
        # appending it to the buffer the old way clobbered the unclosed block
        # and its contents leaked as answer on the next chunk.
        match = self._PARTIAL_TAG.search(emittable)
        if match is not None:
            held = emittable[match.start() :]
            emittable = emittable[: match.start()]
            self._buf = held + self._buf
        self._answer += emittable
        return emittable

    def flush(self) -> str:
        """The whole answer, stripped: an unclosed think block is thinking, not answer."""
        tail = _answer_text(self._buf) or ""
        match = self._PARTIAL_TAG.search(tail)
        if match is not None:
            # The stream ended mid-tag: a dangling "<th" is not answer text.
            tail = tail[: match.start()]
        return self._answer + tail


def _reasoning_text(message: dict) -> str | None:
    """The model's thinking for this reply, whichever shape the endpoint used, or None.

    A separate field (``reasoning`` from gateways, ``reasoning_content`` from DashScope and
    DeepSeek, or ``reasoning_details`` parts) or, failing that, <think> blocks inline in the
    content. Only read for display: it never changes the answer.
    """
    for key in ("reasoning", "reasoning_content"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    details = message.get("reasoning_details")
    if isinstance(details, list):
        joined = "".join(
            str(part.get("text") or "") for part in details if isinstance(part, dict)
        ).strip()
        if joined:
            return joined
    content = message.get("content")
    if isinstance(content, str) and _THINK_OPEN.search(content):
        inner = "\n".join(m.strip() for m in _THINK_INNER.findall(content) if m.strip())
        return inner or None
    return None


#: The provider key's request ceiling, learned from the provider itself. The Vercel AI gateway
#: refuses a rate-limited key with 409 and ``x-ratelimit-reset``, while one assistant answer costs
#: 1-3 calls — so a shop asking three questions inside a minute used to lose the third answer
#: after its tools had already run. A retry that waits only for itself still lets the NEXT call
#: walk straight into the same closed window. So the reset the provider states is remembered per
#: key: the rest of the window is waited out once, and every call behind it waits instead of
#: collecting another 409. Nothing is learned in tests or in a healthy window, so a call that is
#: not rate limited never waits.
#: Keyed by (api_key, model): the ceiling is per MODEL, not per key — WaveSpeed's LLM service
#: states 5 LLM requests/min per model on Bronze and 500 on Silver, and the Vercel gateway is
#: per model too. Keying by the key alone made a second model on the same key look closed.
_KEY_WINDOW: dict[tuple[str, str], float] = {}
#: Providers state the reset either bare ("42") or with a unit ("60s"), and a value the parser
#: refuses silently became a 2-second retry against a 60-second window — three attempts, then a
#: failed answer. Read the number, ignore the unit.
_RESET_SECONDS = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)")
#: A hard limit must not hang a reply: past this the call fails fast and says why.
_KEY_WINDOW_MAX_WAIT_SECONDS = 60.0


def _remember_window(api_key: str, model: str, seconds: float) -> None:
    """Record that this key is refused FOR THIS MODEL until ``seconds`` from now."""
    if not api_key or seconds <= 0:
        return
    loop = asyncio.get_running_loop()
    until = loop.time() + seconds
    slot = (api_key, model)
    if until > _KEY_WINDOW.get(slot, 0.0):
        _KEY_WINDOW[slot] = until


def forget_key_windows() -> None:
    """Test hook: drop what the provider told us about every key."""
    _KEY_WINDOW.clear()


async def _wait_for_open_window(api_key: str, model: str) -> bool:
    """Wait out a window the provider already told us about. False if it is too long."""
    slot = (api_key, model)
    until = _KEY_WINDOW.get(slot)
    if not until:
        return True
    loop = asyncio.get_running_loop()
    remaining = until - loop.time()
    if remaining <= 0:
        _KEY_WINDOW.pop(slot, None)
        return True
    if remaining > _KEY_WINDOW_MAX_WAIT_SECONDS:
        return False
    await asyncio.sleep(remaining)
    _KEY_WINDOW.pop(slot, None)
    return True


def _fallback_lane(primary_key: str, primary_model: str) -> tuple[str, str | None] | None:
    """A second key (and optionally model) with its OWN provider window, from the deployment env.

    The provider's ceiling is per key and per model, so waiting can never create capacity: a
    burst of questions in one minute needs a second lane. This is the same shape the gateway
    vendors ship — Vercel AI Gateway model fallbacks and LiteLLM's router fallbacks both retry
    the identical request on another credential/model when the first is rate limited. Absent, or
    identical to the primary, means no lane and the previous behaviour is unchanged.
    """
    import os

    key = (os.environ.get("AI_GATEWAY_FALLBACK_KEY") or "").strip() or primary_key
    model = (os.environ.get("AI_MODEL_FALLBACK") or "").strip() or None
    # A lane needs a DIFFERENT window from the primary's: either another credential, or another
    # model on the same credential (the ceiling is per model, so a second model is real capacity).
    if not key:
        return None
    if key == primary_key and (not model or model == primary_model):
        return None
    return key, model


def _rate_limit_wait(response: httpx.Response, *, cap: float = 60.0) -> float | None:
    """How long to wait before retrying a rate-limited call, or None if the wait is too long.

    The provider states its own reset. Honouring a SHORT reset turns a lost answer into a real
    one; honouring a long one would park the owner in front of a spinner with nothing to show, so
    a reset beyond ``cap`` is refused and the call fails fast instead of waiting pointlessly.
    """
    for header in ("retry-after", "x-ratelimit-reset"):
        raw = response.headers.get(header)
        if not raw:
            continue
        try:
            seconds = float(_RESET_SECONDS.search(raw.strip()).group(1))
        except (AttributeError, ValueError):
            continue
        if seconds > cap:
            return None
        if seconds > 0:
            return seconds
    return 2.0


def _auth_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


#: One pooled client per event loop for every provider call. A fresh
#: AsyncClient per model round threw away DNS/TCP/TLS every time — on a
#: voice turn that handshake was paid twice (tool round + answer round)
#: before a single token moved. Keep-alive pooling is the transport
#: every big platform ships; the per-request timeout still rides each
#: call, so a hung provider cannot borrow another call's budget.
_POOLED_CLIENTS: dict[int, httpx.AsyncClient] = {}


def _pooled_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _POOLED_CLIENTS.get(id(loop))
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS,
            trust_env=False,
            limits=httpx.Limits(
                max_connections=32, max_keepalive_connections=16, keepalive_expiry=120.0
            ),
        )
        _POOLED_CLIENTS[id(loop)] = client
    return client


def _acquire_client(
    _client: httpx.AsyncClient | None,
    timeout: float = _TIMEOUT_SECONDS,
) -> tuple[httpx.AsyncClient, bool]:
    """Return (client, owned). The pooled client is never owned/closed."""
    if _client is not None:
        return _client, False
    return _pooled_client(), False


class AIProvider:
    """POST {base_url}/chat/completions (OpenAI chat-completions schema)."""

    async def chat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        disable_reasoning: bool = False,
        reasoning_effort: str | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> ChatCompletionResult:
        # S6 egress guard FIRST: the URL is built from it, so a blocked host
        # never even reaches a constructed request string.
        url = f"{assert_provider_base_url(base_url).rstrip('/')}/chat/completions"
        payload: dict = {"model": model, "messages": messages, "temperature": temperature}
        if "omni" in model.lower():
            # Qwen Omni Flash is audio/image input but text-output in this
            # customer-support path; state the output modality explicitly.
            payload["modalities"] = ["text"]
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools
        # A thinking model spends most of its output tokens before the first visible word.
        # Measured on the production model through its gateway, with the tools offered: 162
        # output tokens and 3.8s with the default effort, 90 tokens and 1.7s at "minimal",
        # 68 tokens and 2.1s at "none". ``enable_thinking`` is NOT the working switch here: it
        # is silently ignored once tools are in the request, which is why the first attempt at
        # this changed nothing. The effort field is sent instead, and dropped again below if a
        # provider refuses it by name.
        effort = "none" if disable_reasoning else reasoning_effort
        if effort:
            payload["reasoning"] = {"effort": effort}

        client, owned = _acquire_client(_client)
        try:
            response = None
            dropped_thinking = False
            lane = _fallback_lane(api_key, model)
            on_fallback = False
            attempt = 0
            while attempt < 3:  # transient load, and the gateway's rate limit
                # Take a slot in the key's rolling window BEFORE the call: a burst is spread into
                # a queue here instead of being refused after the tools already ran.
                if not await _wait_for_open_window(api_key, model):
                    # This lane is closed for longer than a reply can wait. A second lane is the
                    # only way to serve the question now — waiting cannot create capacity — so the
                    # identical request moves to it, once. With no lane, fail fast and say why.
                    if lane and not on_fallback:
                        api_key, lane_model = lane
                        if lane_model:
                            model = lane_model
                            payload["model"] = lane_model
                        on_fallback = True
                        continue
                    raise ExternalProviderError(
                        "provider key is rate limited for longer than a reply can wait"
                    )
                try:
                    response = await client.post(url, json=payload, headers=_auth_headers(api_key))
                except httpx.HTTPError as exc:
                    if attempt == 0:
                        attempt += 1
                        await asyncio.sleep(2 + random.uniform(0, 1))
                        continue
                    raise ExternalProviderError(f"chat request failed: {exc}") from exc
                if response.status_code in (502, 503) and attempt == 0:
                    attempt += 1
                    await asyncio.sleep(2 + random.uniform(0, 1))
                    continue
                if response.status_code in (429, 409) and attempt < 2:
                    # A rate-limited key: the gateway states its own reset
                    # (``x-ratelimit-limit-requests: 5``, ``Retry-After: 60``, and sometimes the
                    # 409 status this deployment used to answer with). Treating 429 as a generic
                    # retry — two seconds, once — is what lost the third answer inside a minute
                    # after its tools had already run: the wait must honour the stated reset, and
                    # the learned window must cover the calls behind it.
                    wait = _rate_limit_wait(response)
                    # A second lane answers NOW; waiting only makes sense when there is none. The
                    # shop asked a question, not for a queue ticket — 60 seconds of spinner to
                    # save a retry is the same defect as the failure it replaced.
                    if lane and not on_fallback:
                        _remember_window(api_key, model, wait or _KEY_WINDOW_MAX_WAIT_SECONDS)
                        api_key, lane_model = lane
                        if lane_model:
                            model = lane_model
                            payload["model"] = lane_model
                        on_fallback = True
                        continue
                    if wait is None:
                        break
                    _remember_window(api_key, model, wait)
                    attempt += 1
                    await asyncio.sleep(wait)
                    # The wait just served this key's window: the retry must not
                    # wait it out a second time through _wait_for_open_window at
                    # the top of the loop. In real time the remainder is already
                    # ~0, so this changes nothing there — but it makes "waited
                    # out once" literally true instead of relying on the clock
                    # having advanced past the remembered window.
                    _KEY_WINDOW.pop((api_key, model), None)
                    continue
                if (
                    response.status_code == 400
                    and not dropped_thinking
                    and "reasoning" in payload
                    and "reasoning" in response.text
                ):
                    # This provider refuses the field by name. A model that cannot switch its
                    # thinking off still has to answer, so the flag is dropped and the same
                    # request goes again rather than the whole turn failing on an optimisation.
                    logger.warning(
                        "ai.reasoning_flag_refused model=%s body=%s", model, response.text[:200]
                    )
                    payload.pop("reasoning", None)
                    dropped_thinking = True
                    continue
                break
            assert response is not None
        finally:
            if owned:
                await client.aclose()

        if response.status_code >= 400:
            # The provider body is never the error the client sees (M2): the envelope returns
            # this message verbatim, so it carries the status only. The body itself stays in
            # the server log, where support can read it.
            logger.warning(
                "ai.provider_error model=%s status=%s body=%s",
                model,
                response.status_code,
                _safe_provider_body(response.text, api_key=api_key),
            )
            raise _sanitised_provider_error(
                response.status_code, "chat completion", body=response.text, api_key=api_key
            )

        try:
            body = response.json()
            message = body["choices"][0]["message"]
            raw_calls = message.get("tool_calls") or []
            tool_calls = [
                ToolCallRequest(
                    id=str(entry["id"]),
                    name=str(entry["function"]["name"]),
                    arguments=json.loads(entry["function"].get("arguments") or "{}"),
                    thought_signature=(entry.get("extra_content") or {})
                    .get("google", {})
                    .get("thought_signature"),
                )
                for entry in raw_calls
            ]
            usage = body.get("usage") or {}
            google_extra = (message.get("extra_content") or {}).get("google") or {}
            return ChatCompletionResult(
                content=_answer_text(message.get("content")),
                tool_calls=tool_calls,
                tokens_in=int(usage.get("prompt_tokens") or 0),
                tokens_out=int(usage.get("completion_tokens") or 0),
                raw_model=str(body.get("model") or model),
                thought_signature=google_extra.get("thought_signature"),
                reasoning=_reasoning_text(message),
                finish_reason=(body["choices"][0].get("finish_reason") or None),
                cached_tokens=int(
                    (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                ),
            )
        except ExternalProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExternalProviderError(f"malformed chat completion response: {exc}") from exc

    async def chat_stream(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        disable_reasoning: bool = False,
        reasoning_effort: str | None = None,
        on_delta: Callable[[str], Awaitable[None]] | None = None,
        on_tool_call: Callable[[ToolCallRequest], Awaitable[None]] | None = None,
        on_tool_call_start: Callable[[], Awaitable[None]] | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> ChatCompletionResult:
        """The same completion, delivered piece by piece as the provider writes it.

        Why this exists: on a measured production turn the answer was finished at 4.2 s but the
        person saw nothing until 6.3 s, because the text only left the server once the whole
        completion had arrived, been validated and been committed. OpenAI's own latency guide
        (developers.openai.com/api/docs/guides/latency-optimization) is explicit that streaming
        does not shorten the answer, it moves what the reader waits for onto the first token —
        measured here as 1.76 s to the first byte of the model call. So the same request is made
        with ``stream: true`` and every content fragment is handed to ``on_delta`` the moment it
        arrives; the return value is still one complete, accounted ``ChatCompletionResult`` so the
        caller's validation, cost recording and storage are unchanged.

        A tool-calling round streams too: each call is handed to
        ``on_tool_call`` the moment ITS arguments are complete (the next
        call starts, or the round finishes), never half-written — so a
        plain read executes while the model is still writing the next
        call, instead of every tool waiting for the whole round. That
        serial wait was the voice first-content floor: tools measured
        150-466ms, the round before them 5-10s.

        The streamed request carries the SAME controls as the plain one —
        reasoning effort, the rate-limit lane/window, transient retry. It
        used to carry none of them: the gateway dropped
        ``disable_reasoning`` on the stream branch, so the answer round
        (the one round that streams) ran a full reasoning pass inside the
        output budget and came back think-only, which the answer filter
        correctly stripped to empty. That is the empty-reply root cause
        on the chat path (live 2026-12-08/09); voice turns do not stream
        deltas and were spared it, which is how one brain behaved as two.
        """
        url = f"{assert_provider_base_url(base_url).rstrip('/')}/chat/completions"
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
            # Without this the provider sends no usage on a streamed call, and the turn would be
            # recorded as free — a silent hole in cost reporting.
            "stream_options": {"include_usage": True},
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools
            payload["parallel_tool_calls"] = True
        effort = "none" if disable_reasoning else reasoning_effort
        if effort:
            payload["reasoning"] = {"effort": effort}

        client, owned = _acquire_client(_client)
        try:
            lane = _fallback_lane(api_key, model)
            on_fallback = False
            attempt = 0
            while attempt < 3:
                if not await _wait_for_open_window(api_key, model):
                    if lane and not on_fallback:
                        api_key, lane_model = lane
                        if lane_model:
                            model = lane_model
                            payload["model"] = lane_model
                        on_fallback = True
                        continue
                    raise ExternalProviderError(
                        "provider key is rate limited for longer than a reply can wait"
                    )
                try:
                    return await self._stream_once(
                        client,
                        url=url,
                        api_key=api_key,
                        model=model,
                        payload=payload,
                        on_delta=on_delta,
                        on_tool_call=on_tool_call,
                        on_tool_call_start=on_tool_call_start,
                    )
                except _StreamOptionsRefused:
                    # Some OpenAI-compatible endpoints refuse the usage flag
                    # by name. The answer matters more than the accounting
                    # field, so it goes again without it — this retry used
                    # to be raised to nobody and failed the whole turn.
                    payload.pop("stream_options", None)
                    attempt += 1
                    continue
                except _ReasoningFlagRefused:
                    payload.pop("reasoning", None)
                    attempt += 1
                    continue
                except _StreamHttpError as exc:
                    if exc.status_code in (502, 503) and attempt == 0:
                        attempt += 1
                        await asyncio.sleep(2 + random.uniform(0, 1))
                        continue
                    if exc.status_code in (429, 409) and attempt < 2:
                        wait = exc.wait
                        if lane and not on_fallback:
                            _remember_window(api_key, model, wait or _KEY_WINDOW_MAX_WAIT_SECONDS)
                            api_key, lane_model = lane
                            if lane_model:
                                model = lane_model
                                payload["model"] = lane_model
                            on_fallback = True
                            continue
                        if wait is None:
                            raise _sanitised_provider_error(
                                exc.status_code, "streamed chat completion", body=exc.body
                            ) from exc
                        _remember_window(api_key, model, wait)
                        attempt += 1
                        await asyncio.sleep(wait)
                        _KEY_WINDOW.pop((api_key, model), None)
                        continue
                    raise _sanitised_provider_error(
                        exc.status_code, "streamed chat completion", body=exc.body
                    ) from exc
                except httpx.HTTPError as exc:
                    if attempt == 0:
                        attempt += 1
                        await asyncio.sleep(2 + random.uniform(0, 1))
                        continue
                    raise ExternalProviderError(f"streamed chat request failed: {exc}") from exc
            raise ExternalProviderError("streamed chat completion failed after retries")
        finally:
            if owned:
                await client.aclose()

    async def _stream_once(
        self,
        client: httpx.AsyncClient,
        *,
        url: str,
        api_key: str,
        model: str,
        payload: dict,
        on_delta: Callable[[str], Awaitable[None]] | None,
        on_tool_call: Callable[[ToolCallRequest], Awaitable[None]] | None = None,
        on_tool_call_start: Callable[[], Awaitable[None]] | None = None,
    ) -> ChatCompletionResult:
        import time as _time

        began = _time.perf_counter()
        streamed = _StreamingAnswerFilter()
        raw_model = model
        usage: dict = {}
        finish_reason: str | None = None
        reasoning_parts: list[str] = []
        first_token_ms: int | None = None
        first_tool_call_ms: int | None = None
        # Streamed tool calls arrive as indexed fragments: id/name first,
        # then argument JSON in pieces. A call is COMPLETE when its
        # argument JSON parses as a whole object, when a higher index
        # starts, or when the round finishes. Waiting for the higher
        # index / stream end alone meant a SINGLE tool call — the common
        # voice question — was never handed over early at all: its read
        # started only after the model finished the whole round, and
        # first_tool_call_ms measured the stream's end, not the call.
        # A parseable JSON object cannot gain more argument fragments
        # (anything appended would corrupt it), so parsing IS completion.
        # Early hand-over only happens when a carrier waits on parts
        # (on_tool_call); the plain streamed path keeps its old timing.
        pending: dict[int, dict] = {}
        tool_call_started = False
        completed: list[ToolCallRequest] = []
        completed_by_index: dict[int, ToolCallRequest] = {}

        async def _complete(index: int) -> None:
            nonlocal first_tool_call_ms
            entry = pending.pop(index, None)
            if entry is None or not entry.get("name"):
                return
            raw_args = entry.get("arguments") or "{}"
            try:
                arguments = json.loads(raw_args)
            except (ValueError, TypeError):
                arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            call = ToolCallRequest(
                id=str(entry.get("id") or f"call_{index}"),
                name=str(entry["name"]),
                arguments=arguments,
                thought_signature=entry.get("thought_signature"),
            )
            completed.append(call)
            completed_by_index[index] = call
            if first_tool_call_ms is None:
                first_tool_call_ms = int((_time.perf_counter() - began) * 1000)
            if on_tool_call is not None:
                await on_tool_call(call)

        async with client.stream(
            "POST", url, json=payload, headers=_auth_headers(api_key)
        ) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", "replace")
                if response.status_code == 400 and "stream_options" in body:
                    raise _StreamOptionsRefused(body)
                if response.status_code == 400 and "reasoning" in payload and "reasoning" in body:
                    logger.warning("ai.reasoning_flag_refused model=%s body=%s", model, body[:200])
                    raise _ReasoningFlagRefused(body)
                logger.warning(
                    "ai.provider_stream_error model=%s status=%s body=%s",
                    model,
                    response.status_code,
                    _safe_provider_body(body, api_key=api_key),
                )
                raise _StreamHttpError(
                    response.status_code,
                    wait=_rate_limit_wait(response),
                    body=_safe_provider_body(body, api_key=api_key),
                )
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                raw_model = str(chunk.get("model") or raw_model)
                if chunk.get("usage"):
                    usage = chunk["usage"] or {}
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                if choices[0].get("finish_reason"):
                    finish_reason = str(choices[0]["finish_reason"])
                delta_obj = choices[0].get("delta") or {}
                for key in ("reasoning", "reasoning_content"):
                    piece = delta_obj.get(key)
                    if isinstance(piece, str) and piece:
                        # A reasoning piece IS a first token: leaving it
                        # unstamped hid the whole private pass inside
                        # first_token_ms and made the round look instant.
                        if first_token_ms is None:
                            first_token_ms = int((_time.perf_counter() - began) * 1000)
                        reasoning_parts.append(piece)
                for fragment in delta_obj.get("tool_calls") or []:
                    if not tool_call_started:
                        # The round is a tool round, whatever content
                        # preceded it: a carrier buffering that content
                        # as a possible direct answer must drop it now,
                        # before a sentence of preamble is spoken.
                        tool_call_started = True
                        if on_tool_call_start is not None:
                            await on_tool_call_start()
                    if first_token_ms is None:
                        first_token_ms = int((_time.perf_counter() - began) * 1000)
                    index = int(fragment.get("index") or 0)
                    signature = ((fragment.get("extra_content") or {}).get("google") or {}).get(
                        "thought_signature"
                    )
                    if index in completed_by_index:
                        # Already handed over early; a late fragment for
                        # the same index can still carry the signature
                        # the next round must echo back.
                        if signature:
                            completed_by_index[index].thought_signature = signature
                        continue
                    for lower in sorted(i for i in pending if i < index):
                        await _complete(lower)
                    entry = pending.setdefault(
                        index,
                        {"id": None, "name": None, "arguments": "", "thought_signature": None},
                    )
                    if fragment.get("id"):
                        entry["id"] = fragment["id"]
                    function = fragment.get("function") or {}
                    if function.get("name"):
                        entry["name"] = (entry["name"] or "") + str(function["name"])
                    if function.get("arguments"):
                        entry["arguments"] += str(function["arguments"])
                    if signature:
                        entry["thought_signature"] = signature
                    if on_tool_call is not None and entry.get("name"):
                        raw_args = str(entry.get("arguments") or "").strip()
                        if raw_args:
                            try:
                                parsed_args = json.loads(raw_args)
                            except (ValueError, TypeError):
                                parsed_args = None
                            if isinstance(parsed_args, dict):
                                await _complete(index)
                delta = delta_obj.get("content")
                if not delta:
                    continue
                if first_token_ms is None:
                    first_token_ms = int((_time.perf_counter() - began) * 1000)
                clean = streamed.feed(delta)
                if clean and on_delta is not None:
                    await on_delta(clean)
        for index in sorted(list(pending)):
            await _complete(index)
        details = usage.get("prompt_tokens_details") or {}
        return ChatCompletionResult(
            content=streamed.flush() or None,
            tool_calls=completed,
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            raw_model=raw_model,
            reasoning="".join(reasoning_parts).strip() or None,
            finish_reason=finish_reason,
            first_token_ms=first_token_ms,
            first_tool_call_ms=first_tool_call_ms,
            cached_tokens=int(details.get("cached_tokens") or usage.get("cached_tokens") or 0),
        )


class _StreamOptionsRefused(Exception):
    """The endpoint refused ``stream_options``; the caller retries without it."""


class _ReasoningFlagRefused(Exception):
    """The endpoint refused the ``reasoning`` field; retry without it."""


class _StreamHttpError(Exception):
    """A streamed call's HTTP failure, with the provider's stated reset."""

    def __init__(self, status_code: int, *, wait: float | None = None, body: str = "") -> None:
        super().__init__(f"streamed chat completion failed with HTTP {status_code}")
        self.status_code = status_code
        self.wait = wait
        # Already a redacted excerpt (see _safe_provider_body), never raw.
        self.body = body


# Stored text-embedding width: knowledge_items.embedding and
# memories.embedding are Vector(1536). A model emitting any other width
# cannot be stored or cosine-compared, so the gateway pins this as
# expected_dimensions on every text-embedding call (the vision transports
# already validate their width the same way).
TEXT_EMBEDDING_DIMENSIONS = 1536


class EmbeddingProvider:
    """POST {base_url}/embeddings — returns one vector per input text."""

    async def embed(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        texts: list[str],
        dimensions: int | None = None,
        expected_dimensions: int | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> list[list[float]]:
        # S6 egress guard — embeddings carry customer text too.
        url = f"{assert_provider_base_url(base_url).rstrip('/')}/embeddings"
        if not texts:
            # No input, no provider call: an empty batch used to POST an
            # empty input and then fail the width guard on the empty
            # vector set (dims == set() != {expected}) as a malformed
            # provider response.
            return []
        payload: dict = {"model": model, "input": texts}
        if dimensions is not None:
            payload["dimensions"] = dimensions

        client, owned = _acquire_client(_client)
        try:
            try:
                response = await client.post(url, json=payload, headers=_auth_headers(api_key))
            except httpx.HTTPError as exc:
                raise ExternalProviderError(f"embedding request failed: {exc}") from exc
        finally:
            if owned:
                await client.aclose()

        if response.status_code >= 400:
            logger.warning(
                "ai.provider_error provider=embedding model=%s status=%s body=%s",
                model,
                response.status_code,
                _safe_provider_body(response.text, api_key=api_key),
            )
            raise _sanitised_provider_error(
                response.status_code, "embedding", body=response.text, api_key=api_key
            )

        try:
            body = response.json()
            data = body["data"]
            ordered = sorted(data, key=lambda entry: int(entry.get("index") or 0))
            vectors = [[float(x) for x in entry["embedding"]] for entry in ordered]
            if len(vectors) != len(texts):
                raise ValueError(f"expected {len(texts)} vectors, got {len(vectors)}")
            if expected_dimensions is not None:
                dims = {len(v) for v in vectors}
                if dims != {expected_dimensions}:
                    # Wrong-width vectors used to reach the Vector(1536)
                    # column and fail the merchant's flush (or the cosine
                    # query) instead of landing pending/unindexed. Refuse
                    # them here as a provider/config error, like vision.
                    raise ValueError(
                        f"expected {expected_dimensions}-dim vectors, got {sorted(dims)}; "
                        "set AI_EMBEDDING_DIMENSIONS=1536 or use a 1536-dim model"
                    )
            return vectors
        except ExternalProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExternalProviderError(f"malformed embedding response: {exc}") from exc


# --------------------------------------------------------------------------
# Vision-stack transports (Customer Agent §12). These two are NOT
# OpenAI-compatible: the vision embedding speaks DashScope's native schema and
# the reranker speaks Jina's. Same discipline as above — build request, parse
# response, raise ExternalProviderError — the vision pipeline's decision logic
# lives in the agent package, never here.


@dataclass(slots=True)
class MultimodalContent:
    """One embedding input item: text, image, or both together.

    ``image`` is an https URL or a data URL — the provider fetches both, so
    nothing here ever carries a local path or tenant storage credentials.
    """

    text: str | None = None
    image: str | None = None

    def payload(self) -> dict[str, str]:
        item: dict[str, str] = {}
        if self.text is not None:
            item["text"] = self.text
        if self.image is not None:
            item["image"] = self.image
        if not item:
            raise ValueError("MultimodalContent needs a text or an image")
        return item


class MultimodalEmbeddingProvider:
    """POST {base_url}/services/embeddings/multimodal-embedding/multimodal-embedding.

    DashScope Model Studio native schema. ``tongyi-embedding-vision-flash``
    answers text-only, image-only and image+text items alike with a fixed-width
    vector (768 for this model) — one vector per input item, so a product image
    and its caption can land in ONE vector space.
    """

    async def embed(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        contents: list[MultimodalContent],
        expected_dimensions: int | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> list[list[float]]:
        if not contents:
            raise ValueError("contents must not be empty")
        # S6 egress guard — the vision embedding ships images and captions.
        url = (
            f"{assert_provider_base_url(base_url).rstrip('/')}"
            "/services/embeddings/multimodal-embedding/multimodal-embedding"
        )
        payload = {
            "model": model,
            "input": {"contents": [item.payload() for item in contents]},
        }

        client, owned = _acquire_client(_client, _VISION_TIMEOUT_SECONDS)
        try:
            try:
                response = await client.post(url, json=payload, headers=_auth_headers(api_key))
            except httpx.HTTPError as exc:
                raise ExternalProviderError(
                    f"vision embedding request failed: {exc}",
                    details={"transient": True},
                ) from exc
        finally:
            if owned:
                await client.aclose()

        if response.status_code >= 400:
            # The provider's own message survives into the exception: it is the
            # actionable diagnostic for the operator ("Model not exist.") and a
            # bare status is not. This is not the merchant-facing chat path —
            # the turn maps failures to generic owner wording downstream — so
            # the M2 sanitisation rule for chat completions does not apply
            # here (pinned by test_embed_dashscope_error_body_is_surfaced).
            detail = _safe_provider_body(response.text, api_key=api_key)
            logger.warning(
                "ai.provider_error provider=vision_embedding status=%s body=%s",
                response.status_code,
                detail,
            )
            raise ExternalProviderError(
                f"vision embedding failed with HTTP {response.status_code}: {detail}",
                details={"status_code": response.status_code, "provider_body": detail},
            )

        try:
            body = response.json()
            entries = body["output"]["embeddings"]
            ordered = sorted(entries, key=lambda entry: int(entry.get("index") or 0))
            vectors = [[float(x) for x in entry["embedding"]] for entry in ordered]
            if len(vectors) != len(contents):
                raise ValueError(f"expected {len(contents)} vectors, got {len(vectors)}")
            if expected_dimensions is not None:
                dims = {len(v) for v in vectors}
                if dims != {expected_dimensions}:
                    raise ValueError(
                        f"expected {expected_dimensions}-dim vectors, got {sorted(dims)}"
                    )
            return vectors
        except ExternalProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExternalProviderError(
                f"malformed vision embedding response: {exc}",
                details={"transient": False},
            ) from exc


def _provider_retry_after_seconds(response, body) -> float | None:
    """Retry-After / retryAfter from a provider 429, seconds, if present.

    Jina documents exponential backoff for embeddings 429s; whether the
    header is always present is not something to bet the indexer on, so
    read the header and the common body fields and let the caller fall
    back to its own capped backoff when neither arrived.
    """
    candidates = []
    try:
        candidates.append(response.headers.get("retry-after"))
    except Exception:
        pass
    if isinstance(body, dict):
        candidates.extend([body.get("retryAfter"), body.get("retry_after")])
        detail = body.get("detail")
        if isinstance(detail, dict):
            candidates.extend([detail.get("retryAfter"), detail.get("retry_after")])
    for value in candidates:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return min(seconds, 300.0)
    return None


class JinaMultimodalEmbeddingProvider:
    """POST {base_url}/embeddings with ``input: [{"text"|"image": ...}]`` (Jina schema).

    Same ``embed`` signature as :class:`MultimodalEmbeddingProvider`, so the gateway swaps
    providers by setting alone. ``jina-clip-v2`` takes text and image items and returns
    matryoshka vectors: the width is requested explicitly (``dimensions``), which keeps the
    stored ``Vector(768)`` column unchanged. One item is ONE input here: Jina embeds a
    ``{"text", "image"}`` pair as two separate entries, so an image+caption item is sent as its
    image alone and the caption is dropped (the caption only helps DashScope's fused vector).
    Vectors are L2-normalised server-side (``normalized``) so cosine and dot product agree.
    """

    async def embed(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        contents: list[MultimodalContent],
        expected_dimensions: int | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> list[list[float]]:
        if not contents:
            raise ValueError("contents must not be empty")
        self.last_usage_tokens = 0
        url = f"{assert_provider_base_url(base_url).rstrip('/')}/embeddings"
        items: list[dict[str, str]] = []
        for content in contents:
            payload = content.payload()
            # Prefer the picture when both are present: one item must yield exactly one vector.
            items.append({"image": payload["image"]} if "image" in payload else payload)
        body: dict = {"model": model, "input": items, "normalized": True}
        if expected_dimensions is not None:
            body["dimensions"] = expected_dimensions

        client, owned = _acquire_client(_client, _VISION_TIMEOUT_SECONDS)
        try:
            try:
                response = await client.post(url, json=body, headers=_auth_headers(api_key))
            except httpx.HTTPError as exc:
                raise ExternalProviderError(
                    f"vision embedding request failed: {exc}",
                    details={"transient": True},
                ) from exc
        finally:
            if owned:
                await client.aclose()

        if response.status_code >= 400:
            # The provider's own message survives into the exception: it is the
            # actionable diagnostic for the operator ("Invalid API key") and a
            # bare status is not. This is not the merchant-facing chat path —
            # the turn maps failures to generic owner wording downstream — so
            # the M2 sanitisation rule for chat completions does not apply
            # here (pinned by test_http_error_surfaces_the_provider_message).
            detail = _safe_provider_body(response.text, api_key=api_key)
            logger.warning(
                "ai.provider_error provider=jina_vision_embedding status=%s body=%s",
                response.status_code,
                detail,
            )
            try:
                error_body = response.json()
            except ValueError:
                error_body = {}
            details = {"status_code": response.status_code, "provider_body": detail}
            retry_after = _provider_retry_after_seconds(response, error_body)
            if retry_after is not None:
                details["retry_after_seconds"] = retry_after
            raise ExternalProviderError(
                f"vision embedding failed with HTTP {response.status_code}: {detail}",
                details=details,
            )

        try:
            response_body = response.json()
            usage = response_body.get("usage") if isinstance(response_body, dict) else None
            if isinstance(usage, dict):
                self.last_usage_tokens = int(
                    usage.get("total_tokens") or usage.get("prompt_tokens") or 0
                )
                if self.last_usage_tokens:
                    # Calibration evidence for the indexer's per-image
                    # estimate; counts only, never content or credentials.
                    logger.info(
                        "ai.jina_vision_usage items=%s usage_tokens=%s",
                        len(contents),
                        self.last_usage_tokens,
                    )
            entries = response_body["data"]
            ordered = sorted(entries, key=lambda entry: int(entry.get("index") or 0))
            vectors = [[float(x) for x in entry["embedding"]] for entry in ordered]
            if len(vectors) != len(contents):
                raise ValueError(f"expected {len(contents)} vectors, got {len(vectors)}")
            if expected_dimensions is not None:
                dims = {len(v) for v in vectors}
                if dims != {expected_dimensions}:
                    raise ValueError(
                        f"expected {expected_dimensions}-dim vectors, got {sorted(dims)}"
                    )
            return vectors
        except ExternalProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExternalProviderError(
                f"malformed vision embedding response: {exc}",
                details={"transient": False},
            ) from exc


@dataclass(slots=True)
class RerankResult:
    """One scored document — ``index`` points into the CALLER's input order."""

    index: int
    score: float


class RerankerProvider:
    """POST {base_url}/rerank (Jina schema).

    Query and documents may each be text or an image (https/data URL), so the
    vision pipeline reranks the customer's photo against candidate product
    photos directly — no OCR round-trip in between. Results come back scored
    descending with their ORIGINAL input indexes preserved, because the caller
    maps indexes back to product ids it fetched itself.
    """

    async def rerank(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        query: str,
        documents: list[dict[str, str]],
        top_n: int | None = None,
        _client: httpx.AsyncClient | None = None,
    ) -> list[RerankResult]:
        if not documents:
            raise ValueError("documents must not be empty")
        # S6 egress guard — the reranker ships candidate images and text.
        url = f"{assert_provider_base_url(base_url).rstrip('/')}/rerank"
        payload: dict = {"model": model, "query": query, "documents": documents}
        if top_n is not None:
            payload["top_n"] = top_n

        client, owned = _acquire_client(_client, _VISION_TIMEOUT_SECONDS)
        try:
            try:
                response = await client.post(url, json=payload, headers=_auth_headers(api_key))
            except httpx.HTTPError as exc:
                raise ExternalProviderError(f"rerank request failed: {exc}") from exc
        finally:
            if owned:
                await client.aclose()

        if response.status_code >= 400:
            logger.warning(
                "ai.provider_error provider=reranker status=%s body=%s",
                response.status_code,
                _safe_provider_body(response.text, api_key=api_key),
            )
            raise _sanitised_provider_error(
                response.status_code, "rerank", body=response.text, api_key=api_key
            )

        try:
            body = response.json()
            results = [
                RerankResult(index=int(entry["index"]), score=float(entry["relevance_score"]))
                for entry in body["results"]
            ]
            # The decision engine reads the ABSOLUTE score of rank 1 and the gap
            # to rank 2, so the ordering contract is enforced here, not hoped
            # for — and scores outside [0, 1] would silently invalidate every
            # threshold, so they fail loudly instead.
            results.sort(key=lambda r: r.score, reverse=True)
            if any(r.score < 0.0 or r.score > 1.0 for r in results):
                raise ValueError("relevance_score outside [0, 1]")
            return results
        except ExternalProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExternalProviderError(f"malformed rerank response: {exc}") from exc
