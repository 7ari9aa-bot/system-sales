"""SQL fragments several modules need and none should re-derive."""

from __future__ import annotations

LIKE_ESCAPE = "\\"


def escape_like(term: str) -> str:
    r"""Make a caller's text safe to embed in a LIKE pattern.

    `%` stands for anything and `_` for any one character, so a term typed into a
    search box widens the search the moment it is bound raw — `100%_off` asks for
    every row. The escape character is a backslash, and a statement that uses this
    must declare it (`escape="\\"` on the ORM side, `ESCAPE '\'` in raw SQL) or the
    backslashes stay literal text and the escaping does nothing.
    """
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(fragment: str) -> str:
    """A contains-match whose wildcards belong to us and only to us.

    The single owner of `%…%` in this codebase — `tests/test_like_patterns_are_escaped.py`
    fails the moment a call site spells the wrapping out for itself.
    """
    return f"%{escape_like(fragment)}%"


# --- Arabic-tolerant search -------------------------------------------------------------------
#
# A till is typed on by people who do not spell the way a catalogue was entered: "احمر" for
# "أحمر", "حقيبه" for "حقيبة", "شتوى" for "شتوي", with or without tashkeel, and digits from an
# Arabic keyboard ("٠٠٢٩٩٩"). A plain ILIKE misses all of them and the cashier sees "no result"
# for a product that exists. Nothing is rewritten in storage (no migration, no second column):
# the TERM is widened into a POSIX regex whose character classes accept every spelling of each
# letter, and it is matched with ``~*`` against the stored text.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Every letter that has interchangeable spellings -> the class that matches all of them.
_ARABIC_CLASSES = {
    "ا": "[اأإآٱ]", "أ": "[اأإآٱ]", "إ": "[اأإآٱ]", "آ": "[اأإآٱ]", "ٱ": "[اأإآٱ]",
    "ة": "[ةه]", "ه": "[ةه]",
    "ي": "[يىئ]", "ى": "[يىئ]", "ئ": "[يىئ]",
    "و": "[وؤ]", "ؤ": "[وؤ]",
    "ج": "[جچ]", "چ": "[جچ]",
}  # fmt: skip
# Colour words shops type in either language/spelling for the same shelf
# colour: «beige» typed or stored must find «بيج»/«بيچ» and vice versa.
# Gendered colour adjectives are the same shelf colour too: the owner asks
# «قمصان كتان بيضاء» over a product stored «قميص كتان أبيض» (live
# 2026-12-11: not found), and «بلوزة سوداء» over «أسود». Neither form is
# a substring of the other, so each group matches every form in it.
SYNONYM_GROUPS = (
    ("beige", "بيج", "بيچ"),
    ("أبيض", "ابيض", "بيضاء", "بيضا"),
    ("أسود", "اسود", "سوداء", "سودا"),
    ("أحمر", "احمر", "حمراء", "حمرا"),
    ("أخضر", "اخضر", "خضراء", "خضرا"),
    ("أصفر", "اصفر", "صفراء", "صفرا"),
    ("أزرق", "ازرق", "زرقاء", "زرقا"),
    # Egyptian shop vocabulary: the word the customer/owner says is often
    # not the word the catalogue was entered with (تيشرت for تيشيرت,
    # شنطة for حقيبة, جزمة for حذاء). One group per shelf concept, so
    # every surface widening through arabic_regex / the BM25 canonical
    # term recalls the same products. Deliberately no Latin size letters
    # here: an unanchored "l" alternative would match any Latin title.
    ("تيشيرت", "تيشرت"),
    ("بنطلون", "بنطال"),
    ("جاكيت", "جاكت"),
    ("حقيبة", "شنطة"),
    ("حذاء", "جزمة", "كوتشي"),
    ("تنورة", "جيبة"),
    ("ترينج", "ترنج"),
    ("بلوفر", "سويتر"),
    ("شبشب", "سليبر"),
    ("فستان", "دريس"),
    ("هودي", "سويتشرت"),
    ("طاقية", "كاب"),
    ("شورت", "برمودا"),
    ("فانلة", "فانيلا"),
    # Egyptian colour names for the same shelf colour.
    ("رمادي", "رصاصي"),
    ("بنفسجي", "موف"),
    ("وردي", "بينك"),
    ("سماوي", "لبني"),
    ("خردلي", "مستردة"),
    # Season / material words said one way, entered another.
    ("شتوي", "شتاء", "شتوية"),
    ("صيفي", "صيف", "صيفية"),
    ("بوليستر", "بولستر"),
    ("دنيم", "جينز"),
)


def _synonym_pattern(group: tuple[str, ...]) -> str:
    # Each alternative carries the same letter classes as a typed term,
    # so «شنطة» typed also matches «شنطه» stored (ة/ه, ي/ى, hamza...).
    return (
        "(?:"
        + "|".join("".join(_ARABIC_CLASSES.get(ch, ch) for ch in word) for word in group)
        + ")"
    )


_SYNONYMS = {word: _synonym_pattern(group) for group in SYNONYM_GROUPS for word in group}
# Tashkeel + tatweel: typed or stored, they never decide whether two words are the same.
_MARKS = "ًٌٍَُِّْٰـ"
_MARKS_TABLE = {ord(c): None for c in _MARKS}
# Optional marks may sit after any letter of the STORED text ("مِعطف").
_OPTIONAL_MARKS = f"[{_MARKS}]*"
_REGEX_SPECIAL = set("\\.^$|?*+()[]{}")
# A dash, slash or space typed between parts of a code may or may not be stored.
_SEPARATORS = set("-/ ")
_OPTIONAL_SEPARATOR = "[-/ ]?"


# Broken plurals are how a shop owner names a shelf: «قمصان» for قميص,
# «فساتين» for فستان, «بناطيل» for بنطلون. Neither is a substring of the
# stored singular, so a plural question found nothing (live 2026-12-11).
# The stem drops the plural suffix, then the consonant skeleton (long
# vowels ا/ي/و removed) is shared by singular and plural alike:
# قمصان/قميص -> قمص, فساتين/فستان -> فست, بناطيل/بنطلون -> بنطل.
_PLURAL_SUFFIXES = ("ات", "ان", "ين", "ون", "يز")
_FOLD = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ئ": "ي", "ؤ": "و", "چ": "ج"}
)


def arabic_skeleton(word: str) -> str:
    """Consonant skeleton of one Arabic word, plural suffix dropped.

    Empty when the skeleton is too short to mean anything (هودي -> هد
    would match half the shelf), so callers fall back to exact matching.
    """
    cleaned = normalize_digits(word).translate(_MARKS_TABLE).translate(_FOLD).strip()
    if cleaned.startswith("ال") and len(cleaned) > 4:
        cleaned = cleaned[2:]
    for suffix in _PLURAL_SUFFIXES:
        if cleaned.endswith(suffix) and len(cleaned) - len(suffix) >= 3:
            cleaned = cleaned[: -len(suffix)]
            break
    # Nisba adjective: «كتانية»/«قطنية» name the material «كتان»/«قطن» —
    # dropping ية makes their skeletons equal (كتن), so the adjective
    # question finds the noun on the shelf.
    if cleaned.endswith("يه") and len(cleaned) - 2 >= 3:
        cleaned = cleaned[:-2]
    skeleton = "".join(ch for ch in cleaned if ch not in "ايو")
    return skeleton if len(skeleton) >= 3 else ""


def normalize_digits(term: str) -> str:
    """Arabic-Indic and Persian digits to ASCII, so `R-٠٠٢٩٩٩` finds `R-002999`."""
    return term.translate(_DIGITS)


def arabic_regex(fragment: str) -> str:
    """A POSIX regex matching ``fragment`` under every common Arabic spelling of its letters.

    The result is for ``~*`` (case-insensitive). It is built only from characters we emit
    ourselves: every character of the caller's text is either mapped to one of our fixed
    classes or escaped, so a term can never inject regex syntax.
    """
    cleaned = normalize_digits(fragment).translate(_MARKS_TABLE).strip()
    # The definite article is said, rarely entered: «القميص» / «الأحمر» /
    # «البيج» must find «قميص» / «أحمر» / «بيج», and the synonym lookup
    # must see the bare word («البيضاء» is the أبيض group). Strip ال (or
    # وال) BEFORE the synonym check, then allow it back optionally so an
    # anchored filter pattern still matches a stored «الأحمر».
    article = ""
    if cleaned.startswith("وال") and len(cleaned) > 5:
        cleaned, article = cleaned[3:], "(?:ال)?"
    elif cleaned.startswith("ال") and len(cleaned) > 4:
        cleaned, article = cleaned[2:], "(?:ال)?"
    if synonym := _SYNONYMS.get(cleaned.lower()):
        return article + synonym
    # "R-002999", "R002999" and "R 002999" are one receipt to the person reading it out, so a code
    # (letters/digits and separators only, no Arabic) tolerates a dash, slash or space between ANY
    # two of its characters. Prose keeps its own spaces: "فستان احمر" must not match "فستاناحمر".
    is_code = bool(cleaned) and all(
        ch.isascii() and (ch.isalnum() or ch in _SEPARATORS) for ch in cleaned
    )
    if is_code:
        cleaned = "".join(ch for ch in cleaned if ch not in _SEPARATORS)
    glue = _OPTIONAL_SEPARATOR if is_code else _OPTIONAL_MARKS
    parts: list[str] = []
    # One Arabic word also matches its broken-plural/singular skeleton, so
    # «قمصان» finds قميص and «قميص» finds a shelf labelled قمصان. The
    # skeleton letters may have a long vowel between them in storage.
    if not is_code and " " not in cleaned:
        skeleton = arabic_skeleton(cleaned)
        # Widen only a plural form (قمصان) or a long skeleton (بناطيل):
        # a short singular skeleton is a different name, not a plural —
        # أحمد must never match محمد through their shared حمد.
        folded = cleaned.translate(_FOLD)
        plural = any(folded.endswith(sfx) for sfx in _PLURAL_SUFFIXES)
        nisba = folded.endswith("يه")
        if skeleton and skeleton != folded and (plural or nisba or len(skeleton) >= 4):
            exact = "".join(
                (_ARABIC_CLASSES.get(ch, "\\" + ch if ch in _REGEX_SPECIAL else ch)) + glue
                for ch in cleaned
            )
            stem = "[ايو]?".join(
                _ARABIC_CLASSES.get(ch, "\\" + ch if ch in _REGEX_SPECIAL else ch)
                for ch in skeleton
            )
            return article + f"(?:{exact}|{stem})"
    for ch in cleaned:
        if ch in _ARABIC_CLASSES:
            parts.append(_ARABIC_CLASSES[ch])
        elif ch in _REGEX_SPECIAL:
            parts.append("\\" + ch)
        else:
            parts.append(ch)
        parts.append(glue)
    return article + "".join(parts)


def arabic_name_regex(fragment: str) -> str:
    """A POSIX regex matching a PERSON's name under spelling variants only.

    ``arabic_regex`` is a shelf vocabulary: it widens «حقيبة» to its
    synonym «شنطة» and «محمود» to its consonant skeleton, which also
    matches «محمد». Applied to people that bleed is wrong — a customer
    named «شنطة» is not the customer «حقيبة», and محمود is not محمد.
    Names get the letter folding alone (ة/ه, ي/ى, hamza forms, tashkeel
    either way, Arabic-Indic digits): no synonyms, no skeleton, no
    article stripping, no separator widening. Empty when the fragment
    carries nothing but marks — callers must not bind that as a pattern,
    because an empty regex matches every row.
    """
    cleaned = normalize_digits(fragment).translate(_MARKS_TABLE).strip()
    parts: list[str] = []
    for ch in cleaned:
        if ch in _ARABIC_CLASSES:
            parts.append(_ARABIC_CLASSES[ch])
        elif ch in _REGEX_SPECIAL:
            parts.append("\\" + ch)
        else:
            parts.append(ch)
        parts.append(_OPTIONAL_MARKS)
    return "".join(parts)


#: A search box is not a query language: beyond this many words the extra
#: tokens only grow the SQL (a 200-char query of single letters built a
#: ~100-token statement). Eight covers a full name and a described
#: product («قميص كتان بيج M») with room to spare.
MAX_SEARCH_TOKENS = 8


def meaningful_tokens(term: str, limit: int = MAX_SEARCH_TOKENS) -> list[str]:
    """The words of a search term that can match anything, capped.

    Punctuation-only and tashkeel-only tokens («--», «!!!», a stray
    diacritic) clean down to an empty regex, and an empty regex matches
    every row — searching «--» enumerated the first page of customers.
    They are dropped here, once, for every arm. Edge punctuation is
    stripped («سارة،» searches سارة); inner characters stay («ORD-1»,
    an email). At most ``limit`` tokens survive, so the SQL a caller can
    make the server build is bounded however the term is shaped.
    """
    tokens: list[str] = []
    for raw in term.split():
        cleaned = normalize_digits(raw).translate(_MARKS_TABLE)
        start, end = 0, len(cleaned)
        while start < end and not cleaned[start].isalnum():
            start += 1
        while end > start and not cleaned[end - 1].isalnum():
            end -= 1
        token = cleaned[start:end]
        if token and any(ch.isalnum() for ch in token):
            tokens.append(token)
        if len(tokens) >= limit:
            break
    return tokens
