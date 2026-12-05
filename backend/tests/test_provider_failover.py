"""A transient provider failure falls over to the fallback model instead of the owner's turn.

القياس الحي على fecc1d47: سؤالين من تلاتة رجعوا للمالك 409 «assistant turn failed» لأن الموديل
الأساسي رد 503 Service temporarily unavailable، والدور معندوش محاولة تانية، مع إن فيه موديل
بديل متظبط على نفس المفتاح بنافذة حد مستقلة (قرار المستخدم: موديلين = نافذتين).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.errors import ExternalProviderError
from app.modules.ai import gateway as gateway_module
from app.modules.ai.gateway import AIGateway
from app.modules.ai.providers import ChatCompletionResult


class _Session:
    """Only what the gateway's bookkeeping touches after a call."""

    def add(self, _row):
        return None

    async def flush(self):
        return None


def _result(text: str = "ok") -> ChatCompletionResult:
    return ChatCompletionResult(
        content=text, tool_calls=[], tokens_in=1, tokens_out=1, raw_model="test"
    )


class _Provider:
    """Records every model it was asked for and fails the ones the test names."""

    def __init__(self, failing: dict[str, int]) -> None:
        self.failing = failing
        self.calls: list[str] = []

    async def chat(self, *, model: str, **_: Any) -> ChatCompletionResult:
        self.calls.append(model)
        status = self.failing.get(model)
        if status:
            raise ExternalProviderError(
                f"chat completion failed with HTTP {status}: busy",
                details={"status_code": status},
            )
        return _result(model)


@pytest.fixture(autouse=True)
def _fresh_breakers():
    """The breaker registry is process-wide; a tripped breaker from one test would hide the next."""
    from app.core import circuit_breaker

    circuit_breaker._BREAKERS.clear()
    yield
    circuit_breaker._BREAKERS.clear()


@pytest.fixture()
def wired(monkeypatch):
    configs = {
        "fast": {
            "provider": "wav",
            "model": "primary-model",
            "base_url": "https://wav",
            "api_key": "k",
        },
        "fallback": {
            "provider": "wav",
            "model": "backup-model",
            "base_url": "https://wav",
            "api_key": "k",
        },
    }

    async def fake_resolve(session, tenant_id, alias):
        return dict(configs[alias])

    async def fake_reserve(*a, **k):
        return uuid.uuid4()

    async def fake_settle(*a, **k):
        return None

    async def fake_trace_start(*a, **k):
        return None

    async def noop_async(*a, **k):
        return None

    monkeypatch.setattr(gateway_module, "resolve_model_config", fake_resolve)
    monkeypatch.setattr(gateway_module, "reserve_budget", fake_reserve)
    monkeypatch.setattr(gateway_module, "settle_reservation", fake_settle)
    monkeypatch.setattr(gateway_module, "consume_fairness", noop_async, raising=False)
    from app.modules.ai.chat import trace as chat_trace

    monkeypatch.setattr(chat_trace, "start", fake_trace_start)
    monkeypatch.setattr(chat_trace, "finish", noop_async, raising=False)

    from app.modules.ai import policy as policy_module

    class _Decision:
        redact_required = False
        allowed = True
        reason = ""

    async def fake_evaluate(*a, **k):
        return _Decision()

    monkeypatch.setattr(policy_module.AIProviderPolicyService, "evaluate", fake_evaluate)
    monkeypatch.setattr(gateway_module, "_estimate_input_tokens", lambda *a, **k: 1)

    class _Fairness:
        @staticmethod
        async def consume(*a, **k):
            return True

    monkeypatch.setattr(gateway_module, "consume_fairness", _Fairness.consume, raising=False)
    monkeypatch.setattr(
        gateway_module, "ResourceType", type("R", (), {"AI_TOKENS": "ai"}), raising=False
    )
    return configs


async def _chat(provider: _Provider, alias: str = "fast") -> ChatCompletionResult:
    gw = AIGateway(provider=provider)
    return await gw.chat(
        _Session(),  # type: ignore[arg-type]
        uuid.uuid4(),
        alias=alias,
        messages=[{"role": "user", "content": "hi"}],
        agent_id=uuid.uuid4(),
    )


@pytest.mark.asyncio
async def test_a_503_moves_to_the_fallback_model(wired):
    provider = _Provider({"primary-model": 503})
    result = await _chat(provider)
    assert provider.calls == ["primary-model", "backup-model"]
    assert result.content == "backup-model"


@pytest.mark.asyncio
async def test_a_429_moves_to_the_fallback_model(wired):
    provider = _Provider({"primary-model": 429})
    result = await _chat(provider)
    assert provider.calls == ["primary-model", "backup-model"]
    assert result.content == "backup-model"


@pytest.mark.asyncio
async def test_a_400_does_not_fail_over(wired):
    """طلب غلط مش عطل مزوّد: إعادة إرساله لموديل تاني مش هتنجح ومش هتدفع تاني."""
    provider = _Provider({"primary-model": 400})
    with pytest.raises(ExternalProviderError):
        await _chat(provider)
    assert provider.calls == ["primary-model"]


@pytest.mark.asyncio
async def test_the_fallback_itself_does_not_loop(wired):
    provider = _Provider({"primary-model": 503, "backup-model": 503})
    with pytest.raises(ExternalProviderError):
        await _chat(provider)
    assert provider.calls == ["primary-model", "backup-model"]


@pytest.mark.asyncio
async def test_a_healthy_primary_is_not_called_twice(wired):
    provider = _Provider({})
    result = await _chat(provider)
    assert provider.calls == ["primary-model"]
    assert result.content == "primary-model"
