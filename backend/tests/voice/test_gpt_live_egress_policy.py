"""A-03: the reviewed egress policy now has a caller, so a settings edit cannot bypass it.

`voice/security/data_egress.py` holds the one reviewed decision about what the merchant assistant
may hand a speech provider: PUBLIC and INTERNAL only, model on the allowlist, PII and CONFIDENTIAL
denied until a DPA is recorded. Until this wiring it was recorded as a dead module, which means the
policy was a comment: `gpt_live_model` is an environment setting, so an edit in Northflank could
point the caller's audio at a model the policy never approved and nothing would refuse it.

Every voice session builds its config through `GptLiveConfig`, so the check lives there: no path
opens a session without passing it.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.modules.voice.runtime.gpt_live import (
    DEFAULT_MODEL,
    GptLiveConfig,
    GptLiveUnavailable,
)


def test_the_approved_model_still_opens(monkeypatch):
    monkeypatch.setattr(get_settings(), "gpt_live_api_key", "test-key", raising=False)
    monkeypatch.setattr(get_settings(), "gpt_live_model", DEFAULT_MODEL, raising=False)

    config = GptLiveConfig.from_settings()

    assert config is not None and config.model == DEFAULT_MODEL


def test_a_model_the_policy_never_approved_is_refused(monkeypatch):
    monkeypatch.setattr(get_settings(), "gpt_live_api_key", "test-key", raising=False)
    monkeypatch.setattr(get_settings(), "gpt_live_model", "someone/other-voice-9", raising=False)

    with pytest.raises(GptLiveUnavailable) as refused:
        GptLiveConfig.from_settings()

    # The refusal names the reason, so the log line says which model and why, not just "no key".
    message = str(refused.value)
    assert "someone/other-voice-9" in message
    assert "allowlist" in message


def test_payment_class_can_never_be_configured_in():
    """The policy's hard floor: no provider entry, however written, may carry card data."""
    from app.modules.voice.security.data_egress import DataClass, decide

    verdict = decide(provider="gpt_live", data_class=DataClass.PAYMENT)

    assert not verdict.allowed
    assert "never sent" in verdict.reason
