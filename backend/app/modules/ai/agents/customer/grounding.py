"""Grounding controller v1 — every numeral must trace to a fact.

The assistant replies in Arabic, so numerals are folded from Arabic-Indic
digits (٠-٩) before matching, and the Arabic decimal separator (٫) folds to
a dot. Spelled Arabic numerals («خمسمية جنيه») are read back into values
by ``app.modules.ai.arabic_numbers`` and held to the same evidence — a
figure does not become sourced by being written in words. One ungrounded
numeral fails the whole reply.

Presence is not binding, in two ways. Kind: a stock count does not
ground a discount claim and a price does not ground a stock claim —
when the caller passes the typed facts behind the flat list
(``ledger.typed_facts_from_tool_calls``: which values the tools
returned AS price / stock / discount), a numeral phrased as one kind
(«السعر 3 جنيه», «متوفر 500 قطعة», «خصم 3%») must be a fact of that
kind, not merely a number that exists somewhere. Variant: a price
that belongs to the BLACK variant does not ground quoting it for the
RED one. When the caller passes the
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
from app.modules.ai.english_numbers import english_numbers, english_values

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
        "٬": ",",  # Arabic thousands separator: ١٬٥٠٠ is 1500, not 1 and 500
    }
)
# Thousands grouping is one numeral: "1,500" / "1,500,000" (a comma with
# exactly three digits after it), never a list comma ("500, 3 قطع").
_NUMERAL_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")

CORRECTION_INSTRUCTION = (
    "Your previous draft contained numbers that no tool result supports. "
    "Rewrite the reply using ONLY numbers the tools returned — exact prices, "
    "quantities and counts, never invented or rounded. Keep the same tone, "
    "language, and helpfulness."
)


def extract_numerals(text: str) -> list[str]:
    """Arabic-Indic digits folded to Western, then every numeral as text.

    Thousands separators fold away: "1,500" extracts as "1500", the value
    a tool fact carries, so a correctly grouped price is grounded instead
    of splitting into an ungrounded "1".
    """
    return [n.replace(",", "") for n in _NUMERAL_RE.findall(text.translate(_ARABIC_INDIC))]


def _numeral_matches_fact(numeral: str, fact: str) -> bool:
    """True if numeral numerically equals fact or matches as a discrete number.

    The FACT side folds too: merchant-authored content (store info, knowledge
    items) is full of Arabic-Indic digits, while the model almost always
    writes Western digits. Matching the fact verbatim blocked every grounded
    reply that quoted such content — the reply side folds, so the fact side
    must fold with the same table.
    """
    fact_str = _THOUSANDS_COMMA_RE.sub("", fact.strip().translate(_ARABIC_INDIC))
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
        values.update(english_values(fact))
    return values


def _clause_values(clause: str) -> set[Decimal]:
    values: set[Decimal] = set()
    for numeral in extract_numerals(clause):
        try:
            values.add(Decimal(numeral))
        except InvalidOperation:
            continue
    values.update(spelled_values(clause))
    values.update(english_values(clause))
    return values


# A customer-stated figure may be echoed back («اشتريت من 25 يوم» ->
# «حضرتك اشتريت من 25 يوم», «عايز 10» -> «مش 10، المتاح 3») — that is the
# customer's own fact about themselves, and withholding it handed two
# answerable conversations to a human. The echo is NOT a licence to
# affirm a price the customer invented («هاخده بـ50 جنيه» -> «تمام 50
# جنيه»): a numeral in a money/discount clause still needs a tool fact.
_MONEY_CLAUSE = re.compile(
    r"جنيه|سعر|خصم|تخفيض|%|٪|percent|pounds?|egp|discount|price",
    re.IGNORECASE,
)
_CLAUSE_SPLIT_EARLY = re.compile(r"[.!؟?\n،,;؛]+")


def _fold_thousands(text: str) -> str:
    """Drop thousands commas so clause splits / keyword scans see 1500 whole."""
    return _THOUSANDS_COMMA_RE.sub("", text.translate(_ARABIC_INDIC))


def _customer_values(customer_message: str | None) -> set[Decimal]:
    """Customer-stated numerals that may be echoed: non-money clauses only.

    A figure the customer stated AS money («هاخده بـ50 جنيه») is a price
    they invented, not a fact about themselves, so it never becomes
    echoable — however the reply phrases it, currency word or not.
    """
    values: set[Decimal] = set()
    for clause in _CLAUSE_SPLIT_EARLY.split(_fold_thousands(customer_message or "")):
        if not _MONEY_CLAUSE.search(clause):
            values.update(_clause_values(clause))
    return values


def _echoed(reply: str, value: Decimal, customer_values: set[Decimal]) -> bool:
    """True when ``value`` is the customer's own figure, echoed non-monetarily.

    Every clause stating the value must be free of money wording: one
    money clause carrying it («50 جنيه») is a price affirmation, and the
    customer's say-so never grounds that.
    """
    if value not in customer_values:
        return False
    for clause in _CLAUSE_SPLIT_EARLY.split(_fold_thousands(reply)):
        if value in _clause_values(clause) and _MONEY_CLAUSE.search(clause):
            return False
    return True


# ------------------------------------------------------- kind binding --
#
# A numeral phrased as one KIND of fact must trace to a fact of that
# kind. The flat fact list cannot prove kind ("500" + "3" is a price
# and a stock count, or a price and a discount — identical flat), so
# kind evidence comes from, in order: the caller's typed facts (ledger
# keys: which values tools returned AS price/stock/discount), labelled
# rows, and inference from fact text that names its own kind («خصم
# 20٪» in a knowledge item) or money-shaped serialization ("500.00"
# is how this codebase writes a Decimal price; a stock count is "3").
# Enforcement is conservative: it only fires on a provable borrow —
# the claimed kind is known and the value is not in it, or the value
# is known to belong to another kind, or a discount is claimed while
# typed evidence exists but no discount fact does. A price quoted
# from free text with no price-typed fact still passes presence.

_KIND_KEYWORDS: dict[str, tuple[str, ...]] = {
    "discount": ("خصم", "تخفيض", "discount", "percent off", "% off", "off today", "save"),
    "price": (
        "جنيه",
        "سعر",
        "عربون",
        "تكلفة",
        "egp",
        "pounds",
        "pound",
        "price",
        "deposit",
        "cost",
        "total",
    ),
    "stock": (
        "قطعة",
        "قطع",
        "متوفر",
        "متاح",
        "مخزون",
        "باقي",
        "available",
        "stock",
        "remaining",
        "left",
        "pieces",
    ),
}
# A nearer unit word means the numeral measures THAT, not a kind above:
# «مقاس 42 متوفر» is a size, «الشحن خلال 3 أيام» is a duration.
# «مقاس 42» labels the numeral before it; every other unit follows it
# («3 أيام», «42 سم») — «يوم» BEFORE a price («سعر اليوم 3 جنيه»)
# measures nothing and must not suppress the price kind.
_KIND_SUPPRESSORS_BEFORE = ("مقاس", "size")
_KIND_SUPPRESSORS = (
    "يوم",
    "أيام",
    "ايام",
    "ساعة",
    "شهر",
    "سنة",
    "كيلو",
    "سم",
    "متر",
    "دقيقة",
    "days",
    "day",
    "hours",
    "hour",
    "kg",
    "cm",
)
_KIND_WINDOW = 30  # chars between numeral and its kind word, at most
_CLAUSE_BOUNDARY = re.compile(r"[.!؟?\n،,;؛]")


def _keyword_spans(
    folded: str, keywords: tuple[str, ...], *, whole_word: bool = False
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for keyword in keywords:
        if keyword.isascii():
            pattern = re.compile(rf"(?<![a-z]){re.escape(keyword)}(?![a-z])")
        elif whole_word:
            # Unit words only as words (optionally ال-prefixed): «سم»
            # inside «خمسمية» and «يوم» inside «اليوم» measure nothing.
            pattern = re.compile(rf"(?<![\w])(?:ال)?{re.escape(keyword)}(?![\w])")
        else:
            pattern = re.compile(re.escape(keyword))
        spans.extend((m.start(), m.end()) for m in pattern.finditer(folded))
    return spans


def _claim_kind(text: str, start: int, end: int) -> str | None:
    """The kind a numeral at [start, end) is phrased as, or None.

    Nearest kind word wins («3 قطع بـ500 جنيه»: 3 is stock, 500 is
    price, though both words share the clause); a kind word across a
    clause boundary does not reach («السعر 500. متوفر 3»); a nearer
    unit word suppresses the kind («مقاس 42 متوفر»).
    """
    folded = _fold_thousands(text).lower()
    # _fold_thousands can shorten the text (thousands commas drop), so
    # re-derive the numeral's span in folded coordinates.
    folded_start = len(_fold_thousands(text[:start]))
    end = folded_start + len(_fold_thousands(text[start:end]))
    start = folded_start
    best: tuple[int, str] | None = None
    for kind, keywords in _KIND_KEYWORDS.items():
        for k_start, k_end in _keyword_spans(folded, keywords):
            if k_start < end and k_end > start:
                continue  # the numeral's own letters are not its kind word
            gap = folded[k_end:start] if k_end <= start else folded[end:k_start]
            if _CLAUSE_BOUNDARY.search(gap):
                continue
            distance = len(gap)
            if distance <= _KIND_WINDOW and (best is None or distance < best[0]):
                best = (distance, kind)
    if best is None:
        return None
    suppressors = [
        (span, True) for span in _keyword_spans(folded, _KIND_SUPPRESSORS_BEFORE, whole_word=True)
    ] + [(span, False) for span in _keyword_spans(folded, _KIND_SUPPRESSORS, whole_word=True)]
    for (s_start, s_end), before in suppressors:
        if s_start < end and s_end > start:
            continue
        if before and s_end > start:
            continue
        if not before and s_start < end:
            continue
        gap = folded[s_end:start] if s_end <= start else folded[end:s_start]
        if _CLAUSE_BOUNDARY.search(gap):
            continue
        if len(gap) <= best[0]:
            return None
    return best[1]


def _typed_kind_sets(
    facts: list[str],
    labelled: list[dict] | None,
    typed: dict | None,
) -> dict[str, set[Decimal]]:
    sets: dict[str, set[Decimal]] = {kind: set() for kind in _KIND_KEYWORDS}
    for kind, values in (typed or {}).items():
        if kind not in sets:
            continue
        for value in values or ():
            try:
                sets[kind].add(Decimal(str(value)))
            except InvalidOperation:
                continue
    for row in labelled or ():
        for kind, key in (
            ("price", "price_numbers"),
            ("stock", "stock_numbers"),
            ("discount", "discount_numbers"),
        ):
            for value in row.get(key) or ():
                try:
                    sets[kind].add(Decimal(str(value)))
                except InvalidOperation:
                    continue
    for fact in facts:
        folded = _fold_thousands(fact)
        if re.fullmatch(r"-?\d+\.\d{2}", folded.strip()):
            sets["price"].add(Decimal(folded.strip()))
            continue
        for match in _NUMERAL_RE.finditer(fact.translate(_ARABIC_INDIC)):
            kind = _claim_kind(fact, match.start(), match.end())
            if kind is not None:
                sets[kind].add(Decimal(match.group(0).replace(",", "")))
    return sets


def _check_kind_binding(
    reply: str,
    claims: list[tuple[Decimal, int, int]],
    facts: list[str],
    labelled: list[dict] | None,
    typed: dict | None,
    fact_values: set[Decimal],
) -> str | None:
    sets = _typed_kind_sets(facts, labelled, typed)
    for value, start, end in claims:
        if value == 0:
            continue
        kind = _claim_kind(reply, start, end)
        if kind is None or value in sets[kind]:
            continue
        if sets[kind]:
            return f"{kind} claim {value} is not a {kind} fact"
        borrowed = [other for other in sets if other != kind and value in sets[other]]
        if borrowed:
            return f"{kind} claim {value} borrows a {borrowed[0]} fact"
        if kind == "discount" and (any(sets.values()) or len(fact_values) > 1):
            # A discount percent is a distinct claim: with typed
            # evidence (or several untyped facts) and no discount
            # fact among them, the percent came from some other
            # number. A lone fact may BE the discount («25% off»
            # against a single 25), so that shape stays legal.
            return f"discount claim {value} has no discount fact"
    return None


def check_kind_binding(
    reply: str,
    *,
    typed: dict | None = None,
    labelled: list[dict] | None = None,
) -> str | None:
    """Kind binding alone, for callers with their own numeral gate.

    The owner assistant already proves every numeral traces to typed
    measured evidence (response.validate_answer); what it lacked was
    the kind check — a stock count phrased as a price, a price phrased
    as pieces. This runs exactly that half against typed evidence,
    without re-admitting raw payload digit runs the way the flat fact
    list would.
    """
    claims: list[tuple[Decimal, int, int]] = [
        (Decimal(m.group(0).replace(",", "")), m.start(), m.end())
        for m in _NUMERAL_RE.finditer(reply.translate(_ARABIC_INDIC))
    ]
    claims += [(sp.value, sp.start, sp.end) for sp in spelled_numbers(reply)]
    # Provable borrows only: the value is measured evidence of ANOTHER
    # kind and not of the claimed kind. A numeral that is in no kind
    # set (a colour count, a derived figure the caller's own gate
    # already proved) is not this check's to refuse.
    sets = _typed_kind_sets([], labelled, typed)
    for value, start, end in claims:
        if value == 0:
            continue
        kind = _claim_kind(reply, start, end)
        if kind is None or value in sets[kind]:
            continue
        borrowed = [other for other in sets if other != kind and value in sets[other]]
        if borrowed:
            return f"{kind} claim {value} borrows a {borrowed[0]} fact"
    return None


def check_grounding(
    reply: str,
    facts: list[str],
    *,
    labelled: list[dict] | None = None,
    typed: dict | None = None,
    customer_message: str | None = None,
) -> str | None:
    """A failure reason when some numeral matches no fact, else None.

    P1-10: Strict whole-number and Decimal equivalence: the fact "25.50"
    grounds "25.5" or "25.50", and fact "3" grounds "3 قطع", but numeral "3"
    will never match inside a UUID or inside "135". Spelled numerals are
    values like any other: «خمسمية» is grounded by a 500 fact and by
    nothing else. With ``typed`` facts (and labelled rows), a numeral
    phrased as price/stock/discount must be a fact of that kind — the
    stock count cannot ground «خصم 3%» and the price cannot ground
    «متوفر 500 قطعة». With ``labelled`` rows, a clause naming one
    variant may not borrow another variant's price or availability
    (see ``check_labelled_binding``).
    """
    fact_values = _fact_values(facts)
    customer_values = _customer_values(customer_message)
    # Digit fractions (1/2) are one value, not the numerals 1 and 2: blank
    # their spans before the digit scan, then judge the fraction itself.
    english = english_numbers(reply)
    digit_reply = reply
    for number in english:
        if "/" in number.text:
            digit_reply = (
                digit_reply[: number.start]
                + " " * (number.end - number.start)
                + digit_reply[number.end :]
            )
    for numeral in extract_numerals(digit_reply):
        if any(_numeral_matches_fact(numeral, fact) for fact in facts):
            continue
        if _echoed(reply, Decimal(numeral), customer_values):
            continue
        return f"ungrounded numeral: {numeral}"
    for spelled in spelled_numbers(reply):
        if spelled.value == 0:
            continue  # «صفر» is "none", linguistic — check_unsourced's 0 rule
        if spelled.value in fact_values:
            continue
        if _echoed(reply, spelled.value, customer_values):
            continue
        return f"ungrounded spelled numeral: {spelled.text} ({spelled.value})"
    for number in english:
        if number.value == 0:
            continue  # «zero» is "none", same rule as صفر
        if number.value in fact_values:
            continue
        if number.percent_equivalent is not None and number.percent_equivalent in fact_values:
            continue  # «half price» against a tool-returned 50 (percent)
        if _echoed(reply, number.value, customer_values):
            continue
        return f"ungrounded spelled numeral: {number.text} ({number.value})"
    claims: list[tuple[Decimal, int, int]] = [
        (Decimal(m.group(0).replace(",", "")), m.start(), m.end())
        for m in _NUMERAL_RE.finditer(digit_reply.translate(_ARABIC_INDIC))
    ]
    claims += [(sp.value, sp.start, sp.end) for sp in spelled_numbers(reply)]
    for number in english:
        # «half price» against a 50 fact claims the 50, not the 0.5.
        value = number.value
        if (
            value not in fact_values
            and number.percent_equivalent is not None
            and number.percent_equivalent in fact_values
        ):
            value = number.percent_equivalent
        claims.append((value, number.start, number.end))
    kind_failure = _check_kind_binding(reply, claims, facts, labelled, typed, fact_values)
    if kind_failure is not None:
        return kind_failure
    if labelled:
        binding = check_labelled_binding(reply, labelled)
        if binding is not None:
            return binding
    return check_entity_grounding(
        reply, facts, labelled=labelled, customer_message=customer_message
    )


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
    for clause in _CLAUSE_SPLIT.split(_fold_thousands(reply)):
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
        values += english_values(segment)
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


# ------------------------------------------------------- entity claims --
#
# The numeric gate cannot see a non-numeric invention: "متوفر باللون
# الأحمر" when the tool returned only black, or "خامة قطن ١٠٠٪" with no
# material fact, passed every check. Entity grounding holds the three
# attribute families a reply can invent about apparel — colour, size
# word, material — to the same evidence: each claimed value must appear
# in the tool facts, the labelled rows, or the customer's own message
# (echoing what they asked for is not a claim about the shelf).

_COLOUR_WORDS = (
    "اسود",
    "سوداء",
    "black",
    "ابيض",
    "بيضاء",
    "white",
    "احمر",
    "حمراء",
    "red",
    "ازرق",
    "زرقاء",
    "blue",
    "اخضر",
    "خضراء",
    "green",
    "اصفر",
    "صفراء",
    "yellow",
    "رمادي",
    "رصاصي",
    "gray",
    "grey",
    "بني",
    "brown",
    "بيج",
    "beige",
    "وردي",
    "بينك",
    "pink",
    "بنفسجي",
    "موف",
    "purple",
    "برتقالي",
    "orange",
    "كحلي",
    "navy",
    "زيتي",
    "olive",
    "عنابي",
    "نبيتي",
    "burgundy",
    "ذهبي",
    "دهبي",
    "gold",
    "فضي",
    "silver",
    "سماوي",
    "لبني",
    "تركوازي",
    "فيروزي",
    "turquoise",
    "كريمي",
    "cream",
    "خردلي",
    "mustard",
    "جملي",
    "camel",
    "فوشيا",
    "fuchsia",
    "خوخي",
    "peach",
    "نعناعي",
    "mint",
)
_SIZE_WORDS = (
    "سمول",
    "small",
    "ميديم",
    "medium",
    "لارج",
    "large",
    "اكس لارج",
    "extra large",
    "دبل اكس",
)
_MATERIAL_WORDS = (
    "قطن",
    "cotton",
    "جلد",
    "leather",
    "صوف",
    "wool",
    "كتان",
    "linen",
    "حرير",
    "silk",
    "بوليستر",
    "polyester",
    "جينز",
    "denim",
    "شيفون",
    "chiffon",
    "ساتان",
    "satin",
    "مخمل",
    "velvet",
    "كشمير",
    "cashmere",
    "ليكرا",
    "lycra",
    "ضد الميه",
    "ضد المياه",
    "waterproof",
    "مبطن",
    "فرو",
    "fur",
)


def _entity_corpus(facts: list[str], labelled, customer_message) -> str:
    parts = list(facts or [])
    for row in labelled or []:
        parts.append(str(row.get("title") or ""))
        parts.extend(str(label) for label in row.get("labels") or [])
    if customer_message:
        parts.append(customer_message)
    return " ".join(normalize_arabic_token(t) for t in " ".join(parts).split())


def check_entity_grounding(
    reply: str,
    facts: list[str],
    *,
    labelled: list[dict] | None = None,
    customer_message: str | None = None,
) -> str | None:
    """A failure reason when a colour/size/material claim has no evidence."""
    corpus = _entity_corpus(facts, labelled, customer_message)
    corpus_tokens = set(corpus.split())
    corpus_colours = {canonical_color(t) for t in corpus_tokens}
    corpus_sizes = {canonical_size(t) for t in corpus_tokens}
    folded_reply = " ".join(normalize_arabic_token(t) for t in reply.split())
    reply_tokens = folded_reply.split()
    for token in reply_tokens:
        bare = token[1:] if token.startswith("و") and len(token) > 2 else token
        candidates = {token, bare}
        # «الأسود» / «والأحمر»: the definite article is not part of the claim.
        candidates |= {c[2:] for c in list(candidates) if c.startswith("ال") and len(c) > 4}
        for candidate in candidates:
            if candidate in _COLOUR_WORDS and canonical_color(candidate) not in corpus_colours:
                return f"ungrounded colour claim: {candidate}"
            if candidate in _SIZE_WORDS and canonical_size(candidate) not in corpus_sizes:
                return f"ungrounded size claim: {candidate}"
    for phrase in _SIZE_WORDS:
        if " " in phrase and phrase in folded_reply and phrase not in corpus:
            # Multi-word size ("اكس لارج") — grounded only if the corpus
            # carries the phrase or its canonical form.
            if canonical_size(phrase) not in corpus_sizes:
                return f"ungrounded size claim: {phrase}"
    reply_token_set = set(reply_tokens) | {
        t[2:] for t in reply_tokens if t.startswith("ال") and len(t) > 4
    }
    for material in _MATERIAL_WORDS:
        needle = " ".join(normalize_arabic_token(t) for t in material.split())
        # Single words match whole tokens only: «فرو» inside «فروق
        # الأسعار» is not a fur claim.
        claimed = needle in reply_token_set if " " not in needle else needle in folded_reply
        if claimed and needle not in corpus:
            return f"ungrounded material claim: {material}"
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
    echoed.extend(english_values(customer_message or ""))
    # Digit fractions are one value (see check_grounding).
    english = english_numbers(reply)
    digit_reply = reply
    for number in english:
        if "/" in number.text:
            digit_reply = (
                digit_reply[: number.start]
                + " " * (number.end - number.start)
                + digit_reply[number.end :]
            )
    for numeral in extract_numerals(digit_reply):
        try:
            value = Decimal(numeral)
        except InvalidOperation:
            return f"unsourced numeral: {numeral}"
        if value != 0 and value not in echoed:
            return f"unsourced numeral: {numeral}"
    for spelled in spelled_numbers(reply):
        if spelled.value != 0 and spelled.value not in echoed:
            return f"unsourced spelled numeral: {spelled.text} ({spelled.value})"
    for number in english:
        if number.value != 0 and number.value not in echoed:
            return f"unsourced spelled numeral: {number.text} ({number.value})"
    return None
