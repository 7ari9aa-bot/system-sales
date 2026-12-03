"""كل رسالة إنجليزية يقرأها صاحب المحل أو الموظف لها سطر عربي فصيح.

الحارس يمشي على مواقع الرفع في وحدات التجارة (pos، inventory، customers، expenses، settings،
reports، products) ويستخرج كل نص إنجليزي مكتوب في ``detail=`` أو ``raise …Error(`` — أي الرسالة
التي تصل في ``error.message`` — ثم يطالب بأن يكون لكل واحد منها ترجمة في
``app/core/commerce_messages.py`` أو سبب مكتوب في ``INTERNAL``.

الطفرة المثبتة: حذف ترجمة واحدة من القاموس يُسقط الاختبار بنفس الرسالة المفقودة.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.commerce_messages import INTERNAL, MESSAGES, arabic_for_commerce

_MODULES = (
    "app/modules/pos",
    "app/modules/inventory",
    "app/modules/customers",
    "app/modules/expenses",
    "app/modules/settings",
    "app/modules/reports",
    "app/modules/products",
)

#: نفس شكل مواقع الرفع: ``detail="…"`` أو ``raise XError("…")`` أو ``ValidationError("…")``.
_RAISE = re.compile(
    r'(?:detail=|ValidationError\(|HTTPException\(|raise\s+\w*(?:Error|Exception)\(\s*[fr]?["\'])'
    r'(["\']?)([^"\']{4,200})\1'
)

#: أثر الاستخراج لا رسالة: قطع من ``raise X(str(exc)) from exc`` ونهايات أسطر مقطوعة.
_ARTIFACT = re.compile(r"^(?:str\(|failure\[|\)|\s*$)")


def _is_fragment(text: str) -> bool:
    """نص مقطوع من سطر طويل: يبدأ أو ينتهي بمسافة، أو فيه قوس لم يُغلق."""
    if text != text.strip():
        return True
    return text.count("{") != text.count("}")


def _english_messages() -> list[tuple[str, str, int]]:
    """(النص الإنجليزي، الملف، السطر) لكل رسالة إنجليزية في وحدات التجارة."""
    found: list[tuple[str, str, int]] = []
    root = Path(__file__).resolve().parents[1]
    for module in _MODULES:
        base = root / module
        if not base.exists():  # pragma: no cover - الوحدة موجودة دائمًا
            continue
        for path in sorted(base.rglob("*.py")):
            if "test" in path.name:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"[\u0600-\u06FF]", line):
                    continue
                for match in _RAISE.finditer(line):
                    text = match.group(2)
                    if not re.search(r"[A-Za-z]{3,}", text):
                        continue
                    if text.startswith(("http", "SELECT", "INSERT", "UPDATE", "DELETE")):
                        continue
                    if _ARTIFACT.match(text) or _is_fragment(text):
                        continue
                    found.append((text, str(path.relative_to(root)), number))
    return found


def test_the_scan_finds_messages() -> None:
    """حارس فاضي لا يحمي: لو الاستخراج رجع صفرًا فالاختبار يفشل بدل أن يمرّ بسلام."""
    assert len(_english_messages()) > 100


def test_every_english_message_has_an_arabic_line() -> None:
    missing: list[str] = []
    for text, path, number in _english_messages():
        if text in INTERNAL:
            continue
        arabic = arabic_for_commerce(text)
        if arabic is None:
            missing.append(f"{path}:{number}  {text}")

    assert not missing, (
        "رسائل إنجليزية بلا ترجمة عربية في app/core/commerce_messages.py:\n"
        + "\n".join(sorted(set(missing)))
    )


def test_the_arabic_line_keeps_the_value_that_names_the_record() -> None:
    """الترجمة لا تبتلع المتغيّر: صاحب المحل لازم يعرف أي ماكينة أو عميل المقصود."""
    assert arabic_for_commerce("register REG-1 is not active") == "الماكينة REG-1 غير مفعّلة"
    assert arabic_for_commerce("customer C-9 not found") == "العميل C-9 غير موجود"
    assert (
        arabic_for_commerce("refund R-3 is already refunded")
        == "الاسترداد R-3 في حالة refunded بالفعل"
    )


def test_an_unmapped_message_is_reported_not_silently_english() -> None:
    assert arabic_for_commerce("a message nobody translated yet") is None


def test_every_internal_entry_states_its_reason() -> None:
    for message, reason in INTERNAL.items():
        assert reason.strip(), f"لا يوجد سبب مكتوب لاستثناء: {message}"


@pytest.mark.parametrize(
    ("english", "arabic"),
    [
        ("this drawer is held by another cashier", "هذا الدرج بيد أمين صندوق آخر"),
        ("a sale must contain at least one item", "البيعة يجب أن تحتوي صنفًا واحدًا على الأقل"),
        (
            "since and until must be YYYY-MM-DD",
            "تاريخا البداية والنهاية يجب أن يكونا بصيغة YYYY-MM-DD",
        ),
        ("expense not found", "المصروف غير موجود"),
    ],
)
def test_the_catalogue_reads_the_way_a_shop_owner_speaks(english: str, arabic: str) -> None:
    assert arabic_for_commerce(english) == arabic
    assert MESSAGES[english] == arabic
