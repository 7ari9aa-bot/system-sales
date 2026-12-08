"""A spent AI budget must reach the owner as the budget, not as «retry is available».

Measured live on fihrist.world (2026-12-03): every shop question answered 409
`assistant turn failed; retry is available` while the container log said
`chat_turn.run_failed … kind=AIBudgetExhaustedError`. The owner was told to retry a
call that cannot succeed until the shop's daily token ceiling resets, and nothing in
the response said what to do. These tests pin the reason to the answer.
"""

from __future__ import annotations

from app.core.errors import ConflictError, RateLimitExceededError
from app.modules.ai.budget import AIBudgetExhaustedError
from app.modules.ai.chat.turns import _owner_facing_failure


def test_a_spent_budget_keeps_its_own_code_and_says_so_in_arabic() -> None:
    err = _owner_facing_failure(AIBudgetExhaustedError("tenant AI token fairness budget exhausted"))

    assert isinstance(err, AIBudgetExhaustedError)
    assert err.code == "ai_budget_exhausted"
    # 429, not 409: nothing about the request was wrong, and a client that treats
    # 409 as «try the same thing again» must not be invited to.
    assert err.http_status == 429
    assert isinstance(err, RateLimitExceededError)
    assert "assistant turn failed" not in err.message
    assert "ميزانية" in err.message
    # Fusha, not dialect: the owner's decision (8c5057f1) moved every owner-facing
    # assistant message to MSA — «انتهت» is the word the message now uses.
    assert "انتهت" in err.message


def test_the_owner_is_told_how_it_ends() -> None:
    err = _owner_facing_failure(AIBudgetExhaustedError("x"))

    # A ceiling with no way out is a dead end for the merchant: the sentence has to
    # name the reset and the lever they actually hold. Fusha, not dialect (8c5057f1):
    # «يتجدّد» and «إعدادات المتجر» are the words the message now uses.
    assert "يتجدّد" in err.message
    assert "إعدادات المتجر" in err.message
    assert err.retryable is False


def test_the_original_reason_is_kept_for_diagnostics() -> None:
    err = _owner_facing_failure(AIBudgetExhaustedError("cap", details={"spend": "10", "cap": "10"}))

    assert err.details["spend"] == "10"
    assert err.details["reason"] == "ai_budget"


def test_every_other_failure_stays_generic_and_retry_shaped() -> None:
    err = _owner_facing_failure(RuntimeError("provider exploded"))

    assert type(err) is ConflictError
    assert err.message == "assistant turn failed; retry is available"
    assert err.http_status == 409
