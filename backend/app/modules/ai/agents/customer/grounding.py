"""Grounding controller v1 — every numeral must trace to a fact.

The assistant replies in Arabic, so numerals are folded from Arabic-Indic
digits (٠-٩) before matching, and the Arabic decimal separator (٫) folds to
a dot. Spelled Arabic numerals («خمسمية جنيه») are read back into values
by ``app.modules.ai.arabic_numbers`` and held to the same evidence — a
figure does not become sourced by being written in words. One ungrounded
numeral fails the whole reply.

Presence is not binding: a price that belongs to the BLACK variant does
not ground quoting it for the RED one. When the caller passes the
labelled rows behind the facts (``ledger.labelled_facts_from_tool_calls``),
a clause that names a variant's identity (colour/size/sku/distinctive
title word) may only state numbers that row owns, and may only claim an
availability that row has — at least for the labelled facts the tools
actually returned.

Skip contract: the runner calls ``check_grounding`` ONLY when the run has tool
results. The no-tool-results case is owned by ``check_unsourced_numerals``
below: the system prompt makes tools the ONLY source of a number a reply may
state, so a numeral with no successful tool behind it (and not echoed from the
customer's own message) is an unsourced claim, whatever it is about. The
financial-claim guardrail alone cannot see "الاسترجاع خلال 14 يوم" or
"بنقفل الساعة 10", because it only recognises price / stock / money wording.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.core.apparel_axes import canonical_color, canonical_size
from app.modules.ai.arabic_numbers import (
    normalize_arabic_token,
    spelled_numbers,
    spelled_values,
)

_ARABIC_INDIC = str.maketrans(
    {
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
        "٫": ".",
    }
)
_NUMERAL_RE = re.compile(r"\d+(?:\.\d+)?")

CORRECTION_INSTRUCTION = (
    "Your previous draft contained numbers that no tool result supports. "
    "Rewrite the reply using ONLY numbers the tools returned — exact prices, "
    "quantities and counts, never invented or rounded. Keep the same tone, "
    "language, and helpfulness."
)


def extract_numerals(text: str) -> list[str]:
    """Arabic-Indic digits folded to Western, then every numeral as text."""
    return _NUMERAL_RE.findall(text.translate(_ARABIC_INDIC))


def _numeral_matches_fact(numeral: str, fact: str) -> bool:
    """True if numeral numerically equals fact or matches as a discrete number.

    The FACT side folds too: merchant-authored content (store info, knowledge
    items) is full of Arabic-Indic digits, while the model almost always
    writes Western digits. Matching the fact verbatim blocked every grounded
    reply that quoted such content — the reply side folds, so the fact side
    must fold with the same table.
    """
    fact_str = fact.strip().translate(_ARABIC_INDIC)
    # 1. Exact numeric equality (handles precision: 25.5 == 25.50, 100 == 100.00)
    try:
        if Decimal(numeral) == Decimal(fact_str):
            return True
    except (InvalidOperation, ValueError):
        pass

    # 2. Discrete number match in fact text (P1-10: (?<![\w.])N(?![\w.]))
    # Prevents "3" from matching inside UUIDs, hex strings, or longer numerals like "135".
    pattern = re.compile(rf"(?<![\w.]){re.escape(numeral)}(?![\w.])")
    if pattern.search(fact_str):
        return True

    return False


def _fact_values(facts: list[str]) -> set[Decimal]:
    """Every numeric value the facts carry, digits and spelled alike.

    A merchant's knowledge item may itself spell the figure («الاسترجاع
    خلال أربعتاشر يوم»); the reply stating 14 — in digits or words — is
    quoting it either way.
    """
    values: set[Decimal] = set()
    for fact in facts:
        for numeral in extract_numerals(fact):
            try:
                values.add(Decimal(numeral))
            except InvalidOperation:
                continue
        values.update(spelled_values(fact))
    return values


def check_grounding(
    reply: str,
    facts: list[str],
    customer_message: str | None = None,
    *,
    labelled: list[dict] | None = None,
) -> str | None:
    """A failure reason when some numeral matches no fact, else None.

    P1-10: Strict whole-number and Decimal equivalence: the fact "25.50"
    grounds "25.5" or "25.50", and fact "3" grounds "3 قطع", but numeral "3"
    will never match inside a UUID or inside "135". Spelled numerals are
    values like any other: «خمسمية» is grounded by a 500 fact and by
    nothing else. With ``labelled`` rows, a clause naming one variant may
    not borrow another variant's price or availability (see
    ``check_labelled_binding``) — an echo never exempts that binding.

    A numeral echoed from the customer's own message is not a claim either:
    "اشتريت من 25 يوم" answered with "…وحضرتك اشتريت من 25 يوم" restates
    what the customer said, exactly as check_unsourced_numerals already
    allows when no tool ran. Without this, using any tool made the echo
    illegal and a correct policy answer was withheld. The echo is read in
    digits and spelled alike, matching check_unsourced_numerals.
    """
    echoed = extract_numerals(customer_message or "")
    echoed_values = {Decimal(e) for e in echoed} | set(spelled_values(customer_message or ""))
    for numeral in extract_numerals(reply):
        if Decimal(numeral) in echoed_values:
            continue
        if not any(_numeral_matches_fact(numeral, fact) for fact in facts):
            return f"ungrounded numeral: {numeral}"
    fact_values = _fact_values(facts)
    for spelled in spelled_numbers(reply):
        if spelled.value == 0:
            continue  # «صفر» is "none", linguistic — check_unsourced's 0 rule
        if spelled.value not in fact_values and spelled.value not in echoed_values:
            return f"ungrounded spelled numeral: {spelled.text} ({spelled.value})"
    if labelled:
        return check_labelled_binding(reply, labelled)
    return None


# ------------------------------------------------------- labelled binding --

_STATUS_CLAIMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Order matters: the negated forms contain the positive word.
    ("خلص", ("مش متوفر", "غير متوفر", "مش متاح", "مش موجود", "خلص", "نفد", "خلصان")),
    ("قليل", ("قليل", "اخر قطع", "آخر قطع")),
    ("هيتجدد", ("هيتجدد", "هيتوفر قريب", "جاي قريب")),
    ("متوفر", ("متوفر", "متاح", "موجود")),
)
# A قليل row IS available (low), and a هيتجدد row IS out today: claims are
# checked against what the row's status permits saying.
_STATUS_PERMITS = {
    "متوفر": frozenset({"متوفر"}),
    "قليل": frozenset({"متوفر", "قليل"}),
    "خلص": frozenset({"خلص"}),
    "هيتجدد": frozenset({"خلص", "هيتجدد"}),
}
_CLAUSE_SPLIT = re.compile(r"[.!؟?\n،,;؛]+")


def _identity_tokens(labelled: list[dict]) -> list[set[str]]:
    """Per-row identity tokens in comparison form.

    Colour/size labels canonicalise (سوداء = أسود = black, لارج = L), a sku
    is itself, and a title word counts only when it distinguishes: a word
    every row shares («تيشيرت» on both) names the product, not a variant.
    """
    title_tokens: list[set[str]] = []
    for row in labelled:
        title_tokens.append(
            {normalize_arabic_token(t) for t in str(row.get("title") or "").split()}
        )
    shared = set.intersection(*title_tokens) if len(title_tokens) > 1 else set()
    out: list[set[str]] = []
    for row, tokens in zip(labelled, title_tokens, strict=True):
        identity = {t for t in tokens - shared if len(t) > 1}
        for label in row.get("labels") or []:
            for token in str(label).split():
                identity.add(normalize_arabic_token(token))
                identity.add(canonical_color(token))
                identity.add(canonical_size(token))
        out.append({t for t in identity if t})
    return out


def _clause_tokens(clause: str) -> set[str]:
    tokens: set[str] = set()
    for raw in clause.split():
        token = normalize_arabic_token(raw)
        if token.startswith("و") and len(token) > 2:
            tokens.add(token[1:])
        tokens.add(token)
        tokens.add(canonical_color(token))
        tokens.add(canonical_size(token))
    return tokens


def _segments(reply: str, identity: list[set[str]]) -> list[str]:
    """Clauses, further split where «والأسود…» starts a new variant's claim.

    «الأحمر 500 والأسود 300» is two claims in one clause; without the
    split, the swapped «الأحمر 300 والأسود 500» would pass because both
    numbers are owned by SOME mentioned row.
    """
    all_identity = set().union(*identity) if identity else set()
    segments: list[str] = []
    for clause in _CLAUSE_SPLIT.split(reply):
        current: list[str] = []
        for raw in clause.split():
            token = normalize_arabic_token(raw)
            starts_claim = (
                token.startswith("و")
                and len(token) > 2
                and (
                    token[1:] in all_identity
                    or canonical_color(token[1:]) in all_identity
                    or canonical_size(token[1:]) in all_identity
                )
                and current
                and (extract_numerals(" ".join(current)) or spelled_numbers(" ".join(current)))
            )
            if starts_claim:
                segments.append(" ".join(current))
                current = [raw]
            else:
                current.append(raw)
        if current:
            segments.append(" ".join(current))
    return segments


def check_labelled_binding(reply: str, labelled: list[dict]) -> str | None:
    """A failure reason when a clause borrows another row's number/status.

    ``labelled`` rows are ``{labels, title, numbers, price_numbers,
    status}`` dicts (see the ledger / SI response builders). The rule is
    conservative — it only fires on a provable swap: the clause names a
    row's identity, states a number that row does not own but another
    row carries as its price, or claims the one availability the named
    row does not have. Ambiguous pairings (two identities, two prices,
    no clause boundary) are left to the presence gate.
    """
    if len(labelled) < 2:
        return None
    identity = _identity_tokens(labelled)
    for segment in _segments(reply, identity):
        tokens = _clause_tokens(segment)
        mentioned = [i for i, ids in enumerate(identity) if ids & tokens]
        if not mentioned:
            continue
        values = [Decimal(n) for n in extract_numerals(segment)]
        values += spelled_values(segment)
        for value in values:
            if any(value in (labelled[i].get("numbers") or ()) for i in mentioned):
                continue
            owners = [
                i for i, row in enumerate(labelled) if value in (row.get("price_numbers") or ())
            ]
            if owners and not any(i in mentioned for i in owners):
                return f"number {value} belongs to another labelled fact, not the one named"
        folded = " ".join(normalize_arabic_token(t) for t in segment.split())
        claims: set[str] = set()
        for status, phrases in _STATUS_CLAIMS:
            for phrase in phrases:
                needle = " ".join(normalize_arabic_token(p) for p in phrase.split())
                if needle in folded:
                    claims.add(status)
                    # Mask it: «مش متوفر» must not also claim متوفر.
                    folded = folded.replace(needle, " ")
        if len(claims) == 1:
            claim = next(iter(claims))
            for i in mentioned:
                status = labelled[i].get("status")
                if status in _STATUS_PERMITS and claim not in _STATUS_PERMITS[status]:
                    return f"availability {claim} claimed for a labelled fact that is {status}"
    return None


def check_unsourced_numerals(reply: str, customer_message: str | None) -> str | None:
    """A failure reason when a run with NO tool facts still states a number.

    Called only when the run produced no usable facts (no tool ran, none
    succeeded, or the ones that did returned nothing). Then a numeral has two
    legitimate sources: ``0`` ("none"), and the customer's own message.
    "عايز 2 تيشرت" -> "تمام، 2 تيشرت" is an echo, not a claim, and blocking it
    would silence an innocent confirmation. Anything else is a figure the model
    produced from nowhere (a return window, closing hour, delivery time,
    warranty length, size guidance) and the customer must not receive it.

    Same normalisation as ``check_grounding`` (Arabic-Indic digits and the
    Arabic decimal separator fold first), compared numerically, so "١٤" in the
    customer's message covers a reply that says "14" — and spelled forms
    count on both sides, so «عايز تلاتة» covers «تمام، 3» while an invented
    «أربعتاشر يوم» return window is refused like its digit twin.
    """
    echoed: list[Decimal] = []
    for numeral in extract_numerals(customer_message or ""):
        try:
            echoed.append(Decimal(numeral))
        except InvalidOperation:
            continue
    echoed.extend(spelled_values(customer_message or ""))
    for numeral in extract_numerals(reply):
        try:
            value = Decimal(numeral)
        except InvalidOperation:
            return f"unsourced numeral: {numeral}"
        if value != 0 and value not in echoed:
            return f"unsourced numeral: {numeral}"
    for spelled in spelled_numbers(reply):
        if spelled.value != 0 and spelled.value not in echoed:
            return f"unsourced spelled numeral: {spelled.text} ({spelled.value})"
    return None
