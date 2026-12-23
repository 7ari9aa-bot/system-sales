"""Spelled English numerals and fractions — the Arabic gate's other language.

The customer agent answers in the customer's language, so an English
conversation could state «two hundred fifty pounds» or «half price» past
every numeral gate that only read digits and spelled Arabic. This module
reads the English forms back into values so grounding holds them to the
same evidence.

Scope, deliberately narrow (the safe subset):

* cardinals zero..millions, compounds with hyphens and «and»
  (two hundred and fifty = 250), and «point» decimals (two point five).
  NOT ordinals (first/third as positions), NOT «a/an» as one.
* standalone «one» only with a count/money context («one left»,
  «one pound») — bare «one» is usually a pronoun («the one you asked»).
* fractions only where they carry a commercial claim: digit fractions
  (1/2) anywhere, spelled half/quarter/thirds only next to price / off /
  percent / discount wording. «half an hour» is linguistic, not a claim
  grounding should police.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_UNITS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_SCALES = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
# Words that make a standalone «one» (or a spelled fraction) a claim.
_CONTEXT = frozenset(
    {
        "pound",
        "pounds",
        "egp",
        "dollar",
        "dollars",
        "percent",
        "%",
        "price",
        "off",
        "discount",
        "left",
        "remaining",
        "piece",
        "pieces",
        "item",
        "items",
        "day",
        "days",
        "hour",
        "hours",
        "size",
        "sizes",
    }
)
_FRACTION_WORDS = {
    "half": Decimal("0.5"),
    "halves": Decimal("0.5"),
    "quarter": Decimal("0.25"),
    "quarters": Decimal("0.25"),
    "third": Decimal(1) / Decimal(3),
    "thirds": Decimal(1) / Decimal(3),
    "fourth": Decimal("0.25"),
    "fourths": Decimal("0.25"),
}
_TOKEN_RE = re.compile(r"[a-z]+(?:-[a-z]+)*|%|\d+/\d+")
_DIGIT_FRACTION_RE = re.compile(r"(?<![\w.])(\d+)\s*/\s*(\d+)(?![\w.])")


@dataclass(frozen=True)
class EnglishNumber:
    value: Decimal
    text: str
    start: int
    end: int
    # A fraction may be grounded by its percent equivalent in the facts
    # («half price» against a tool-returned 50 percent discount).
    percent_equivalent: Decimal | None = None


def _tokens(text: str) -> list[tuple[str, int, int]]:
    """Lowercased word tokens; hyphenated compounds split in place."""
    out: list[tuple[str, int, int]] = []
    for match in _TOKEN_RE.finditer(text.lower()):
        word = match.group(0)
        if "-" in word and not word[0].isdigit():
            offset = match.start()
            for part in word.split("-"):
                out.append((part, offset, offset + len(part)))
                offset += len(part) + 1
        else:
            out.append((word, match.start(), match.end()))
    return out


def _is_number_word(word: str) -> bool:
    return word in _UNITS or word in _TENS or word == "hundred" or word in _SCALES


def english_numbers(text: str) -> list[EnglishNumber]:
    """Every spelled English cardinal / commercial fraction in ``text``."""
    text = text or ""
    out: list[EnglishNumber] = []

    # Digit fractions first: extract_numerals would otherwise read 1/2 as
    # the two unrelated numerals 1 and 2.
    for match in _DIGIT_FRACTION_RE.finditer(text):
        numerator, denominator = int(match.group(1)), int(match.group(2))
        if denominator == 0 or numerator > denominator * 10:
            continue  # a ratio/date fragment, not a fraction claim
        value = Decimal(numerator) / Decimal(denominator)
        out.append(
            EnglishNumber(
                value=value,
                text=match.group(0),
                start=match.start(),
                end=match.end(),
                percent_equivalent=value * 100,
            )
        )

    tokens = _tokens(text)
    i = 0
    while i < len(tokens):
        word = tokens[i][0]
        # Spelled fraction with commercial context, optionally counted
        # («three quarters off», «a half price» — the count multiplies).
        if word in _FRACTION_WORDS or (
            word in _UNITS and i + 1 < len(tokens) and tokens[i + 1][0] in _FRACTION_WORDS
        ):
            counted = word in _UNITS
            frac_index = i + 1 if counted else i
            frac_word = tokens[frac_index][0]
            # Adjacent commercial wording only: «half price», «a third
            # off». A window would read «the third size, price is…» as a
            # fraction claim and block an innocent reply.
            nxt = tokens[frac_index + 1][0] if frac_index + 1 < len(tokens) else ""
            if nxt in {"price", "off", "percent", "discount", "%"}:
                count = _UNITS[word] if counted else 1
                value = _FRACTION_WORDS[frac_word] * count
                if value <= 1:
                    out.append(
                        EnglishNumber(
                            value=value,
                            text=text[tokens[i][1] : tokens[frac_index][2]],
                            start=tokens[i][1],
                            end=tokens[frac_index][2],
                            percent_equivalent=value * 100,
                        )
                    )
                    i = frac_index + 1
                    continue
            i += 1
            continue
        if not _is_number_word(word):
            i += 1
            continue
        # Maximal cardinal compound: units/tens/hundred/scales joined by
        # «and», plus an optional «point» decimal tail.
        total = 0
        current = 0
        j = i
        seen = False
        while j < len(tokens):
            w = tokens[j][0]
            if w == "and" and seen and j + 1 < len(tokens) and _is_number_word(tokens[j + 1][0]):
                j += 1
                continue
            if w in _UNITS:
                current += _UNITS[w]
            elif w in _TENS:
                current += _TENS[w]
            elif w == "hundred":
                current = (current or 1) * 100
            elif w in _SCALES:
                total += (current or 1) * _SCALES[w]
                current = 0
            else:
                break
            seen = True
            j += 1
        value = Decimal(total + current)
        end_index = j - 1
        # «two point five» / «two point five zero»
        if (
            j < len(tokens)
            and tokens[j][0] == "point"
            and j + 1 < len(tokens)
            and tokens[j + 1][0] in _UNITS
            and _UNITS[tokens[j + 1][0]] < 10
        ):
            digits = []
            k = j + 1
            while k < len(tokens) and tokens[k][0] in _UNITS and _UNITS[tokens[k][0]] < 10:
                digits.append(str(_UNITS[tokens[k][0]]))
                k += 1
            value = Decimal(f"{total + current}.{''.join(digits)}")
            end_index = k - 1
            j = k
        # Standalone «one» is a pronoun until context makes it a count.
        if j - i == 1 and word == "one":
            nxt = tokens[i + 1][0] if i + 1 < len(tokens) else ""
            prev = tokens[i - 1][0] if i > 0 else ""
            if nxt not in _CONTEXT and prev not in {"only", "just"}:
                i = j
                continue
        out.append(
            EnglishNumber(
                value=value,
                text=text[tokens[i][1] : tokens[end_index][2]],
                start=tokens[i][1],
                end=tokens[end_index][2],
            )
        )
        i = j
    return sorted(out, key=lambda n: n.start)


def english_values(text: str) -> list[Decimal]:
    return [number.value for number in english_numbers(text)]
