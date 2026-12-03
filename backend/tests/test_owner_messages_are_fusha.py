"""كل رسالة يقرأها صاحب المحل في طبقة المساعد بالفصحى، لا بالعامية.

قرار المالك (2026-12-03): «كل رسالة تبقى بالفصحى». الرسائل دي مكتوبة بالكود لا بالموديل، فما
فيهاش مجال للتفسير: إما الكلمة بالفصحى أو لأ. الحارس بيقرا الرسائل من مصادرها نفسها (لا من نسخة
مكررة) ويفشل لو ظهرت كلمة عامية، فأي رسالة جديدة بترجع بالعامية بتفشل قبل الدفع.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.modules.ai.agents.sales_intelligence.response import _SAFE_HEADER
from app.modules.ai.budget import AIBudgetExhaustedError
from app.modules.ai.chat.scope import _REFUSALS
from app.modules.ai.chat.turns import _owner_facing_failure
from app.modules.ai.owner_memory_chat import _HEAD, _OFF_HEAD, _WHY_NOT
from app.modules.ai.routers.owner_memory import _MESSAGES

# كلمات ما بتبانش في فصحى مكتوبة: كل واحدة منها علامة عامية مصرية.
_COLLOQUIAL = (
    "مش", "ده", "دي", "بتاع", "بتاعة", "دلوقتي", "عشان", "لسه", "مفيش", "حاجة",
    "بيحمّل", "جرّب", "دوس", "فاضل", "أيوه", "هت", "بتت", "زي", "كمان", "النهاردة",
    "إيه", "فين", "مقدرتش", "اتنسخ", "بجهّز", "بحلّل", "بسمعك", "اتكلم", "اقفل",
    "قولي", "شغّلها", "امسح", "الأول", "بعدين", "خلاص", "بقى", "كده", "اللي",
)
_MARKERS = [re.compile(rf"(?<![\u0621-\u064A]){w}(?![\u0621-\u064A])") for w in _COLLOQUIAL]


def _colloquial_hits(text: str) -> list[str]:
    return [m.group(0) for rx in _MARKERS for m in [rx.search(text)] if m]


def _backend_messages() -> dict[str, str]:
    messages = {
        "safe_header": _SAFE_HEADER,
        "budget": _owner_facing_failure(AIBudgetExhaustedError("x")).message,
        "memory_head": _HEAD,
        "memory_off_head": _OFF_HEAD,
    }
    messages.update({f"refusal.{k}": v for k, v in _REFUSALS.items()})
    messages.update({f"memory_api.{k}": v for k, v in _MESSAGES.items()})
    messages.update({f"memory_chat.{k}": v for k, v in _WHY_NOT.items()})
    return messages


def _ui_messages() -> dict[str, str]:
    """قيم مفاتيح شاشة المساعد والذاكرة في ملف الترجمة العربي."""
    root = Path(__file__).resolve().parents[2]
    source = (root / "frontend/src/lib/i18n/ar.js").read_text(encoding="utf-8")
    rows = re.findall(r'"(salesAssistant\.[^"]+|memory\.[^"]+|voice\.[^"]+)":\s*"([^"]*)"', source)
    assert len(rows) > 60, "ملف الترجمة ما اتقريش صح — الحارس بيفحص نفسه الأول"
    messages = dict(rows)
    # نصوص الحالات المكتوبة داخل شاشة المكالمة نفسها (لا في ملف الترجمة).
    for name in ("frontend/src/voice/browserCall.js", "frontend/src/voice/VoiceScreen.jsx"):
        text = (root / name).read_text(encoding="utf-8")
        for literal in re.findall(r'"([^"\n]*[\u0600-\u06FF][^"\n]*)"', text):
            messages[f"{name}:{literal[:24]}"] = literal
    return messages


@pytest.mark.parametrize("source", ["backend", "ui"])
def test_every_owner_facing_message_is_fusha(source: str) -> None:
    messages = _backend_messages() if source == "backend" else _ui_messages()

    offenders = {name: _colloquial_hits(text) for name, text in messages.items()}
    offenders = {k: v for k, v in offenders.items() if v}

    assert not offenders, "رسائل بالعامية لازم تتحول لفصحى: " + repr(offenders)


def test_the_guard_can_actually_see_the_messages() -> None:
    """حارس بيدور في الفراغ بيفضل أخضر مهما كتبت: لازم يشوف رسائل فعلية."""
    backend = _backend_messages()
    assert "refusal.creative" in backend
    assert "budget" in backend
    assert len(_ui_messages()) > 90
    # ولا كلمة عامية معروفة تفوّت: الحارس بيطابق الكلمة المستقلة بس، مش جوه كلمة.
    assert _colloquial_hits("ده الرد مش جاهز")
    assert not _colloquial_hits("زيادة المخزون مطلوبة")
