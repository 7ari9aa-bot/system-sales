"""Deterministic explicit-human-request floor (team2 customer P1-4).

Asking for a person used to be model-optional: the only path was the
model choosing to call ``handover_to_human``, so "عايز أكلم حد" could be
answered with another sales pitch and nothing ever learned the customer
had asked. This is the floor under that choice — a narrow, explicit
intent detector the hook runs BEFORE the model turn. A match hands the
conversation to a human deterministically; the model is never consulted
about whether the customer meant it.

Deliberately narrow (the 2026-10-18 lesson: a keyword inside a correctly
understood message must not hijack the turn). Only unambiguous
first-person requests match: a wanting/asking verb bound to a human
noun, an imperative transfer ("حوّلني لموظف"), or the English
equivalents. Questions ABOUT staff ("الموظفين بييجوا امتى؟"), mentions of
a person ("أخويا قال لي..."), and negations ("مش عايز أكلم حد") do not
match. The model still owns every softer escalation via the tool.
"""

from __future__ import annotations

import re

# Arabic normalisation for matching only: hamza/alef forms, teh marbuta,
# diacritics and tatweel collapse so "أكلّم" / "اكلم" / "إكلم" are one word.
_DIACRITICS = re.compile(r"[ً-ٰٟـ]")


def _normalize(text: str) -> str:
    text = _DIACRITICS.sub("", text.lower())
    text = re.sub(r"[إأآا]", "ا", text)
    text = text.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", text).strip()


# Human nouns (normalised): a person / employee / customer service.
_HUMAN_AR = (
    r"(?:ال)?(?:حد|واحد|بني\s*ادم|انسان|شخص|موظف|موظفه|مسوول|مسيول|خدمه\s*العملاء|"
    r"الدعم|الكول\s*سنتر|call\s*center)"
)
# Wanting verbs bound to speaking with that human.
_WANT_AR = r"(?:عايز|عاوز|عايزه|عاوزه|حابب|محتاج|محتاجه|بدي|ابغى|ابغي|اريد|اطلب|طالب)"
_SPEAK_AR = r"(?:اكلم|اتكلم|كلم|اتحدث|احكي|اتواصل|اصل|اوصل)"

_PATTERNS = (
    # عايز أكلم حد / محتاج اتكلم مع موظف / بدي احكي مع مسؤول
    re.compile(rf"{_WANT_AR}\s+(?:{_SPEAK_AR}\s+)?(?:مع\s+|ل|الى\s+)?{_HUMAN_AR}\b"),
    # كلمني بحد / وصلني بموظف / حولني لخدمة العملاء (imperative transfer)
    re.compile(rf"(?:حولني|وصلني|كلمني|اربطني)\s+(?:ب|ل|مع\s+)?{_HUMAN_AR}\b"),
    # ممكن أكلم حد؟ / ينفع اتكلم مع موظف
    re.compile(rf"(?:ممكن|ينفع|اقدر)\s+{_SPEAK_AR}\s+(?:مع\s+)?{_HUMAN_AR}\b"),
    # English: talk/speak/chat to/with a human/person/agent/representative
    re.compile(
        r"\b(?:talk|speak|chat)\s+(?:to|with)\s+(?:a\s+|an\s+|the\s+)?"
        r"(?:human|person|agent|representative|someone|somebody|real\s+person)\b"
    ),
    # transfer/connect me to ...
    re.compile(
        r"\b(?:transfer|connect|put)\s+me\s+(?:through\s+)?(?:to\s+)?"
        r"(?:a\s+|an\s+|the\s+)?(?:human|person|agent|representative|customer\s+service)\b"
    ),
    # human please / real person please (standalone demand)
    re.compile(r"^(?:a\s+)?(?:human|real\s+person|agent)\s*(?:please|pls)?[.!؟?]*$"),
)

# A negation directly before the wanting verb cancels the request:
# "مش عايز أكلم حد، عايز أعرف السعر" is a price question, not a handover.
_NEGATED = re.compile(
    r"(?:مش|لا|ما|مو|ماني|مبغى|ما\s*ابغى)\s+(?:عايز|عاوز|عايزه|حابب|محتاج|بدي|اريد|ابغى)"
)


def explicit_human_request(body: str | None) -> bool:
    """True only for an unambiguous first-person request for a human."""
    if not body or not body.strip():
        return False
    text = _normalize(body)
    if _NEGATED.search(text):
        # Strip the negated clause; a SECOND, positive request in the same
        # message ("مش عايز البوت، عايز أكلم حد") still counts.
        text = _NEGATED.sub(" ", text)
        # The negated request's own verb phrase may remain ("اكلم حد");
        # only a fresh wanting/imperative pattern below may match it, and
        # the speak-verb patterns all require one — so this is safe.
    return any(pattern.search(text) for pattern in _PATTERNS)
