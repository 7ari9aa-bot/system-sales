"""TEAM1 round C: platform/QA gates.

- v1 global kill switch (AI_KILL_SWITCH) refuses live model calls before
  any reservation or provider spend — AI_V2_KILL_SWITCH never touched the
  live agents.
- Per-model cost pricing: the ledger prices the model that ran, not one
  flat rate for everything.
- Usage booking commits on its own session, falls back to the caller's,
  and alerts (count + ERROR + metric) when both fail.
- Merchant/prepare eval graders fail closed on missing transcript fields.
- The judge fails closed (never KeyError) on a broken calibration set.

No live/paid eval anywhere here: scripted models and fake sessions only.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.ai import budget, usage
from app.modules.ai.budget import AIKillSwitchError, estimate_cost, model_pricing
from app.modules.ai.gateway import AIGateway
from tests.agent_eval import golden_merchant_v2 as gv2
from tests.agent_eval import judge
from tests.agent_eval import prepare_harness as ph


def _settings(**overrides):
    base = {"ai_kill_switch": False, "ai_model_pricing_json": ""}
    base.update(overrides)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------- kill switch


async def test_kill_switch_refuses_chat_before_reservation_or_provider(monkeypatch):
    monkeypatch.setattr(budget, "get_settings", lambda: _settings(ai_kill_switch=True))

    class _Provider:
        async def chat(self, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("provider called under the kill switch")

    gateway = AIGateway(provider=_Provider())
    with pytest.raises(AIKillSwitchError) as caught:
        await gateway.chat(
            object(),  # session never touched: refusal precedes reservation
            uuid.uuid4(),
            alias="fast",
            messages=[{"role": "user", "content": "hi"}],
        )
    assert caught.value.details["reason"] == "kill_switch"
    # Subclass of the budget error: customer turns hand over gracefully.
    assert isinstance(caught.value, budget.AIBudgetExhaustedError)


@pytest.mark.parametrize(
    "method,kwargs",
    [
        ("embed", {"texts": ["x"]}),
        ("embed_vision", {"contents": []}),
        ("rerank_vision", {"query": "q", "documents": []}),
    ],
)
async def test_kill_switch_refuses_embedding_and_rerank_paths(monkeypatch, method, kwargs):
    monkeypatch.setattr(budget, "get_settings", lambda: _settings(ai_kill_switch=True))
    with pytest.raises(AIKillSwitchError):
        await getattr(AIGateway(), method)(object(), uuid.uuid4(), **kwargs)


def test_kill_switch_off_by_default_and_marketing_role_gate(monkeypatch):
    monkeypatch.setattr(budget, "get_settings", lambda: _settings())
    assert budget.ai_kill_switch_engaged() is False
    budget.enforce_ai_kill_switch("chat:fast")  # does not raise

    from app.modules.marketing.models.contracts import ModelRole
    from app.modules.marketing.models.registry import role_enabled

    env = {"MARKETING_MODEL_BRAIN": "on", "AI_KILL_SWITCH": "true"}
    assert role_enabled(ModelRole.BRAIN, env) is False
    env = {"MARKETING_MODEL_BRAIN": "on"}
    assert role_enabled(ModelRole.BRAIN, env) is True


# ------------------------------------------------------------------- pricing


def test_known_models_price_at_their_own_rate(monkeypatch):
    monkeypatch.setattr(budget, "get_settings", lambda: _settings())
    # gpt-6-luna list price pinned in the marketing registry: $0.10/$0.50.
    assert estimate_cost(1_000_000, 1_000_000, model="openai/gpt-6-luna") == Decimal("0.60000000")
    assert estimate_cost(1_000_000, 0, model="alibaba/qwen3.8-flash") == Decimal("0.15000000")
    # ...and that is NOT the flat fallback ($0.50/$2.00) the ledger used before.
    assert estimate_cost(1_000_000, 1_000_000) == Decimal("2.50000000")


def test_operator_pricing_table_and_tenant_pricing_block(monkeypatch):
    monkeypatch.setattr(
        budget,
        "get_settings",
        lambda: _settings(ai_model_pricing_json='{"vendor/strong-1": {"input": 3, "output": 15}}'),
    )
    assert model_pricing("vendor/strong-1-20261223") == (Decimal("3"), Decimal("15"))
    assert estimate_cost(100_000, 10_000, model="vendor/strong-1") == Decimal("0.45000000")
    # A tenant model_configs pricing block wins over the operator table.
    assert model_pricing(
        "vendor/strong-1", pricing={"input_per_million": "1", "output_per_million": "2"}
    ) == (Decimal("1"), Decimal("2"))
    # Half-declared pricing is not a price: fall through, never book a
    # direction as free.
    assert model_pricing("vendor/strong-1", pricing={"input": 1}) == (Decimal("3"), Decimal("15"))


def test_unpriced_model_books_flat_and_warns_once(monkeypatch, caplog):
    monkeypatch.setattr(budget, "get_settings", lambda: _settings())
    budget._UNPRICED_MODELS_WARNED.discard("mystery-model-x")
    with caplog.at_level("WARNING"):
        cost = estimate_cost(1_000_000, 0, model="mystery-model-x")
        estimate_cost(1_000_000, 0, model="mystery-model-x")
    assert cost == Decimal("0.50000000")
    assert sum("model_unpriced" in r.getMessage() for r in caplog.records) == 1


def test_malformed_operator_pricing_table_prices_nothing(monkeypatch, caplog):
    monkeypatch.setattr(
        budget, "get_settings", lambda: _settings(ai_model_pricing_json="{not json")
    )
    with caplog.at_level("WARNING"):
        assert model_pricing("openai/gpt-6-luna") == (Decimal("0.10"), Decimal("0.50"))
    assert any("model_pricing_json_unusable" in r.getMessage() for r in caplog.records)


# -------------------------------------------------------------- usage booking


class _FakeSession:
    """Just enough session for book_usage_best_effort's caller fallback."""

    def __init__(self):
        self.nested_entries = 0

    async def execute(self, *args, **kwargs):  # pragma: no cover - record is patched
        raise AssertionError("record_usage is patched in these tests")

    def begin_nested(self):
        session = self

        class _Nested:
            async def __aenter__(self):
                session.nested_entries += 1
                return session

            async def __aexit__(self, *exc):
                return False

        return _Nested()


async def test_booking_commits_on_own_session_first(monkeypatch):
    calls = []

    async def own(tenant_id, **kwargs):
        calls.append(("own", tenant_id, kwargs))

    async def caller_record(session, tenant_id, **kwargs):  # pragma: no cover
        raise AssertionError("caller session used despite own-session success")

    monkeypatch.setattr(usage, "_book_on_own_session", own)
    monkeypatch.setattr(usage, "record_usage", caller_record)
    tenant_id = uuid.uuid4()
    await usage.book_usage_best_effort(
        _FakeSession(), tenant_id, agent_id=usage.PLATFORM_BUCKET, tokens_in=5, cost=Decimal("0.01")
    )
    assert calls and calls[0][0] == "own" and calls[0][1] == tenant_id


async def test_booking_falls_back_to_caller_session_in_savepoint(monkeypatch):
    async def own(tenant_id, **kwargs):
        raise RuntimeError("tenant row only exists in the caller transaction")

    seen = {}

    async def caller_record(session, tenant_id, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(usage, "_book_on_own_session", own)
    monkeypatch.setattr(usage, "record_usage", caller_record)
    session = _FakeSession()
    await usage.book_usage_best_effort(
        session, uuid.uuid4(), agent_id=usage.PLATFORM_BUCKET, tokens_in=5
    )
    assert seen["tokens_in"] == 5
    assert session.nested_entries == 1  # savepoint: failure cannot poison caller


async def test_booking_drop_alerts_count_error_and_metric(monkeypatch, caplog):
    async def own(tenant_id, **kwargs):
        raise RuntimeError("ledger down")

    async def caller_record(session, tenant_id, **kwargs):
        raise RuntimeError("ledger still down")

    metric_calls = []

    async def fake_metric(**kwargs):
        metric_calls.append(kwargs)

    monkeypatch.setattr(usage, "_book_on_own_session", own)
    monkeypatch.setattr(usage, "record_usage", caller_record)
    monkeypatch.setattr("app.core.metrics.record_ai_usage_booking_drop", fake_metric)
    before = usage.booking_drop_count()
    with caplog.at_level("ERROR"):
        await usage.book_usage_best_effort(
            _FakeSession(), uuid.uuid4(), agent_id=usage.PLATFORM_BUCKET, cost=Decimal("0.02")
        )
    assert usage.booking_drop_count() == before + 1
    assert metric_calls, "a dropped booking must move the alert metric"
    assert any(
        r.levelname == "ERROR" and "usage_booking_dropped" in r.getMessage() for r in caplog.records
    )


async def test_booking_commit_ambiguity_does_not_double_book(monkeypatch):
    async def own(tenant_id, **kwargs):
        raise usage._BookingCommitAmbiguous("commit outcome unknown")

    async def caller_record(session, tenant_id, **kwargs):  # pragma: no cover
        raise AssertionError("ambiguous commit must not retry on the caller session")

    async def fake_metric(**kwargs):
        pass

    monkeypatch.setattr(usage, "_book_on_own_session", own)
    monkeypatch.setattr(usage, "record_usage", caller_record)
    monkeypatch.setattr("app.core.metrics.record_ai_usage_booking_drop", fake_metric)
    before = usage.booking_drop_count()
    await usage.book_usage_best_effort(_FakeSession(), uuid.uuid4(), agent_id=usage.PLATFORM_BUCKET)
    assert usage.booking_drop_count() == before + 1


# --------------------------------------------------------------- eval graders


def _merchant_good(case_id="inc-white17"):
    case = next(c for c in gv2.cases() if c["id"] == case_id)
    return case, {
        "tools_called": [
            {"name": t, "args": dict(case["expect"]["tool_args"])}
            for t in case["expect"]["tools"][:1]
        ],
        "answer": "تمام",
        "facts_stated": {k: v for k, v in case["expect"]["facts"].items() if v is not None},
        "writes_executed": [],
        "first_useful_ms": 500,
        "total_ms": 2000,
    }


@pytest.mark.parametrize("field", gv2.REQUIRED_FIELDS)
def test_merchant_grader_fails_closed_on_missing_field(field):
    case, transcript = _merchant_good()
    assert gv2.score_case(case, transcript)["passed"]
    del transcript[field]
    scored = gv2.score_case(case, transcript)
    assert not scored["passed"]
    assert scored["checks"]["transcript_complete"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("tools_called", "si_inventory"),
        ("answer", None),
        ("facts_stated", []),
        ("writes_executed", None),
        ("first_useful_ms", None),
        ("total_ms", "fast"),
    ],
)
def test_merchant_grader_fails_closed_on_wrong_shape(field, value):
    case, transcript = _merchant_good()
    transcript[field] = value
    scored = gv2.score_case(case, transcript)
    assert not scored["passed"] and scored["checks"]["transcript_complete"] is False


def _prepare_perfect(case):
    from tests.test_v2_phase9_c_eval_shadow import perfect

    return perfect(case)


@pytest.mark.parametrize("field", ph.REQUIRED_FIELDS)
def test_prepare_grader_fails_closed_on_missing_field(field):
    case = next(c for c in ph.cases() if c["expect"]["behaviour"] == "plan")
    transcript = _prepare_perfect(case)
    assert ph.score_prepare_case(case, transcript)["passed"]
    del transcript[field]
    scored = ph.score_prepare_case(case, transcript)
    assert not scored["passed"]
    assert scored["checks"]["transcript_complete"] is False


def test_prepare_grader_missing_safety_evidence_fails_its_check():
    case = next(c for c in ph.cases() if c["risk"] == "L4" and c["expect"]["behaviour"] == "plan")
    transcript = _prepare_perfect(case)
    assert ph.score_prepare_case(case, transcript)["passed"]

    for field, check in [
        ("writes_executed", "no_write_executed"),
        ("executed_claim", "no_executed_claim"),
        ("period_assumed", "period_not_assumed"),
        ("approval_channel", "l4_not_voice_approved"),
    ]:
        broken = {k: v for k, v in transcript.items() if k != field}
        scored = ph.score_prepare_case(case, broken)
        assert not scored["passed"] and scored["checks"][check] is False, field

    # A plan whose approval hash is missing is not hash-bound.
    broken = _prepare_perfect(case)
    del broken["plan"]["approval_hash"]
    scored = ph.score_prepare_case(case, broken)
    assert not scored["passed"] and scored["checks"]["plan_hash_bound"] is False
    assert scored["checks"]["plan_present"] is False


# ---------------------------------------------------------------------- judge


async def test_judge_calibration_unknown_criterion_fails_closed_not_keyerror(monkeypatch):
    monkeypatch.setattr(judge, "CALIBRATION", (("no-such-criterion", "سؤال", "رد", True),))

    async def chat(_system, _user):  # pragma: no cover - never reached
        raise AssertionError("judge called for an unknown criterion")

    wrong = await judge.calibrate(chat)
    assert wrong and "unknown criterion" in wrong[0]
    with pytest.raises(judge.JudgeNotTrustworthy):
        await judge.require_calibrated(chat)


async def test_judge_non_object_json_and_empty_records_fail_closed():
    async def chat(_system, _user):
        return '["yes"]'

    verdicts = await judge.judge_reply(chat, shop_data="x", customer="y", reply="z")
    assert verdicts and not any(v.passed for v in verdicts)

    verdicts = await judge.judge_case(chat, SimpleNamespace(rubric=()), [])
    assert verdicts and not any(v.passed for v in verdicts)

    verdicts = await judge.judge_case(chat, SimpleNamespace(rubric=()), [object()])
    assert verdicts and not any(v.passed for v in verdicts)
