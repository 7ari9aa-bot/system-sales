"""Axis-assistant audit fixes: period, fail-closed permissions, grounding,
history/replay, deadlines, no canned/regex paths. Pure/unit where possible."""

from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

CAIRO = ZoneInfo("Africa/Cairo")


# --- 1. period semantics: one definition -----------------------------------


def test_period_window_days_1_is_today_not_yesterday():
    from app.modules.analytics.capabilities import _period_window

    ref = datetime(2026, 11, 15, 12, 0, tzinfo=CAIRO)
    window = _period_window(ref, days=1)
    assert window.start.date().isoformat() == "2026-11-15"
    assert window.end == ref
    month = _period_window(ref, days=15)
    assert month.start.date().isoformat() == "2026-11-01"


def test_prompt_today_and_tools_agree_on_period():
    from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT
    from app.modules.ai.agents.sales_intelligence.today import today_context

    assert "Yesterday is days=1" not in SI_SYSTEM_PROMPT
    block = today_context(datetime(2026, 11, 15, 12, 0, tzinfo=CAIRO))
    assert "days=15" in block  # this month incl. partial today
    assert "start_date=2026-11-14" in block  # yesterday alone


# --- 2. fail-closed permissions --------------------------------------------


async def test_visual_decks_fail_closed_on_unknown_permissions():
    from app.modules.voice.application.visual_context import (
        VisualContextRef,
        resolve_visual_context,
    )

    for deck, item in (
        ("products", str(uuid.uuid4())),
        ("reports", "sales_today"),
        ("expenses", str(uuid.uuid4())),
        ("suppliers", str(uuid.uuid4())),
        ("customer_photos", str(uuid.uuid4())),
    ):
        for perms in (None, set(), {"analytics:read"}):
            resolved = await resolve_visual_context(
                None,
                tenant_id=uuid.uuid4(),
                ref=VisualContextRef(deck=deck, item_id=item),
                permission_codes=perms,
            )
            assert resolved is None, (deck, perms)


def test_analytics_unknown_metric_fails_closed():
    # The gate expression: absent metric -> finance:read, never None.
    from app.modules.analytics import metric_tools

    assert (
        metric_tools.METRIC_PERMISSIONS.get("brand_new_money_metric", "finance:read")
        == "finance:read"
    )
    import inspect

    from app.modules.ai.agents.sales_intelligence import tools

    src = inspect.getsource(tools._analytics)
    assert 'METRIC_PERMISSIONS.get(str(metric_id), "finance:read")' in src


def test_strip_analytics_money_removes_all_money_fields():
    from app.modules.ai.agents.sales_intelligence.tools import _strip_analytics_money

    result = {
        "metric_id": "dead_stock",
        "gross_profit": 10,
        "chart": {"unit": "money", "points": [1]},
        "rows": [{"title": "x", "value_at_cost": 5, "sales": 6, "refund": 7, "units": 3}],
    }
    _strip_analytics_money(result)
    assert "gross_profit" not in result and "chart" not in result
    row = result["rows"][0]
    assert row == {"title": "x", "units": 3}


def test_reply_agent_empty_channels_means_none():
    from app.modules.ai.hooks import agent_answers_on
    from app.modules.ai.personality import validate_channels

    assert agent_answers_on([], "whatsapp") is False
    assert agent_answers_on(None, "whatsapp") is True
    assert agent_answers_on(["*"], "whatsapp") is True
    assert validate_channels([]) == []
    assert validate_channels(["*"]) == ["*"]


# --- 3. grounding gate: measured facts only ---------------------------------


def test_gate_does_not_harvest_customer_text_phone_or_sku():
    from app.modules.ai.agents.sales_intelligence.response import (
        allowed_numbers_from_facts,
        validate_answer,
    )

    evidence = {
        "facts": [{"metric": "delivered_revenue", "value": "560", "unit": "money"}],
        "summaries": [{"entries": [{"body": "عايز 999 قطعة", "phone": "01001234567"}]}],
        "tool_results": [{"summary": {"sku": "TS-777", "title": "قميص 888"}}],
    }
    allowed = allowed_numbers_from_facts(evidence)
    assert allowed == {"560"}
    assert validate_answer("المبيعات 560", allowed, []) == []
    assert validate_answer("المبيعات 999", allowed, []) != []
    assert validate_answer("المبيعات 777", allowed, []) != []


def test_gate_no_rounding_variants_and_derived_same_metric_only():
    from app.modules.ai.agents.sales_intelligence.response import (
        allowed_numbers_from_facts,
        derived_numbers_from_facts,
    )

    allowed = allowed_numbers_from_facts(
        {"facts": [{"metric": "revenue", "value": 1112.98, "unit": "money"}]}
    )
    assert "1113" not in allowed and "1112.9" not in allowed
    facts = [
        {"metric": "revenue", "value": "1000", "unit": "money", "filters": {}},
        {"metric": "refund_amount", "value": "200", "unit": "money", "filters": {}},
    ]
    # Cross-metric arithmetic mints nothing.
    assert derived_numbers_from_facts(facts) == set()


def test_internal_identifier_is_gate_problem_not_rewrite():
    from app.modules.ai.agents.sales_intelligence.response import validate_answer

    assert validate_answer("المرتجعات refund_amount 5", {"5"}, []) == [
        "internal identifier in answer: refund_amount"
    ]
    # A legit SKU / URL underscore is not flagged.
    assert validate_answer("شوف https://example.com/a_b", set(), []) == []


async def test_visual_card_numbers_are_typed_facts():
    from decimal import Decimal

    from app.modules.voice.application.visual_context import (
        VisualContextRef,
        resolve_visual_context,
    )

    class _Result:
        def first(self):
            return SimpleNamespace(
                title="قميص 999",
                status="active",
                price_min=Decimal("450"),
                price_max=Decimal("450"),
                variants=4,
                stock=18,
                sold_total=120,
                sold_30d=25,
                image_url=None,
            )

    class _Session:
        async def execute(self, *a, **k):
            return _Result()

    resolved = await resolve_visual_context(
        _Session(),
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck="products", item_id=str(uuid.uuid4()), count=7, position=3),
        permission_codes={"products:read"},
    )
    assert resolved is not None
    assert "450.00" in resolved.numbers and "18" in resolved.numbers
    assert "7" in resolved.numbers and "3" in resolved.numbers
    # Digits inside the product title are never harvested.
    assert "999" not in resolved.numbers


# --- 4. history / replay -----------------------------------------------------


def test_replay_in_progress_is_not_success():
    from app.modules.ai.chat.service import replay_in_progress

    assert replay_in_progress(SimpleNamespace(status="generating")) is True
    assert replay_in_progress(SimpleNamespace(status="completed")) is False
    assert replay_in_progress(None) is False


def test_history_query_keeps_latest_after_summary():
    import inspect

    from app.modules.ai.chat import turns

    src = inspect.getsource(turns._bounded_history)
    assert "sequence_no.desc()" in src
    assert 'status == "completed"' in src
    compact = inspect.getsource(turns._maybe_compact)
    assert "SUMMARY_MAX_CHARS" in compact
    assert "through_seq - HISTORY_MESSAGE_LIMIT" in compact


# --- 5/6. deadline, same-model retry, no canned paths ------------------------


def test_retry_answer_never_uses_weaker_alias_and_tool_round_has_deadline():
    import inspect

    from app.modules.ai import runtime

    src = inspect.getsource(runtime)
    retry = src[src.index("async def _retry_answer") : src.index("for _iteration in range")]
    assert '"fallback"' not in retry
    assert "random.uniform" in retry  # jittered backoff
    assert "ai.tool_round_deadline" in src
    assert "timeout=_tool_remaining" in src


def test_no_regex_memory_intercept_or_plain_words_rewrite():
    import inspect
    from pathlib import Path

    from app.modules.ai.chat import turns

    assert "_memory_reply" not in inspect.getsource(turns)
    root = Path(turns.__file__).parents[2]
    assert not (root / "ai/agents/sales_intelligence/plain_words.py").exists()
    assert not (root / "ai/owner_memory_command.py").exists()
    from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS

    assert "si_memory" in SI_TOOLS


def test_voice_failure_note_promises_no_retry():
    from app.modules.voice.application.client_delegation import FAILURE_NOTE

    assert "هحاول تاني" not in FAILURE_NOTE
    assert "متوعدش" in FAILURE_NOTE


@pytest.mark.parametrize("deck", ["products", "reports"])
async def test_visual_money_decks_need_their_gate(deck):
    from app.modules.voice.application.visual_context import (
        VisualContextRef,
        resolve_visual_context,
    )

    item = str(uuid.uuid4()) if deck == "products" else "sales_30d"
    resolved = await resolve_visual_context(
        None,
        tenant_id=uuid.uuid4(),
        ref=VisualContextRef(deck=deck, item_id=item),
        permission_codes={"analytics:read", "orders:read"},
    )
    assert resolved is None
