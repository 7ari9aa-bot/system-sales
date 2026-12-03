"""The debt route: «مين أكتر عميل مديونية؟» is one read, decided in code.

Measured live on fihrist.world: the question took 12.7 s while the read itself answers in
milliseconds. «عميل» is a word the router hands to the model, so the run paid a tool-selection
round before it could read anything — OpenAI's latency guide, which this router already quotes:
«Each sequential model or tool call adds another wait.» Routing the known shape removes that
round, and the model's first turn becomes the answer turn.

The route is deliberately shy: a supplier balance, a windowed debt, a per-branch cut, a reason or
a named customer all keep the two-round path, because a wrong route answers a different question.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.ai.agents.sales_intelligence.router import _standalone, route

TODAY = date(2026, 12, 3)


def _routes(question: str):
    return route(question, today=TODAY)


def test_the_debt_question_reads_receivables_without_a_model_round() -> None:
    routed = _routes("مين أكتر عميل مديونية عندي وكام عليه وكام فاضل من حده؟")
    assert routed == [{"name": "si_shop", "arguments": {"view": "receivables", "limit": 5}}]


def test_the_other_spelling_of_the_same_question_routes_too() -> None:
    assert _routes("عايز أعرف العملاء اللي عليهم فلوس") == [
        {"name": "si_shop", "arguments": {"view": "receivables", "limit": 5}}
    ]


@pytest.mark.parametrize(
    "question",
    [
        # a supplier balance is a different ledger, never this read
        "كام مديونية الموردين؟",
        # both ledgers in one question: neither read answers it alone
        "مديونية العملاء والموردين عندي كام؟",
        # the balance is as-of-now; a period cannot be honoured by this read
        "مديونية العملاء الشهر ده",
        "مديونية العملاء آخر 30 يوم",
        # a reason needs the model
        "ليه مديونية العملاء زادت؟",
        # a branch is a cut this read does not make
        "مين أكتر عميل مديونية في فرع مدينة نصر",
        # no customer word at all
        "كام مديونية عندي؟",
        # a debt question that also asks about sales is not one read
        "مديونية العملاء ومبيعات النهاردة",
    ],
)
def test_the_route_declines_everything_it_cannot_answer_exactly(question: str) -> None:
    assert _routes(question) is None


def test_a_metric_question_still_takes_its_own_route() -> None:
    """The debt route must not swallow the route that already worked."""
    assert _routes("مبيعات آخر 3 أيام") == [
        {
            "name": "si_metric",
            "arguments": {"mode": "value", "metric_name": "delivered_revenue", "days": 3},
        }
    ]


def test_a_reason_word_inside_another_word_is_not_a_reason() -> None:
    """«عليه» contains «ليه». A substring check read a debt question as «why» and declined it."""
    assert _standalone("وكام عليه وكام فاضل", "ليه") is False
    assert _standalone("ليه المبيعات قلت", "ليه") is True
    # and the route depends on it: this is the target question's own wording
    assert _routes("مين أكتر عميل مديونية عندي وكام عليه") is not None
