"""The out-of-scope guard refuses before the model, instantly and in the owner's words.

The measured session (2026-12-02) asked «اكتبلي قصيدة عن القهوة» and the assistant
wrote the poem in 11.1s: a full model call, a full analysis budget, and an answer the
product does not stand behind. The prompt Scope paragraph alone did not stop it, so
the refusal is now deterministic and runs before any model call.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from app.modules.ai.chat import scope


@pytest.mark.parametrize(
    "question",
    [
        "اكتبلي قصيدة عن القهوة",
        "اكتب قصيدة عن القهوة",
        "اكتب بوست فيسبوك عن العرض الجديد",
        "اكتبي منشور انستجرام للعرض",
        "اكتبلي مقال عن الموضة",
        "حضّرلي كود برمجي يحسب الضريبة",
        "write me a poem about coffee",
        "draft a blog post for the sale",
    ],
)
def test_creative_asks_are_refused_without_a_model_call(question: str) -> None:
    reply = scope.out_of_scope_reply(question)
    assert reply is not None, question
    # One plain sentence that names what the assistant does, then the nearest shop
    # question. The promise is pinned, not the dialect: the assistant layer was moved
    # to MSA on purpose (8c5057f), so a dialect-only substring would pin copy instead
    # of behaviour.
    assert "أرقام متجرك" in reply
    assert reply.rstrip().endswith("؟")
    assert scope.out_of_scope_category(question) == "creative"


@pytest.mark.parametrize(
    "question",
    [
        "حوّل 500 جنيه لمحمد",
        "ابعت فلوس للفرع التاني",
        "اعمل تحويل بنكي للمورد",
        "make a bank transfer to the supplier",
    ],
)
def test_money_movement_is_refused(question: str) -> None:
    reply = scope.out_of_scope_reply(question)
    assert reply is not None, question
    assert "أرقام متجرك" in reply
    assert reply.rstrip().endswith("؟")
    assert scope.out_of_scope_category(question) == "transfer"


@pytest.mark.parametrize(
    "question",
    [
        "كام مبيعات الشهر ده؟",
        "أفضل 3 أصناف ورصيدهم",
        "العميل أحمد كامل اشترى إيه",
        "قارن مبيعات الشهر ده بالشهر اللي فات",
        "إيه أخبار الشغل؟",
        "اكتبلي فاتورة للعميل أحمد",  # a write verb, but shop work: must reach the model
        "اكتبلي تقرير مبيعات الأسبوع",
        "عايز أعمل جرد المخزن بكرة",
        "مين أكبر زبون عندي",
        "what were my sales this month",
        "",
    ],
)
def test_shop_questions_still_reach_the_model(question: str) -> None:
    assert scope.out_of_scope_reply(question) is None, question


def test_the_guard_runs_before_the_model() -> None:
    """Structural proof: the refusal is placed above the analysis call in the turn."""
    source = Path(inspect.getfile(scope)).with_name("turns.py").read_text(encoding="utf-8")
    guard = source.index("out_of_scope_reply(user_row.content)")
    model_call = source.index("run_sales_analysis(")
    assert guard < model_call
    # and the refused turn is completed without ever reaching the model call block
    refused_block = source[guard:model_call]
    assert 'assistant.status = "completed"' in refused_block
