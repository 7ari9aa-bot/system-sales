"""The numbers gate on its six critical shapes.

Every answer the owner reads must be built only from digit runs the tools
produced. These are the shapes that historically slipped through or bounced
wrongly, measured directly against `validate_answer`:

1. an exact measurement passes,
2. a list count the tools never produced is rejected,
3. a percentage passes only when its digit run is a measured fact,
4. a rounded measurement is rejected (a rounded figure is a different number),
5. Arabic-Indic digits are read as the same measurement,
6. a negative fact loses its sign — logged here as the open defect F-03.3.

The last one is written as the behaviour the gate *should* have and marked
xfail(strict=True): the day the sign is carried, this file turns red and the
marker has to come off.
"""

from __future__ import annotations

import pytest

from app.modules.ai.agents.sales_intelligence.response import (
    allowed_numbers_from_facts,
    validate_answer,
)

FACTS = {"delivered_revenue": "1112.98", "orders_placed": 3, "growth_percent": "16"}


def _allowed():
    return allowed_numbers_from_facts(FACTS)


def test_exact_measurement_passes():
    assert validate_answer("مبيعاتك المسلَّمة 1112.98 جنيه.", _allowed(), []) == []


def test_list_count_the_tools_never_produced_is_rejected():
    problems = validate_answer("عندك 5 أصناف في الكتالوج.", _allowed(), [])
    assert problems == ["free number in answer: 5"]


def test_measured_percentage_passes_and_invented_one_is_rejected():
    assert validate_answer("النمو 16% عن الفترة اللي قبلها.", _allowed(), []) == []
    assert validate_answer("النمو 23% عن الفترة اللي قبلها.", _allowed(), []) == [
        "free number in answer: 23%"
    ]


def test_rounded_measurement_is_rejected_because_it_is_a_different_number():
    # 1113 is not 1112.98; the owner asked for a measurement, not a headline.
    assert validate_answer("مبيعاتك 1113 جنيه.", _allowed(), []) == [
        "free number in answer: 1113"
    ]


def test_arabic_indic_digits_are_the_same_measurement():
    assert validate_answer("مبيعاتك ١١١٢.٩٨ جنيه.", _allowed(), []) == []


@pytest.mark.xfail(
    strict=True,
    reason="F-03.3: allowed_numbers_from_facts drops the minus, so a loss reads as a gain",
)
def test_a_negative_fact_does_not_allow_its_positive_twin():
    allowed = allowed_numbers_from_facts({"revenue_delta": "-1400"})
    assert validate_answer("الفرق -1400 جنيه.", allowed, []) == []
    assert validate_answer("الفرق 1400 جنيه.", allowed, []) == [
        "free number in answer: 1400"
    ]
