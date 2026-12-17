"""كل رسالة يقرأها صاحب المحل أو الموظف بالفصحى، لا بالعامية المصرية.

قرار المالك (2026-12-03): «كل رسالة تبقى بالفصحى». الرسائل دي مكتوبة بالكود لا بالموديل، فما
فيهاش مجال للتفسير: إما الكلمة بالفصحى أو لأ. الحارس بيقرا الرسائل من مصادرها نفسها (لا من نسخة
مكررة) ويفشل لو ظهرت كلمة عامية، فأي رسالة جديدة بترجع بالعامية بتفشل قبل الدفع.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.modules.ai.budget import AIBudgetExhaustedError
from app.modules.ai.chat.turns import _owner_facing_failure
from app.modules.ai.routers.owner_memory import _MESSAGES

# كلمات ما بتبانش في فصحى مكتوبة: كل واحدة منها علامة عامية مصرية.
_COLLOQUIAL = (
    "مش",
    "ده",
    "دي",
    "بتاع",
    "بتاعة",
    "دلوقتي",
    "عشان",
    "لسه",
    "مفيش",
    "حاجة",
    "بيحمّل",
    "دوس",
    "فاضل",
    "أيوه",
    "هت",
    "بتت",
    "بتشوف",
    "ويتحسب",
    "زي",
    "كمان",
    "النهاردة",
    "إيه",
    "فين",
    "مقدرتش",
    "اتنسخ",
    "بجهّز",
    "بحلّل",
    "بسمعك",
    "اتكلم",
    "قولي",
    "شغّلها",
    "بعدين",
    "خلاص",
    "بقى",
    "كده",
    "اللي",
    "مينفعش",
    "مالوش",
    "مالهاش",
    "ملهاش",
    "محدش",
    "بيبقى",
    "بيتكلم",
    "هيبقى",
    "هيتكلم",
    "هتوصل",
    "بيتّها",
    "بيتها",
    "اتضاف",
    "اتضافت",
    "اتغيرت",
    "اتمسحت",
    "اتسلّم",
    "اتسلم",
    "اتشالت",
    "اتوقف",
    "اتوقفت",
    "اتسجّل",
    "اتسجل",
    "اتقفلت",
    "اتفتح",
    "اتباعت",
    "اتبعتها",
    "اترد",
    "اتجابت",
    "هيوصل",
    "هيوصله",
    "ينفعش",
    "تاني",
    "تانى",
    "ازاي",
    "ليه",
    "بتوع",
    "بتوعه",
    "عايز",
    "عايزة",
    "محتاجة",
    "الكاش",
)

# حرف عربي مع تشكيله: حدود الكلمة لازم تشمله، وإلا «أكّده» تتحسب «ده».
_WORD = r"[\u0621-\u064A\u064B-\u0652]"
_MARKERS = [re.compile(rf"(?<!{_WORD}){w}(?!{_WORD})") for w in _COLLOQUIAL]

# المبني للمجهول بالعامية (اتفتح) مقابل الفصحى (فُتح). فيه أسماء فصحى بتبدأ بـ«ات» فبتتفلتر.
_PASSIVE = re.compile(rf"(?<!{_WORD})ات{_WORD}{{2,}}(?!{_WORD})")
_FUSHA_AT = {
    "اتحاد",
    "اتصال",
    "اتفاق",
    "اتجاه",
    "اتساع",
    "انتشار",
    "انتظام",
    "اتقان",
    "اتمام",
    "انتقال",
    "انطباق",
    "انخفاض",
    "اترك",
    "اتركه",
    "اتاوة",
    "اتوبيس",
    "انتباه",
    "انتهاء",
    "انتظار",
    "اتنين",
    "اتصل",
    "اتبع",
    "اتركها",
    "اتمنى",
    "اتُّخذ",
    "اتُّخذت",
}
# نفي عامي: «ما … ش» — الفصحى «لم …» أو «ما …».
_NEG = re.compile(rf"(?<!{_WORD})ما\s*{_WORD}{{2,}}ش(?!{_WORD})")

# نصوص عامة (تسويق/مقالات) مش شاشة يقرأها صاحب المحل أو الموظف، ومستثناة بقرار مكتوب.
# وsettingsSearchIndex فيه كلمات توقف لبحث الإعدادات: كلمات يكتبها صاحب المحل في بحثه
# («عايز أغيّر الباسورد») لا نصوص معروضة له؛ تحويلها لفصحى يكسر مطابقة بحثه بالعامية.
_UI_EXCLUDED_DIRS = (
    "frontend/src/lib/blog/",
    "frontend/src/components/settings/redesign/settingsSearchIndex.js",
)

# مسارات الـAPI اللي رسائلها بتوصل للمستخدم في الشاشات.
_API_MODULES = (
    "pos",
    "inventory",
    "customers",
    "expenses",
    "settings",
    "reports",
    "products",
    "marketing",
)
# Bakeoff cases are merchant-style Egyptian captions kept as scoring
# reference material (activation/bakeoff.py docstring), never copy the
# owner reads; everything else in marketing is owner-facing and scanned.
_API_EXCLUDED = ("backend/app/modules/marketing/activation/bakeoff.py",)
_WORD = r"[\u0621-\u064A\u064B-\u0652]"
_MARKERS = [re.compile(rf"(?<!{_WORD}){w}(?!{_WORD})") for w in _COLLOQUIAL]


def _colloquial_hits(text: str) -> list[str]:
    hits = [m.group(0) for rx in _MARKERS for m in [rx.search(text)] if m]
    hits += [m.group(0) for m in _PASSIVE.finditer(text) if m.group(0) not in _FUSHA_AT]
    hits += [m.group(0) for m in _NEG.finditer(text)]
    return hits


def _backend_messages() -> dict[str, str]:
    # Canned memory replies are gone (memory is a brain tool now); the
    # remaining code-written owner messages are the budget failure and the
    # memory API's own messages.
    messages = {
        "budget": _owner_facing_failure(AIBudgetExhaustedError("x")).message,
    }
    messages.update({f"memory_api.{k}": v for k, v in _MESSAGES.items()})
    return messages


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _ui_messages() -> dict[str, str]:
    """كل رسالة عربية في الواجهة: ملف الترجمة كامل + النصوص المكتوبة جوه الشاشات."""
    root = Path(__file__).resolve().parents[2]
    source = (root / "frontend/src/lib/i18n/ar.js").read_text(encoding="utf-8")
    rows = re.findall(r'^\s*"([^"]+)":\s*"((?:[^"\\]|\\.)*)"', source, re.M)
    assert len(rows) > 1500, "ملف الترجمة ما اتقريش صح — الحارس بيفحص نفسه الأول"
    messages = {f"ar.js:{key}": value for key, value in rows}

    scanned = 0
    for path in sorted((root / "frontend/src").rglob("*")):
        if path.suffix not in {".js", ".jsx", ".ts", ".tsx"} or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if "/i18n/" in rel or ".test." in rel or rel.startswith(_UI_EXCLUDED_DIRS):
            continue
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for literal in re.findall(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'', text):
            value = literal[0] or literal[1]
            if value and re.search(r"[\u0600-\u06FF]", value):
                messages[f"{rel}:{value[:32]}"] = value
                scanned += 1
        for node in re.findall(r">([^<>{}]{2,200})<", text):
            if re.search(r"[\u0600-\u06FF]", node):
                messages[f"{rel}>text:{node.strip()[:32]}"] = node.strip()
                scanned += 1
    assert scanned > 500, "ملفات الشاشات ما اتقريتش صح — الحارس بيفحص نفسه الأول"
    return messages


def _api_messages() -> dict[str, str]:
    """رسائل الـAPI العربية من ملفات المسارات نفسها، لا من نسخة مكررة."""
    root = Path(__file__).resolve().parents[2]
    modules = root / "backend/app/modules"
    messages: dict[str, str] = {}
    for name in _API_MODULES:
        for path in sorted((modules / name).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if rel in _API_EXCLUDED:
                continue
            text = _strip_comments(path.read_text(encoding="utf-8"))
            for literal in re.findall(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'', text):
                value = literal[0] or literal[1]
                if value and re.search(r"[\u0600-\u06FF]", value):
                    messages[f"{rel}:{value[:32]}"] = value
    assert len(messages) > 100, "رسائل الـAPI ما اتقريتش صح — الحارس بيفحص نفسه الأول"
    return messages


@pytest.mark.parametrize("source", ["backend", "ui", "backend_api"])
def test_every_owner_facing_message_is_fusha(source: str) -> None:
    if source == "backend":
        messages = _backend_messages()
    elif source == "ui":
        messages = _ui_messages()
    else:
        messages = _api_messages()

    offenders = {name: _colloquial_hits(text) for name, text in messages.items()}
    offenders = {k: v for k, v in offenders.items() if v}

    assert not offenders, "رسائل بالعامية لازم تتحول لفصحى: " + repr(offenders)


def test_the_guard_can_actually_see_the_messages() -> None:
    """حارس بيدور في الفراغ بيفضل أخضر مهما كتبت: لازم يشوف رسائل فعلية."""
    backend = _backend_messages()
    assert any(k.startswith("memory_api.") for k in backend)
    assert "budget" in backend
    ui = _ui_messages()
    assert len(ui) > 2000, f"الواجهة اتقريت ناقصة: {len(ui)}"
    assert any(k.startswith("ar.js:pos.") for k in ui)
    assert any(k.startswith("frontend/src/cashier/") for k in ui)
    api = _api_messages()
    assert any("/settings/registry.py" in k for k in api), "رسائل إعدادات المحل ما اتقريتش"
    assert any("/marketing/chat_control.py" in k for k in api), "رسائل التسويق ما اتقريتش"
    # النص العامي المرفوع من الشاشات بيتمسك، والفصحى اللي فيها حروف شبه العلامات ما بتتمسكش.
    assert _colloquial_hits("الدرج اتفتح — وردية موفقة.")
    assert _colloquial_hits("اتحدّثت الصورة الشخصية.")
    assert not _colloquial_hits("بريدك غير مؤكد. أكّده من رسالة البريد")
    assert not _colloquial_hits("امسح الفلاتر لعرض كل النتائج")
    assert _colloquial_hits("الرسالة ما تبدأش بمتغيّر")
    assert not _colloquial_hits("بيانات العميل وبياناته محفوظة")
    assert not _colloquial_hits("الشركة المتحدة للاتصالات")
    # ولا كلمة عامية معروفة تفوّت: الحارس بيطابق الكلمة المستقلة بس، مش جوه كلمة.
    assert _colloquial_hits("ده الرد مش جاهز")
    assert _colloquial_hits("بتشوف 0–0 من النتائج")
    assert _colloquial_hits("سجّل أول توريد ليدخل المخزن ويتحسب في تكلفة الأصناف")
    assert not _colloquial_hits("سجّل أول توريد ليدخل المخزن ويُحتسب في تكلفة الأصناف")
    assert _colloquial_hits("المساعد بيتكلم بصيغة المؤنث")
    assert _colloquial_hits("المساعد هيتكلم بصيغة المذكر")
    assert not _colloquial_hits("المساعد يتحدث بصيغة المؤنث")
    assert not _colloquial_hits("زيادة المخزون مطلوبة")
