"""خصائص الملابس اللي ليها معنى: تتحقق قبل الحفظ بدل ما تفضل JSONB حر.

التقرير (القسم 20) لاحظ إن الخامة والموسم كانوا نص حر في العمود، وكل حاجة تانية (تركيب
الألياف، العناية، الـFit، نوع القماش، الكولكشن، بلد المنشأ) كانت بتتخزن في ``attributes``
كـJSONB من غير أي تحقق — يعني "قطن 70% بوليستر 40%" و"مصر" و"fit: whatever" كلهم بيعدّوا.
الوحدة دي هي الحاجز: قوائم مغلقة للنصوص اللي ليها قاموس (Fit، نوع القماش، رموز العناية)،
وتحقق حسابي لتركيب الألياف (المجموع 100%)، وتطبيع لبلد المنشأ (ISO 3166-1 alpha-2).
"""

from __future__ import annotations

import re
from typing import Any

#: القَصّة: كلمات الموضة المتفق عليها، مش أي نص.
FITS: frozenset[str] = frozenset(
    {
        "slim",
        "regular",
        "relaxed",
        "oversized",
        "straight",
        "skinny",
        "bootcut",
        "a_line",
        "boxy",
    }
)

#: نوع القماش: بنية الخامة، مش اسمها (الاسم في material).
FABRIC_TYPES: frozenset[str] = frozenset(
    {
        "woven",
        "knit",
        "jersey",
        "denim",
        "twill",
        "fleece",
        "corduroy",
        "lace",
        "leather",
        "other",
    }
)

#: رموز العناية القياسية (ISO 3758) بأسماء مقروءة، مش أيقونات.
CARE_CODES: frozenset[str] = frozenset(
    {
        "wash_30",
        "wash_40",
        "wash_60",
        "hand_wash",
        "do_not_wash",
        "bleach_allowed",
        "do_not_bleach",
        "iron_low",
        "iron_medium",
        "do_not_iron",
        "tumble_dry",
        "do_not_tumble_dry",
        "dry_clean",
        "do_not_dry_clean",
    }
)

MAX_FIBERS = 6
MAX_CARE_CODES = 8
FIBER_NAME_MAX_LENGTH = 40
COLLECTION_MAX_LENGTH = 40
_COUNTRY = re.compile(r"^[A-Z]{2}$")
#: الألياف بتتكتب "Cotton" و"cotton" و" COTTON " وقصدها واحد.
_SPACE = re.compile(r"\s+")


def _text(value: Any, *, field: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    cleaned = _SPACE.sub(" ", value).strip()
    if not cleaned:
        raise ValueError(f"{field} must not be empty")
    if len(cleaned) > max_length:
        raise ValueError(f"{field} must be at most {max_length} characters")
    return cleaned


def _key(value: str) -> str:
    return value.casefold()


def validate_fiber_composition(value: Any) -> list[dict[str, Any]]:
    """تركيب الألياف: كل خامة بنسبتها، والمجموع لازم يكون 100%.

    القاعدة اللي بيموت عليها الملابس فعلاً: لو القطن 70 والبوليستر 20 يبقى فيه 10% ضايعة.
    الرفض هنا أرخص من إعادة استلام شحنة اتكتب عليها غلط.
    """
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("fiber_composition must be a list of {fiber, percent}")
    if len(value) > MAX_FIBERS:
        raise ValueError(f"fiber_composition accepts at most {MAX_FIBERS} fibers")
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = 0.0
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("each fiber_composition entry must be {fiber, percent}")
        fiber = _text(item.get("fiber"), field="fiber", max_length=FIBER_NAME_MAX_LENGTH)
        percent = item.get("percent")
        if isinstance(percent, bool) or not isinstance(percent, (int, float)):
            raise ValueError(f"percent for {fiber!r} must be a number")
        percent = float(percent)
        if not 0 < percent <= 100:
            raise ValueError(f"percent for {fiber!r} must be above 0 and at most 100")
        if _key(fiber) in seen:
            raise ValueError(f"fiber {fiber!r} is listed twice")
        seen.add(_key(fiber))
        total += percent
        cleaned.append({"fiber": fiber, "percent": round(percent, 2)})
    if cleaned and abs(total - 100.0) > 0.01:
        raise ValueError(f"fiber percentages must add up to 100, they add up to {round(total, 2)}")
    return cleaned


def validate_care_codes(value: Any) -> list[str]:
    """رموز العناية من القائمة المغلقة، بلا تكرار، وبترتيب إدخال المالك."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("care_codes must be a list of codes")
    if len(value) > MAX_CARE_CODES:
        raise ValueError(f"care_codes accepts at most {MAX_CARE_CODES} codes")
    cleaned: list[str] = []
    for raw in value:
        code = _text(raw, field="care code", max_length=32).lower()
        if code not in CARE_CODES:
            raise ValueError(f"unknown care code {code!r}, known: {sorted(CARE_CODES)}")
        if code not in cleaned:
            cleaned.append(code)
    return cleaned


def validate_choice(value: Any, *, allowed: frozenset[str], field: str) -> str | None:
    """قيمة من قاموس مغلق، أو NULL لو مش مسجّلة."""
    if value is None:
        return None
    code = _text(value, field=field, max_length=32).lower()
    if code not in allowed:
        raise ValueError(f"{field} must be one of {sorted(allowed)}, got {code!r}")
    return code


def validate_collection(value: Any) -> str | None:
    """الكولكشن اسم بيسميه المحل (Ramadan 26، Back to School)، زي الموسم بالظبط."""
    if value is None:
        return None
    return _text(value, field="collection", max_length=COLLECTION_MAX_LENGTH)


def validate_country_of_origin(value: Any) -> str | None:
    """بلد المنشأ بكود ISO 3166-1 alpha-2 بحروف كبيرة: EG مش Egypt.

    ده اللي بيتطبع على البطاقة الجمركية وبندخل بيه التقارير، فالتطبيع جزء من التحقق.
    """
    if value is None:
        return None
    cleaned = _text(value, field="country_of_origin", max_length=64).upper()
    if not _COUNTRY.match(cleaned):
        raise ValueError(
            "country_of_origin must be a two-letter ISO 3166-1 alpha-2 code such as EG, "
            f"got {cleaned!r}"
        )
    return cleaned


def structured_attributes(
    *,
    fiber_composition: Any = None,
    care_codes: Any = None,
    fit: Any = None,
    fabric_type: Any = None,
    collection: Any = None,
    country_of_origin: Any = None,
) -> dict[str, Any]:
    """كل الخصائص مرة واحدة، متحقَّق منها، وجاهزة للكتابة على الصف."""
    return {
        "fiber_composition": validate_fiber_composition(fiber_composition),
        "care_codes": validate_care_codes(care_codes),
        "fit": validate_choice(fit, allowed=FITS, field="fit"),
        "fabric_type": validate_choice(fabric_type, allowed=FABRIC_TYPES, field="fabric_type"),
        "collection": validate_collection(collection),
        "country_of_origin": validate_country_of_origin(country_of_origin),
    }
