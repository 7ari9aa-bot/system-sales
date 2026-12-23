"""Arabic size/colour resolver — one shelf axis, every spelling of it.

A variant's ``option_values`` may store ``{"size": "L", "color": "black"}``
(the product form), ``{"المقاس": "لارج", "اللون": "أسود"}`` (the matrix /
an import), or any mixture. A customer — and therefore the model calling
``search_catalog`` — names the axis and the value in Arabic: المقاس:
لارج، اللون: الأسود. Exact JSONB containment between those two worlds
matched nothing, so the agent told customers a stocked size did not
exist. This module is the one place that knows the equivalences:

* axis keys: size/المقاس/مقاس and color/colour/اللون/لون, any case;
* size values: لارج = L = large, اكس لارج = XL, دبل اكس = XXL, Arabic-Indic
  digits (٣٢ = 32), 2XL = XXL;
* colour values: الأسود = سوداء = black, بينك = وردي = pink, موف = بنفسجي,
  plus hamza/ة/ال spelling variants of any colour word.

``*_value_variants`` returns every stored spelling one requested value
may appear as (lowercased, for a ``lower(trim(stored)) IN (...)`` check);
whole-value only, so size L never admits XL. ``canonical_*`` collapses a
value to one form for comparing a label a reply mentioned against the
label a tool returned.
"""

from __future__ import annotations

import re

_MARKS = "ًٌٍَُِّْٰـ"
_MARKS_TABLE = {ord(c): None for c in _MARKS}
_FOLD = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و", "چ": "ج"}
)
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

SIZE_KEYS = ("المقاس", "مقاس", "size", "Size", "SIZE")
COLOR_KEYS = ("اللون", "لون", "color", "colour", "Color", "Colour", "COLOR", "COLOUR")
_SIZE_KEY_SET = frozenset(k.lower() for k in SIZE_KEYS)
_COLOR_KEY_SET = frozenset(k.lower() for k in COLOR_KEYS)


def axis_for_key(key: object) -> str | None:
    """``"size"`` / ``"color"`` for an axis key in any spelling, else None."""
    lowered = str(key).strip().lower()
    if lowered in _SIZE_KEY_SET:
        return "size"
    if lowered in _COLOR_KEY_SET:
        return "color"
    return None


def fold_axis_value(value: object) -> str:
    """Comparison form: hamza/ة/ى folded, digits ASCII, ال dropped, lower."""
    folded = str(value).strip().translate(_MARKS_TABLE).translate(_FOLD).translate(_DIGITS).lower()
    folded = re.sub(r"[\s\-_]+", " ", folded).strip()
    if folded.startswith("ال") and len(folded) > 4:
        folded = folded[2:]
    return folded


# Each group: every spelling of one size. First entry is the canonical label.
_SIZE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("xxxs", "3xs"),
    ("xxs", "2xs", "اكس اكس سمول", "دبل اكس سمول"),
    ("xs", "اكس سمول", "اكس صغير", "extra small", "x small"),
    ("s", "سمول", "small", "صغير"),
    ("m", "ميديم", "ميديوم", "medium", "وسط"),
    ("l", "لارج", "large", "كبير"),
    ("xl", "اكس لارج", "اكسلارج", "x large", "extra large", "1xl"),
    ("xxl", "2xl", "دبل اكس", "دبل اكس لارج", "اتنين اكس"),
    ("xxxl", "3xl", "تلاته اكس", "ثلاثه اكس"),
    ("xxxxl", "4xl", "اربعه اكس"),
)
_SIZE_CANON: dict[str, str] = {}
_SIZE_VARIANTS: dict[str, tuple[str, ...]] = {}
for _group in _SIZE_GROUPS:
    for _word in _group:
        _SIZE_CANON[fold_axis_value(_word)] = _group[0]
    _SIZE_VARIANTS[_group[0]] = _group

# Each group: every spelling of one colour (Arabic masculine/feminine,
# Egyptian name, English). First entry is the canonical label.
_COLOR_GROUPS: tuple[tuple[str, ...], ...] = (
    ("اسود", "سوداء", "سودا", "black"),
    ("ابيض", "بيضاء", "بيضا", "white"),
    ("احمر", "حمراء", "حمرا", "red"),
    ("ازرق", "زرقاء", "زرقا", "blue"),
    ("اخضر", "خضراء", "خضرا", "green"),
    ("اصفر", "صفراء", "صفرا", "yellow"),
    ("رمادي", "رصاصي", "gray", "grey"),
    ("بني", "brown"),
    ("بيج", "beige"),
    ("وردي", "بينك", "pink"),
    ("بنفسجي", "موف", "purple", "violet"),
    ("برتقالي", "orange"),
    ("كحلي", "navy"),
    ("زيتي", "olive"),
    ("عنابي", "نبيتي", "burgundy", "maroon", "wine"),
    ("ذهبي", "دهبي", "gold", "golden"),
    ("فضي", "silver"),
    ("سماوي", "لبني", "sky", "sky blue", "light blue"),
    ("تركوازي", "فيروزي", "turquoise"),
    ("كريمي", "cream", "اوف وايت", "off white", "off-white"),
    ("خردلي", "مسترده", "mustard"),
    ("جملي", "camel"),
    ("كاشمير", "cashmere"),
    ("فوشيا", "fuchsia", "magenta"),
    ("خوخي", "peach"),
    ("نعناعي", "mint"),
    ("ليموني", "lime"),
)
_COLOR_CANON: dict[str, str] = {}
_COLOR_VARIANTS: dict[str, tuple[str, ...]] = {}
for _group in _COLOR_GROUPS:
    for _word in _group:
        _COLOR_CANON[fold_axis_value(_word)] = _group[0]
    _COLOR_VARIANTS[_group[0]] = _group


def canonical_size(value: object) -> str:
    folded = fold_axis_value(value)
    return _SIZE_CANON.get(folded, folded)


def canonical_color(value: object) -> str:
    folded = fold_axis_value(value)
    return _COLOR_CANON.get(folded, folded)


def _spelling_variants(value: str) -> set[str]:
    """Stored spellings of one word: ال-prefixed, ة/ه and hamza variants."""
    variants = {value}
    if value and "؀" <= value[0] <= "ۿ":
        variants.add("ال" + value)
        if value.endswith("ه"):
            variants.add(value[:-1] + "ة")
            variants.add("ال" + value[:-1] + "ة")
        if value.endswith("ي"):
            variants.update({value + "ه", value + "ة", "ال" + value + "ه", "ال" + value + "ة"})
        if value[0] == "ا":
            for hamza in ("أ", "إ", "آ"):
                variants.add(hamza + value[1:])
                variants.add("ال" + hamza + value[1:])
    return variants


def size_value_variants(value: object) -> tuple[str, ...]:
    """Every stored spelling of one requested size, lowercased."""
    canonical = canonical_size(value)
    group = _SIZE_VARIANTS.get(canonical, (fold_axis_value(value),))
    out: set[str] = {str(value).strip().lower()}
    for word in group:
        out.update(_spelling_variants(fold_axis_value(word)))
        out.add(word.lower())
    return tuple(sorted(v for v in out if v))


def color_value_variants(value: object) -> tuple[str, ...]:
    """Every stored spelling of one requested colour, lowercased."""
    canonical = canonical_color(value)
    group = _COLOR_VARIANTS.get(canonical, (fold_axis_value(value),))
    out: set[str] = {str(value).strip().lower()}
    for word in group:
        out.update(_spelling_variants(fold_axis_value(word)))
        out.add(word.lower())
    return tuple(sorted(v for v in out if v))


def axis_value_variants(axis: str, value: object) -> tuple[str, ...]:
    return size_value_variants(value) if axis == "size" else color_value_variants(value)


def axis_keys(axis: str) -> tuple[str, ...]:
    return SIZE_KEYS if axis == "size" else COLOR_KEYS
