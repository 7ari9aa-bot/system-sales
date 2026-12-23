"""Spelled Arabic numerals — the numbers digit-only gates cannot see.

Both agents answer in Arabic, and a model that wants to state a figure no
tool measured does not have to use digits: «سعره خمسمية جنيه» carries the
same claim as «500» and walked past every numeral gate, which only ever
read digit runs. This module reads the spelled forms (Egyptian first —
the shops' dialect — plus the MSA spellings) back into values so the
customer grounding controller and the owner-assistant gate can hold a
spelled figure to exactly the same evidence as a digit one.

Scope, deliberately: cardinals up to billions, compounds joined by «و»
(ألف وخمسمية وخمسة وعشرين = 1525), the scale pairs (تلاتة آلاف، عشرين
ألف، مية ألف) and the teen pairs (خمسة عشر). NOT ordinals (الأول is a
position, not a measurement), NOT fractions (نص/ربع are linguistic), and
NOT dual nouns (يومين/شهرين stay on the analytics allowlist's terms).

Ambiguous words are not numbers by themselves: «مية» is water until a
money/count context makes it 100, «واحد» is a pronoun until a count
context makes it 1, and bare «ست» is a lady until a count noun follows.
A standalone ambiguous token only counts with that context (or an
attached بـ: «بمية»); inside a compound (مية وخمسين، واحد وعشرين) the
reading is unambiguous and always counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_MARKS = "ًٌٍَُِّْٰـ"
_MARKS_TABLE = {ord(c): None for c in _MARKS}
_FOLD = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و"}
)
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TOKEN_RE = re.compile(r"[^\s،,؛;.!؟?()«»\"'“”|/\\]+")
_EDGE = "«»\"'()[]{}<>،,؛;.!؟?-–—:*"


def normalize_arabic_token(token: str) -> str:
    """One token in the comparison form every Arabic reader here shares."""
    return (
        token.strip(_EDGE)
        .translate(_MARKS_TABLE)
        .translate(_FOLD)
        .translate(_DIGITS)
        .strip()
        .lower()
    )


# Keys are in normalize_arabic_token form (ة→ه, hamza folded).
_UNITS = {
    "صفر": 0,
    "واحد": 1,
    "واحده": 1,
    "اتنين": 2,
    "اثنين": 2,
    "اثنان": 2,
    "اثنتين": 2,
    "تنين": 2,
    "تلاته": 3,
    "ثلاثه": 3,
    "تلات": 3,
    "ثلاث": 3,
    "اربعه": 4,
    "اربع": 4,
    "خمسه": 5,
    "خمس": 5,
    "سته": 6,
    "ست": 6,
    "سبعه": 7,
    "سبع": 7,
    "تمانيه": 8,
    "ثمانيه": 8,
    "تمان": 8,
    "ثمان": 8,
    "تسعه": 9,
    "تسع": 9,
    "عشره": 10,
    "عشر": 10,
}
_TEENS = {
    "حداشر": 11,
    "اتناشر": 12,
    "تلتاشر": 13,
    "اربعتاشر": 14,
    "خمستاشر": 15,
    "ستاشر": 16,
    "سبعتاشر": 17,
    "تمنتاشر": 18,
    "ثمنتاشر": 18,
    "تسعتاشر": 19,
}
_TENS = {
    "عشرين": 20,
    "عشرون": 20,
    "تلاتين": 30,
    "ثلاثين": 30,
    "ثلاثون": 30,
    "اربعين": 40,
    "اربعون": 40,
    "خمسين": 50,
    "خمسون": 50,
    "ستين": 60,
    "ستون": 60,
    "سبعين": 70,
    "سبعون": 70,
    "تمانين": 80,
    "ثمانين": 80,
    "ثمانون": 80,
    "تسعين": 90,
    "تسعون": 90,
}
_HUNDREDS = {
    "ميه": 100,
    "مايه": 100,
    "مائه": 100,
    "مئه": 100,
    "ميتين": 200,
    "مايتين": 200,
    "مائتين": 200,
    "مئتين": 200,
    "تلتميه": 300,
    "ثلاثمائه": 300,
    "ثلاثمئه": 300,
    "اربعمية": 400,
    "اربعمائه": 400,
    "اربعمئه": 400,
    "خمسميه": 500,
    "خمسمائه": 500,
    "خمسمئه": 500,
    "ستميه": 600,
    "ستمائه": 600,
    "ستمئه": 600,
    "سبعميه": 700,
    "سبعمائه": 700,
    "سبعمئه": 700,
    "تمنميه": 800,
    "ثمانمائه": 800,
    "ثمانمئه": 800,
    "تسعميه": 900,
    "تسعمائه": 900,
    "تسعمئه": 900,
}
# The tables above are written in natural spelling; re-key them into the
# comparison form so مائة/مايه and اربعمية/اربعميه are one entry, not two.
_UNITS = {normalize_arabic_token(k): v for k, v in _UNITS.items()}
_TEENS = {normalize_arabic_token(k): v for k, v in _TEENS.items()}
_TENS = {normalize_arabic_token(k): v for k, v in _TENS.items()}
_HUNDREDS = {normalize_arabic_token(k): v for k, v in _HUNDREDS.items()}
_SCALES = {
    "الف": 1_000,
    "الاف": 1_000,
    "الوف": 1_000,
    "مليون": 1_000_000,
    "ملايين": 1_000_000,
    "مليار": 1_000_000_000,
    "مليارات": 1_000_000_000,
}
_DUAL_SCALES = {"الفين": 2_000, "الفان": 2_000, "مليونين": 2_000_000}
# Scales that are vague without a coefficient («آلاف» alone counts nothing).
_COEFFICIENT_SCALES = frozenset({"الاف", "الوف", "ملايين", "مليارات"})
# Standalone readings that need a money/count context (see module docstring).
_AMBIGUOUS = frozenset({"واحد", "واحده", "ميه", "مايه", "ست", "سبع"})
_HUNDRED_BASES = frozenset({"ميه", "مايه", "مائه", "مئه"})
_CONTEXT_NEXT = frozenset(
    {
        "جنيه",
        "قرش",
        "قطعه",
        "قطع",
        "حته",
        "يوم",
        "ايام",
        "ساعه",
        "ساعات",
        "دقيقه",
        "دقايق",
        "شهر",
        "شهور",
        "اسبوع",
        "اسابيع",
        "سنه",
        "سنين",
        "متر",
        "كيلو",
        "جرام",
        "لتر",
        "عميل",
        "طلب",
        "اوردر",
        "صنف",
        "اصناف",
        "موديل",
        "درجه",
        "بس",
        "%",
    }
)
_CONTEXT_PREV = frozenset(
    {
        "سعره",
        "سعرها",
        "السعر",
        "ب",
        "حوالي",
        "تقريبا",
        "فاضل",
        "باقي",
        "عندنا",
        "عندي",
        "عدد",
        "اجمالي",
        "مجموع",
        "بقي",
        "بقى",
        "وصل",
        "عمل",
        "حقق",
        "باع",
        "خلال",
        "بعد",
        "في",
    }
)


@dataclass(frozen=True)
class SpelledNumber:
    value: Decimal
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class _Token:
    raw: str
    norm: str
    start: int
    end: int


def _tokens(text: str) -> list[_Token]:
    return [
        _Token(m.group(0), normalize_arabic_token(m.group(0)), m.start(), m.end())
        for m in _TOKEN_RE.finditer(text)
    ]


def _number_word(norm: str) -> tuple[str, int] | None:
    """(category, value) for one normalised token, prefixes stripped.

    Attached و/ب/ل/ف and the article ال ride on the word («وخمسمية»،
    «بمية»، «الخمسمية»); stripping is tried only when the remainder is a
    known number word, so ordinary words starting with those letters are
    untouched. Returns the category so the compound grammar can tell a
    scale from a unit.
    """
    candidates = [norm]
    if len(norm) > 2 and norm[0] in "وبلف":
        candidates.append(norm[1:])
    if norm.startswith("ال") and len(norm) > 3:
        candidates.append(norm[2:])
        if len(norm) > 4 and norm[2] in "وبلف":
            candidates.append(norm[3:])
    if len(norm) > 3 and norm[0] in "وبلف" and norm[1:].startswith("ال"):
        candidates.append(norm[3:])
    for candidate in candidates:
        for category, table in (
            ("unit", _UNITS),
            ("teen", _TEENS),
            ("tens", _TENS),
            ("hundred", _HUNDREDS),
            ("scale", _SCALES),
            ("dual_scale", _DUAL_SCALES),
        ):
            if candidate in table:
                return category, table[candidate]
    return None


def _bare_word(norm: str) -> str:
    """The number word itself, with any attached prefix removed."""
    for prefix in ("وال", "بال", "لال", "ال"):
        if norm.startswith(prefix) and _number_word(norm[len(prefix) :]):
            return norm[len(prefix) :]
    if len(norm) > 2 and norm[0] in "وبلف" and _number_word(norm[1:]):
        return norm[1:]
    return norm


def _evaluate(parts: list[tuple[str, int, str]]) -> Decimal | None:
    """Compound value: additive groups, scales multiply their coefficient."""
    total = 0
    current = 0
    seen = False
    for category, value, word in parts:
        if category in ("unit", "teen", "tens"):
            current += value
        elif category == "hundred":
            if word in _HUNDRED_BASES and 3 <= current <= 9:
                current *= 100  # تلات مية
            else:
                current += value
        elif category == "dual_scale":
            total += current + value
            current = 0
        elif category == "scale":
            if word in _COEFFICIENT_SCALES and current == 0:
                return None  # «آلاف» with no coefficient counts nothing
            total += (current or 1) * value
            current = 0
        seen = True
    return Decimal(total + current) if seen else None


def spelled_numbers(text: str) -> list[SpelledNumber]:
    """Every spelled cardinal in ``text``, as values with their spans."""
    tokens = _tokens(text or "")
    out: list[SpelledNumber] = []
    i = 0
    while i < len(tokens):
        first = _number_word(tokens[i].norm)
        if first is None:
            i += 1
            continue
        # Grow the maximal compound: number words joined by و (attached or
        # standalone), plus the و-less pairs Arabic actually writes —
        # unit+عشر (خمسة عشر), unit+مية (تلات مية), coefficient+scale
        # (تلاتة آلاف، عشرين ألف، مية ألف).
        parts: list[tuple[str, int, str]] = [(*first, _bare_word(tokens[i].norm))]
        j = i
        while j + 1 < len(tokens):
            nxt = tokens[j + 1]
            joined_by_waw = nxt.norm == "و" or (
                nxt.norm.startswith("و") and _number_word(nxt.norm) is not None
            )
            step = 2 if nxt.norm == "و" and j + 2 < len(tokens) else 1
            candidate = tokens[j + step]
            word = _number_word(candidate.norm)
            if word is None:
                break
            prev_category, prev_value, _ = parts[-1]
            pair = (
                (prev_category == "unit" and candidate.norm == "عشر")
                or (prev_category == "unit" and _bare_word(candidate.norm) in _HUNDRED_BASES)
                or (word[0] == "scale" and prev_category in ("unit", "teen", "tens", "hundred"))
                or (prev_category == "unit" and prev_value == 1 and word[0] == "teen")
            )
            if not (joined_by_waw or pair):
                break
            if prev_category == "unit" and candidate.norm == "عشر" and prev_value >= 3:
                parts[-1] = ("teen", prev_value + 10, parts[-1][2])
            elif prev_category == "unit" and prev_value == 1 and candidate.norm == "عشر":
                parts[-1] = ("teen", 11, parts[-1][2])
            elif prev_category == "unit" and prev_value == 2 and candidate.norm == "عشر":
                parts[-1] = ("teen", 12, parts[-1][2])
            else:
                parts.append((*word, _bare_word(candidate.norm)))
            j += step
        value = _evaluate(parts)
        if value is not None and _counts(tokens, i, j, parts):
            out.append(
                SpelledNumber(
                    value=value,
                    text=text[tokens[i].start : tokens[j].end],
                    start=tokens[i].start,
                    end=tokens[j].end,
                )
            )
        i = j + 1
    return out


def _counts(tokens: list[_Token], start: int, end: int, parts: list[tuple[str, int, str]]) -> bool:
    """False for a standalone ambiguous word with no money/count context."""
    if len(parts) > 1 or end > start:
        return True
    word = parts[0][2]
    if word not in _AMBIGUOUS:
        return True
    token = tokens[start]
    if token.norm.startswith("ب") and token.norm != word:
        return True  # بمية / بواحد: the بـ is the price context
    prev_norm = tokens[start - 1].norm if start > 0 else ""
    next_norm = tokens[end + 1].norm if end + 1 < len(tokens) else ""
    if word in _HUNDRED_BASES and next_norm == "في":
        return True  # مية في المية
    if prev_norm == "في" and word in _HUNDRED_BASES:
        return False  # خمسين في المية: the percent marker, not another 100
    return prev_norm in _CONTEXT_PREV or next_norm in _CONTEXT_NEXT


def spelled_values(text: str) -> list[Decimal]:
    return [number.value for number in spelled_numbers(text)]
