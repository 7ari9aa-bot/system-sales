"""Plain shop words for the owner: no internal identifiers in an answer.

The tools need metric names (``refund_amount``) and the model copies them into its replies. The
owner is a shop owner, not an engineer, so every internal name is turned into the shop word here,
after the numbers have been checked and before the answer is saved. A closed table does the
translating; an identifier the table does not know is still never shown raw (it becomes a plain
word), so a metric added later cannot leak. Numbers, dates, links and ordinary words are left alone.
"""

from __future__ import annotations

import re

# internal name -> the word a shop owner uses
KNOWN: dict[str, str] = {
    "orders_placed": "عدد الأوردرات",
    "delivered_revenue": "المبيعات المسلَّمة",
    "shipped_orders": "الأوردرات المشحونة",
    "collected_revenue": "الفلوس المتحصّلة",
    "refund_amount": "المرتجعات",
    "discount_amount": "الخصومات",
    "net_revenue": "صافي المبيعات",
    "aov": "متوسط قيمة الأوردر",
    "pos_sales_total": "مبيعات الكاشير",
    "pos_invoice_count": "فواتير الكاشير",
    "pos_returns_total": "مرتجعات الكاشير",
    "pos_net_sales": "صافي مبيعات الكاشير",
    "pos_return_rate_pct": "نسبة المرتجعات",
    "refund_rate_pct": "نسبة المرتجعات",
    "stock_total_on_hand": "إجمالي المخزون",
    "stock_total_available": "المخزون المتاح",
    "stock_available": "المخزون المتاح",
    # single words the model also copies next to the Arabic word
    "channels": "القنوات",
    "channel": "القناة",
    "fulfillment": "التوصيل",
    "carrier": "شركة الشحن",
    "governorate": "المحافظة",
}

# C-02: an Arabic letter is a word character to Python's `\w`, so a conjunction glued to the
# identifier — "وcollected_revenue 0" — did not match, and the owner read the internal name
# inside an Arabic sentence while the same name one space later was translated. Only an ASCII
# identifier character may block a match: that is the only case where the name is part of a
# longer identifier ("xorders_placed") and must be left alone.
_IDENT_BEFORE = r"(?<![A-Za-z0-9_@/.:-])"
_IDENT_AFTER = r"(?![A-Za-z0-9_@/])"
_SNAKE = re.compile(_IDENT_BEFORE + r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+" + _IDENT_AFTER)
_WORD = re.compile(
    _IDENT_BEFORE + r"(?:channels?|fulfillment|carrier|governorate|aov)" + _IDENT_AFTER
)
# "word (internal_name)": the owner already has the word, so the bracket is only noise
_BRACKET = re.compile(r"\s*[(\[（]\s*[`*_]*([a-z][a-z0-9_]*)[`*_]*\s*[)\]）]")
# "بـorders_placed" / "الـorders_placed": the model glues an Arabic preposition to the identifier
# with a tatweel. The tatweel is a typographic connector, not a letter, so once the name is
# translated the prefix has to read as plain Arabic ("بعدد الأوردرات"), and a bare "الـ" has to go
# because the shop word already carries its own "ال".
_GLUED_TATWEEL = re.compile(r"(?<![\u0621-\u064a\u0640])((?:[وفبلك]?ال)|[بلك])[\u0640](?=[a-z])")


def _drop_glued_tatweel(m: re.Match[str]) -> str:
    prefix = m.group(1)
    return prefix[:-2] if prefix.endswith("ال") else prefix


_TICKS = re.compile(r"[`*]+(?=[a-z][a-z0-9_]*[`*]+)|(?<=[a-z0-9])[`*]+(?=\W|$)")
_ARTICLE = re.compile(r"\bال[ـ]\s+(?=[a-z][a-z0-9]*(?:_[a-z0-9]+)+)")
_URL_OR_MAIL = re.compile(r"https?://\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")


def _mask(text: str) -> tuple[str, list[str]]:
    """Set links and emails aside so an underscore inside one is never rewritten."""
    keep: list[str] = []

    def _take(m: re.Match[str]) -> str:
        keep.append(m.group(0))
        return f"\u0000{len(keep) - 1}\u0000"

    return _URL_OR_MAIL.sub(_take, text), keep


def _unmask(text: str, keep: list[str]) -> str:
    for i, value in enumerate(keep):
        text = text.replace(f"\u0000{i}\u0000", value)
    return text


def _generic(name: str) -> str:
    # an identifier we have no word for: show its parts as plain words, never the raw name
    return name.replace("_", " ")


def _drop_unclosed_bold(text: str) -> str:
    """Remove a ``**`` that opens bold and never closes, line by line.

    The model sometimes writes ``**سبتمبر 2026 هو أحسن شهر`` and forgets the closing pair, so the
    owner reads two stray stars. A line with an even number of pairs is well formed markdown and is
    left alone; only the last unmatched pair is removed, the words stay exactly as written.
    """
    lines = []
    for line in text.split("\n"):
        if line.count("**") % 2:
            at = line.rfind("**")
            line = line[:at] + line[at + 2 :]
        lines.append(line)
    return "\n".join(lines)


def plain_words(text: str | None) -> str:
    """The answer with every internal identifier replaced by a shop word."""
    if text is None or text == "":
        return ""
    out, keep = _mask(str(text))

    def _bracket(m: re.Match[str]) -> str:
        name = m.group(1)
        # a bracket that holds an identifier we know (or any snake_case name) is just noise
        return "" if (name in KNOWN or "_" in name) else m.group(0)

    # "الـ refund_amount": the shop word already carries its own "ال"
    out = _ARTICLE.sub("", out)
    out = _GLUED_TATWEEL.sub(_drop_glued_tatweel, out)
    out = _BRACKET.sub(_bracket, out)
    out = _TICKS.sub("", out)
    out = _SNAKE.sub(lambda m: KNOWN.get(m.group(0), _generic(m.group(0))), out)
    out = _WORD.sub(lambda m: KNOWN[m.group(0)], out)
    out = _drop_unclosed_bold(out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"[ \t]+([،,.؟!:])", r"\1", out)
    return _unmask(out, keep)
