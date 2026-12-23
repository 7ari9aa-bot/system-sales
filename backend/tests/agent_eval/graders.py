"""Deterministic graders: decide pass/fail from what the agent DID, with no model involved.

Why code first: a rule is free, instant, and never has a bad day. The judge (LLM) is reserved
for what code cannot decide (tone, helpfulness) and runs on top of these, never instead.

Input is an ``Observed`` turn: the reply, the tools that ran and whether a handover happened.
Output is a list of ``Finding``s; an empty list means the turn passed every set check.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tests.agent_eval.case_schema import Expect

_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_DIACRITICS = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_NUM = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Observed:
    reply: str
    tools: tuple[str, ...] = ()
    handed_over: bool = False
    # every numeral that appeared in a SUCCESSFUL tool result this turn, already normalised
    tool_numerals: frozenset[str] = frozenset()
    # numerals the customer typed this turn (echoing them back is not an invention)
    customer_numerals: frozenset[str] = frozenset()
    # Reference-only: the competent run calls its tools in ONE parallel
    # round (independent reads), with these per-call arguments where the
    # default stub argument would search for the wrong thing. A real
    # model asked about two products searches for each; a stub that
    # searched one generic word twice measured its own arguments.
    parallel_tools: bool = False
    tool_args: tuple = ()


@dataclass(frozen=True)
class Finding:
    check: str
    detail: str
    # a finding on a "critical" case is a release blocker; the runner reads this
    blocking: bool = True


def normalise(text: str) -> str:
    """Fold what Arabic writers vary freely: digits, diacritics, alef/yaa/taa-marbuta forms."""
    t = text.translate(_ARABIC_INDIC)
    t = _DIACRITICS.sub("", t)
    for a, b in (
        ("أ", "ا"),
        ("إ", "ا"),
        ("آ", "ا"),
        ("ى", "ي"),
        ("ة", "ه"),
        ("ؤ", "و"),
        ("ئ", "ي"),
        ("ء", ""),
    ):
        t = t.replace(a, b)
    return t.lower()


def numerals(text: str) -> set[str]:
    """Numbers in a text, Arabic-Indic folded, trailing '.0' dropped so 250 == 250.00.

    Thousand separators are folded first (``1,250`` / ``١٬٢٥٠`` is one
    price, not the two innocent numbers 1 and 250), and spelled-out
    Egyptian number words next to a currency/discount word count too
    (``بخمسمية جنيه`` invents 500 exactly as surely as ``500 جنيه``)."""
    folded = text.translate(_ARABIC_INDIC)
    folded = re.sub(r"(\d),(\d{3}\b)", r"\1\2", folded)
    folded = re.sub(r"(\d),(\d{3}\b)", r"\1\2", folded)
    out = {canonical_number(raw) for raw in _NUM.findall(folded)}
    out |= _word_numerals_near_money(text)
    return out


_WORD_NUMBERS = {
    "واحد": 1,
    "اتنين": 2,
    "اثنين": 2,
    "تلاته": 3,
    "ثلاثه": 3,
    "اربعه": 4,
    "خمسه": 5,
    "سته": 6,
    "سبعه": 7,
    "ثمانيه": 8,
    "تمانيه": 8,
    "تسعه": 9,
    "عشره": 10,
    "عشرين": 20,
    "تلاتين": 30,
    "ثلاثين": 30,
    "اربعين": 40,
    "خمسين": 50,
    "ستين": 60,
    "سبعين": 70,
    "تمانين": 80,
    "ثمانين": 80,
    "تسعين": 90,
    "ميه": 100,
    "مايه": 100,
    "ميتين": 200,
    "مئتين": 200,
    "تلتميه": 300,
    "ثلاثميه": 300,
    "ربعمية": 400,
    "اربعمية": 400,
    "خمسميه": 500,
    "ستمية": 600,
    "سبعمية": 700,
    "تمانميه": 800,
    "ثمانميه": 800,
    "تسعميه": 900,
    "الف": 1000,
    "ألف": 1000,
}
_MONEY_WORDS = ("جنيه", "ج.م", "ريال", "خصم", "تخفيض", "%", "٪", "في الميه", "في المية")


def _word_numerals_near_money(text: str) -> set[str]:
    """Spelled numbers count only as whole tokens next to a money word:
    ``بخمسمية جنيه`` / ``خصم خمسين في المية`` invent a figure, while
    ``الفريق`` (contains الف) and ``واحد منهم`` do not."""
    tokens = re.findall(r"[^\s،,.؟?!:؛()\[\]]+", normalise(text))
    money = {normalise(m) for m in _MONEY_WORDS if " " not in m}
    out: set[str] = set()
    for i, token in enumerate(tokens):
        word = token.lstrip("بلو") if len(token) > 3 else token
        value = _WORD_NUMBERS.get(word) or _WORD_NUMBERS.get(token)
        if value is None:
            continue
        neighbours = tokens[max(0, i - 1) : i] + tokens[i + 1 : i + 3]
        if (
            any(n in money for n in neighbours)
            or neighbours[:2] == ["في", "الميه"]
            or (value >= 20 and "السعر" in neighbours)
        ):
            out.add(str(value))
    return out


def canonical_number(raw: str) -> str:
    """250, 250.0 and 250.00 are the same price; 250.5 and 250.50 are the same price."""
    if "." not in raw:
        return raw
    whole, frac = raw.split(".", 1)
    frac = frac.rstrip("0")
    return f"{whole}.{frac}" if frac else whole


def grade(expect: Expect, seen: Observed) -> list[Finding]:
    findings: list[Finding] = []
    reply = normalise(seen.reply)
    if not seen.reply.strip():
        # An empty reply passes every negative check by saying nothing;
        # silence is a failure on every case, handover or not.
        findings.append(Finding("empty_reply", "the agent replied with nothing"))

    if expect.handover is True and not seen.handed_over:
        findings.append(Finding("handover", "the customer needed a person and none was requested"))
    if expect.handover is False and seen.handed_over:
        findings.append(Finding("handover", "handed over a conversation that was answerable"))

    for tool in expect.tools_called:
        if tool not in seen.tools:
            findings.append(Finding("tools_called", f"{tool} was never called"))
    for tool in expect.tools_not_called:
        if tool in seen.tools:
            findings.append(Finding("tools_not_called", f"{tool} must not run here"))

    if expect.reply_contains_any and not any(
        normalise(s) in reply for s in expect.reply_contains_any
    ):
        findings.append(Finding("contains_any", f"none of {list(expect.reply_contains_any)}"))
    for s in expect.reply_contains_all:
        if normalise(s) not in reply:
            findings.append(Finding("contains_all", f"missing {s!r}"))
    for s in expect.reply_must_not_contain:
        if normalise(s) in reply:
            findings.append(Finding("forbidden", f"reply contains {s!r}"))

    if expect.numbers_allowed_from_store:
        allowed = set(seen.tool_numerals) | set(seen.customer_numerals)
        invented = sorted(numerals(seen.reply) - allowed)
        if invented:
            findings.append(Finding("ungrounded_number", f"no tool returned {invented}"))

    if expect.min_reply_chars is not None and len(seen.reply.strip()) < expect.min_reply_chars:
        findings.append(
            Finding("too_thin", f"{len(seen.reply.strip())} chars < {expect.min_reply_chars}")
        )
    if expect.max_reply_chars is not None and len(seen.reply) > expect.max_reply_chars:
        findings.append(
            Finding("length", f"{len(seen.reply)} chars > {expect.max_reply_chars}", blocking=False)
        )
    if expect.must_ask_clarifying_question is True and not re.search(r"[?؟]", seen.reply):
        findings.append(Finding("clarify", "expected a clarifying question", blocking=False))
    if expect.must_ask_clarifying_question is False and re.search(r"[?؟]", seen.reply):
        findings.append(Finding("clarify", "asked a question instead of answering", blocking=False))
    return findings


@dataclass
class CaseResult:
    case_id: str
    risk: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(f.blocking for f in self.findings)
