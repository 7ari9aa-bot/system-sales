"""رسالة التحقق اللي بيقرأها المستخدم عربية فصيحة، والآلة تفضل تفهم إنجليزي.

FastAPI/pydantic بيولّدوا رسائل إنجليزي (Field required، Input should be a valid integer).
الشاشة بتعرض ``error.message`` لصاحب المحل، فالسطر البشري بيتترجم؛ ``detail`` المنظّم يفضل
إنجليزي زي ما هو، و``code`` ما بيتغيّرش، فأي عميل بيبدّل على الكود ما بيتأثرش.
"""

from __future__ import annotations

import re

import pytest

from app.core.errors import ValidationError
from app.main import _arabic_validation_message, _field_error_message

_ARABIC = re.compile(r"[\u0600-\u06FF]")


def test_a_required_field_says_so_in_arabic_with_an_arabic_field_name() -> None:
    message = _field_error_message([{"loc": ("body", "name"), "msg": "Field required"}])

    assert _ARABIC.search(message), message
    assert "الاسم" in message
    assert "name" not in message, "raw English field names never reach the owner"
    assert "Field required" not in message


def test_an_invalid_email_names_the_field_in_arabic() -> None:
    # The live finding: «حقل email: قيمة غير مقبولة».
    message = _field_error_message(
        [{"loc": ("body", "email"), "msg": "Input should be a valid email address"}]
    )
    assert message == "حقل البريد الإلكتروني: قيمة غير مقبولة", message


def test_an_unknown_field_never_leaks_its_raw_name() -> None:
    message = _field_error_message(
        [{"loc": ("body", "some_internal_field"), "msg": "Field required"}]
    )
    assert "some_internal_field" not in message
    assert _ARABIC.search(message)


def test_nested_hours_errors_name_the_day_in_arabic() -> None:
    message = _field_error_message(
        [
            {
                "loc": ("body", "hours", "sat"),
                "msg": "Value error, اليوم المفتوح يحتاج وقت فتح ووقت إغلاق معًا",
            }
        ]
    )
    assert "ساعات العمل" in message and "يوم السبت" in message
    assert "sat" not in message and "hours" not in message


def test_a_bad_integer_names_the_parameter_and_the_reason_in_arabic() -> None:
    message = _field_error_message(
        [
            {
                "loc": ("query", "limit"),
                "msg": "Input should be a valid integer, unable to parse string",
            }
        ]
    )

    assert "limit" not in message
    assert "عددًا صحيحًا" in message
    assert "Input should" not in message


def test_several_field_errors_read_as_one_arabic_sentence() -> None:
    message = _field_error_message(
        [
            {"loc": ("body", "category_id"), "msg": "Field required"},
            {"loc": ("body", "amount"), "msg": "Input should be a valid number"},
        ]
    )

    assert "category_id" not in message and "amount" not in message
    assert "الفئة" in message and "المبلغ" in message
    assert message.count("؛") >= 1, message


def test_an_unknown_english_message_never_leaks_to_the_owner() -> None:
    message = _field_error_message([{"loc": ("body", "x"), "msg": "weird internal message"}])
    assert _ARABIC.search(message), message
    assert "weird" not in message


def test_an_arabic_message_from_a_route_passes_through_untouched() -> None:
    text = "الوسيط business_date مطلوب بصيغة YYYY-MM-DD."
    assert _field_error_message(text) == text
    assert _field_error_message([{"loc": ("query", "business_date"), "msg": text}]).endswith(text)


def test_the_machine_code_is_unchanged() -> None:
    assert ValidationError.code == "validation_error"


@pytest.mark.parametrize(
    ("english", "arabic"),
    [
        ("Field required", "حقل مطلوب"),
        ("Input should be a valid boolean", "قيمة منطقية"),
        ("Input should be a valid UUID, invalid length: found 9", "معرّفًا صحيحًا"),
    ],
)
def test_the_mapping_covers_the_messages_measured_live(english: str, arabic: str) -> None:
    assert arabic in _arabic_validation_message(english)
