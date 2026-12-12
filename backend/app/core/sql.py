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
)
_SYNONYMS = {word: "(?:" + "|".join(group) + ")" for group in SYNONYM_GROUPS for word in group}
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
    if synonym := _SYNONYMS.get(cleaned.lower()):
        return synonym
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
            return f"(?:{exact}|{stem})"
    for ch in cleaned:
        if ch in _ARABIC_CLASSES:
            parts.append(_ARABIC_CLASSES[ch])
        elif ch in _REGEX_SPECIAL:
            parts.append("\\" + ch)
        else:
            parts.append(ch)
        parts.append(glue)
    return "".join(parts)


# --- Normalized search text (FTS + pg_trgm candidate generation) ------------------------------
#
# arabic_regex above widens the TERM so it matches stored spellings; that is
# the right shape for a regex scan and the wrong shape for an index. An index
# needs the opposite: one canonical spelling per word, computed the same way
# on the stored side (a GENERATED column / expression index) and on the typed
# side (normalize_search_text below). The fold is exactly the interchangeability
# _ARABIC_CLASSES already declares — hamza forms to bare alef, taa marbuta to
# haa, alef maqsura and hamza-on-yaa to yaa, hamza-on-waw to waw, cheh to jeem —
# plus tashkeel/tatweel removal, Arabic-Indic/Persian digits to ASCII, and
# Latin lowercasing. Nothing else is rewritten: no stemming, no article
# stripping, no synonym expansion in storage (synonyms widen the QUERY, where
# they can change without rewriting a table).
#
# The SQL form uses only IMMUTABLE functions (lower/translate/regexp_replace
# with literal patterns), so it is legal inside GENERATED ALWAYS columns and
# expression indexes — that legality is the whole point, and the migration
# fe2026121208 carries these expressions as literals pinned equal to the
# builders here by tests/test_product_search_fts_trgm.py.
_NORM_FROM = "أإآٱةىئؤچ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
_NORM_TO = "ااااهييوج01234567890123456789"
_NORM_TABLE = str.maketrans(_NORM_FROM, _NORM_TO)


def normalize_search_text(text: str) -> str:
    """The typed side of the fold: ``"قميص أحمر R-٠٠٢"`` -> ``"قميص احمر r-002"``.

    Must stay character-for-character equivalent to ``arabic_norm_sql`` —
    a word folded one way in the index and another way in the query is a
    word that can never match, silently.
    """
    return text.translate(_MARKS_TABLE).translate(_NORM_TABLE).lower()


def arabic_norm_sql(expr: str) -> str:
    """The stored side of the fold, as an IMMUTABLE SQL expression over ``expr``."""
    return (
        f"lower(translate(regexp_replace(coalesce({expr}, ''), "
        f"'[{_MARKS}]', '', 'g'), '{_NORM_FROM}', '{_NORM_TO}'))"
    )


def weighted_norm_ts_sql(parts: list[tuple[str, str]]) -> str:
    """A weighted tsvector over folded columns: ``[(expr, 'A'), ...]``.

    ``simple`` is pinned for the same reason migration b2e3d4f5a6c7 pins it:
    the two-argument ``to_tsvector`` is IMMUTABLE (legal in a GENERATED
    column) and stems neither Arabic nor Latin in a mixed title. Weights are
    the ranking signal ``ts_rank`` consumes: names/codes 'A', attributes
    'B', prose 'C'.
    """
    return (
        "("
        + " || ".join(
            f"setweight(to_tsvector('simple', {arabic_norm_sql(expr)}), '{weight}')"
            for expr, weight in parts
        )
        + ")"
    )


def compact_code_text(text: str) -> str:
    """A code with its separators removed: ``"R ٠٠٢-999"`` -> ``"r002999"``.

    Shops read codes aloud with whatever separator the label printed; the
    stored SKU/barcode may carry another or none. Separators are the same
    set arabic_regex already treats as optional inside a code.
    """
    folded = normalize_search_text(text)
    return "".join(ch for ch in folded if ch not in _SEPARATORS)


def compact_code_sql(expr: str) -> str:
    """The stored side of ``compact_code_text``, IMMUTABLE, indexable."""
    return f"regexp_replace({arabic_norm_sql(expr)}, '[-/ ]', '', 'g')"
