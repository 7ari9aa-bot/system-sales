"""Canonical contact handles — the vocabulary identity resolution matches on.

Identity resolution used to be exact-string, so one human typing
``+20 100 123 4567``, ``00201001234567`` and ``01001234567`` created three
customers. Every write and every contact lookup goes through here first.

Stdlib-only on purpose: this is imported from inside DB transactions, so it
must never drag a session, SQLAlchemy or FastAPI in. The single app import is
``app.core.errors``, which is itself dependency-free, so the refusal the
caller sees is the project's own ``ValidationError`` (HTTP 400).

The honest limit: Egypt is the only market whose *national* formats are
understood without a country hint. International numbers must already carry
``+``. There is no worldwide prefix solver, and a number that cannot be
canonicalized is refused rather than stored as a guessed ``+…`` string — a
poisoned identity key is worse than a rejected row.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

from app.core.country import get_country, list_countries
from app.core.errors import ValidationError

# 20 = Egypt, this system's default market (GAP M12 names it explicitly).
DEFAULT_COUNTRY_CODE = "20"
_TRUNK_PREFIX = "0"
_INTL_DIAL_PREFIX = "00"
# ITU-T E.164: max 15 digits. The floor of 8 keeps short junk ("12345") out of
# a field that is a uniqueness key.
_MAX_E164_DIGITS = 15
_MIN_E164_DIGITS = 8
# Egyptian national numbers: 10 digits for mobile (01x…), 9 for a landline.
# Anything else is a guess, so it is refused.
_EG_NATIONAL_LENGTHS = (9, 10)

_SEPARATORS = re.compile(r"[\s().\-\u2013\u2014]")
_WHITESPACE = re.compile(r"\s")

# The deleted ``normalize_phone_e164`` defaulted to IRAQ, so it wrapped Egyptian
# digits in ``+964``. That prefix is what the corruption detector looks for.
LEGACY_DEFAULT_COUNTRY_CODE = "964"


class ContactNormalizationError(ValidationError):
    """A handle that cannot be canonicalized; refuses the write, not the human."""


def _digits(body: str, raw: str) -> str:
    if not body or not body.isdigit():
        raise ContactNormalizationError(f"phone '{raw}' is not a dialable number")
    return body


def _e164(digits: str, raw: str) -> str:
    if not _MIN_E164_DIGITS <= len(digits) <= _MAX_E164_DIGITS:
        raise ContactNormalizationError(
            f"phone '{raw}' is not a complete international number "
            f"({_MIN_E164_DIGITS}-{_MAX_E164_DIGITS} digits required)"
        )
    return f"+{digits}"


def _resolve_market(hint: str) -> tuple[str, tuple[int, ...], str]:
    """Returns (calling_code, allowed_national_lengths, trunk_prefix) for a market."""
    cleaned = (hint or "").strip().upper()
    # 1. Look up by ISO code (EG, SA, AE, QA...)
    country = get_country(cleaned)
    if country is not None:
        return country.phone_code, country.phone_national_lengths, country.phone_trunk_prefix

    # 2. Look up by calling code (20, 966, 971, 974...)
    for c in list_countries(include_hidden=True):
        if c.phone_code == cleaned:
            return c.phone_code, c.phone_national_lengths, c.phone_trunk_prefix

    # Fallback to legacy default (Egypt)
    return cleaned or DEFAULT_COUNTRY_CODE, _EG_NATIONAL_LENGTHS, _TRUNK_PREFIX


def normalize_phone(
    raw: str | None, *, default_country_code: str = DEFAULT_COUNTRY_CODE
) -> str | None:
    """E.164 (``+`` + country code + national number) or nothing.

    ``None``/blank normalizes to ``None`` (no contact given); an unparseable
    value raises instead of returning a string that only looks canonical.
    ``default_country_code`` accepts an ISO alpha-2 code ("EG", "SA", "AE", "QA")
    or a numeric calling code ("20", "966", "971", "974").
    """
    if raw is None:
        return None
    value = _SEPARATORS.sub("", raw)
    if not value:
        return None

    if value.startswith("+"):
        return _e164(_digits(value[1:], raw), raw)

    if value.startswith(_INTL_DIAL_PREFIX):
        body = _digits(value[len(_INTL_DIAL_PREFIX) :], raw)
        if body.startswith(_TRUNK_PREFIX):
            raise ContactNormalizationError(
                f"phone '{raw}' has no usable country code after its '00' prefix"
            )
        return _e164(body, raw)

    if not value.isdigit():
        raise ContactNormalizationError(f"phone '{raw}' is not a dialable number")

    calling_code, allowed_lengths, trunk_prefix = _resolve_market(default_country_code)

    if trunk_prefix and value.startswith(trunk_prefix):
        national = _digits(value[len(trunk_prefix) :], raw)
        return _market_national(national, raw, calling_code, allowed_lengths, trunk_prefix)

    # No trunk prefix: either '<CC><national>' or the bare national number of
    # the default market.
    if value.startswith(calling_code):
        national = value[len(calling_code) :]
        if national:
            return _market_national(national, raw, calling_code, allowed_lengths, trunk_prefix)
    return _market_national(value, raw, calling_code, allowed_lengths, trunk_prefix)


def _market_national(
    national: str,
    raw: str,
    calling_code: str,
    allowed_lengths: tuple[int, ...],
    trunk_prefix: str,
) -> str:
    if trunk_prefix and national.startswith(trunk_prefix):
        raise ContactNormalizationError(
            f"phone '{raw}' cannot be canonicalized without a country hint; "
            "send it in international (+…) form"
        )
    if len(national) in allowed_lengths:
        return _e164(f"{calling_code}{national}", raw)
    raise ContactNormalizationError(
        f"phone '{raw}' cannot be canonicalized without a country hint; "
        "send it in international (+…) form"
    )


def _eg_national(national: str, raw: str, default_country_code: str) -> str:
    """Legacy helper preserved for backward compatibility."""
    calling_code, allowed_lengths, trunk = _resolve_market(default_country_code)
    return _market_national(national, raw, calling_code, allowed_lengths, trunk)


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def validate_mobile_phone(raw: str | None, *, country_code: str | None = None) -> str | None:
    """A real MOBILE number in E.164, or ``None`` when none was given.

    Stricter than :func:`normalize_phone`, which canonicalises customer
    contacts (landlines included): a signup phone is the owner's
    phone/WhatsApp, so it must match the market's own mobile pattern
    (``CountrySpec.phone_national_regex`` — Egyptian mobile for +20, Saudi
    mobile for +966, and the same for the waitlist markets). A dial code in
    the number names its own country, whatever the shop's country is; a
    national number is read in ``country_code`` (Egypt when unknown).
    Arabic-Indic digits are accepted, as owners type them. An unknown dial
    code must still be a plausible E.164 number. Anything else — "123", a
    landline, a wrong prefix — raises instead of being stored.
    """
    if raw is None:
        return None
    value = _SEPARATORS.sub("", raw.translate(_ARABIC_DIGITS))
    if not value:
        return None

    def _mobile(country, national: str) -> str | None:
        if not re.fullmatch(country.phone_national_regex, national):
            return None
        trunk = country.phone_trunk_prefix
        if trunk and national.startswith(trunk):
            national = national[len(trunk) :]
        return f"+{country.phone_code}{national}"

    def _refuse() -> None:
        raise ContactNormalizationError(
            "phone is not a valid mobile number; enter a mobile number "
            "with its country code, e.g. +201012345678"
        )

    if value.startswith("+") or value.startswith(_INTL_DIAL_PREFIX):
        digits = value[1:] if value.startswith("+") else value[len(_INTL_DIAL_PREFIX) :]
        if not digits.isdigit():
            _refuse()
        # Longest calling code first, so +966… is never read as +9…
        for country in sorted(
            list_countries(include_hidden=True), key=lambda c: -len(c.phone_code)
        ):
            if digits.startswith(country.phone_code):
                canonical = _mobile(country, digits[len(country.phone_code) :])
                if canonical is None:
                    _refuse()
                return canonical
        if re.fullmatch(r"[1-9]\d{7,14}", digits):
            return f"+{digits}"
        _refuse()

    if not value.isdigit():
        _refuse()
    country = get_country(country_code) or get_country("EG")
    canonical = _mobile(country, value)
    if canonical is not None:
        return canonical
    # "201012345678" / "966512345678": calling code without the plus.
    if value.startswith(country.phone_code):
        canonical = _mobile(country, value[len(country.phone_code) :])
        if canonical is not None:
            return canonical
    _refuse()
    return None  # unreachable; _refuse raises


def normalize_email(raw: str | None) -> str | None:
    """Trimmed, lowercased ``local@domain`` — the only form worth matching on."""
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    if value.count("@") != 1:
        raise ContactNormalizationError(f"email '{raw}' must contain exactly one @")
    if _WHITESPACE.search(value):
        raise ContactNormalizationError(f"email '{raw}' contains whitespace")
    local, domain = value.split("@")
    if not local or not domain:
        raise ContactNormalizationError(f"email '{raw}' is missing a local or domain part")
    return f"{local.lower()}@{domain.lower()}"


def phone_candidates(
    raw: str | None, *, default_country_code: str = DEFAULT_COUNTRY_CODE
) -> list[str]:
    """Values a stored customer may answer to, canonical first.

    The raw spelling stays in the list because rows written before this layer
    hold it verbatim — a backfill is a separate decision. When the value is
    unparseable there is no canonical form to try, so it matches as itself
    (exact-string, the pre-M12 behavior) instead of raising.
    """
    if raw is None or not raw.strip():
        return []
    fallback = _SEPARATORS.sub("", raw)
    try:
        canonical = normalize_phone(raw, default_country_code=default_country_code)
    except ContactNormalizationError:
        return [fallback] if fallback else []
    return [canonical] if canonical == fallback else [canonical, fallback]


def _phone_like(raw: str | None) -> str | None:
    """The compact spelling when ``raw`` is only a phone number, else None.

    Separators and Arabic-Indic digits are presentation, not identity, so
    they come off here; anything with letters in it is a name or a code,
    not a phone search, and answers None rather than a guessed number.
    """
    if raw is None:
        return None
    value = _SEPARATORS.sub("", raw.translate(_ARABIC_DIGITS)).strip()
    if not value:
        return None
    body = value[1:] if value.startswith("+") else value
    return value if body.isdigit() else None


def phone_search_candidates(raw: str | None) -> list[str]:
    """Canonical forms a SEARCH for this number may match, every market.

    ``phone_candidates`` answers an identity question — which stored row IS
    this person — so it reads a local number in ONE market (Egypt by
    default) and must never widen: resolving «0512345678» as Saudi there
    could adopt the wrong customer. A search asks the opposite question —
    which rows might the searcher mean — and the searcher does not say
    which market they typed in: a Saudi shop's «0512345678» is stored
    ``+966512345678``, and reading it only as Egyptian (``+20512345678``)
    told the owner the customer does not exist (live 2026-12-09). So a
    search tries the canonical form under every supported market, plus
    the raw spelling for rows written before canonicalisation. Search
    only: never use this to resolve or write an identity.
    """
    value = _phone_like(raw)
    if value is None:
        return []
    out: list[str] = []
    for country in list_countries(include_hidden=True):
        try:
            canonical = normalize_phone(value, default_country_code=country.code)
        except ContactNormalizationError:
            continue
        if canonical and canonical not in out:
            out.append(canonical)
    if value not in out:
        out.append(value)
    return out


def phone_search_digits(raw: str | None) -> str | None:
    """The digit run a stored phone must contain for this search, or None.

    Stored phones are canonical (``+201012345678`` / ``+966512345678``) or,
    on legacy rows, the local spelling verbatim (``01012345678`` /
    ``0512345678``). The national significant number — canonical minus
    country code, local minus trunk zero — is a substring of BOTH, so one
    contains-match on the digit-stripped stored value finds the person
    however either side was typed. The old search compared the last ten
    digits, which is the Egyptian national number by accident and the
    Saudi local number trunk-zero-and-all, so Saudi local searches never
    matched the canonical row.

    A partial number (too short to canonicalise) still searches: one
    leading trunk zero comes off, because the canonical form never
    carries it. Fewer than six digits is not a phone search.
    """
    value = _phone_like(raw)
    if value is None:
        return None
    digits = value.lstrip("+")
    if len(digits) < 6:
        return None
    nationals: list[str] = []
    for canonical in phone_search_candidates(value):
        if not canonical.startswith("+"):
            continue
        canonical_digits = canonical[1:]
        for country in sorted(
            list_countries(include_hidden=True), key=lambda c: -len(c.phone_code)
        ):
            if canonical_digits.startswith(country.phone_code):
                national = canonical_digits[len(country.phone_code) :]
                if len(national) in country.phone_national_lengths:
                    if national not in nationals:
                        nationals.append(national)
                    break
    if nationals:
        # Ambiguous local spellings (an Egyptian landline length is also a
        # Saudi national length) yield the same national run; when they do
        # not, the longest is the most specific substring to require.
        return max(nationals, key=len)
    if value.startswith("+") or value.startswith(_INTL_DIAL_PREFIX):
        # A complete number from a market we do not model: its last ten
        # digits sit inside both the canonical and the local stored form.
        return digits[-10:]
    return digits[1:] if digits.startswith(_TRUNK_PREFIX) else digits


def email_candidates(raw: str | None) -> list[str]:
    """Canonical email first, raw spelling second — see ``phone_candidates``."""
    if raw is None or not raw.strip():
        return []
    fallback = raw.strip()
    try:
        canonical = normalize_email(raw)
    except ContactNormalizationError:
        return [fallback]
    return [canonical] if canonical == fallback else [canonical, fallback]


# ---------------------------------------------------------------------------
# Reading BACK what is already stored — the data half of M12.
#
# ``normalize_phone`` answers "what should I write?". These answer "what is
# already in the column, and may I touch it?", which is a different question:
# a stored value can be already-correct, fixable, or damaged beyond recovery.
# The migration and the staff report share this vocabulary so they can never
# disagree about which row is which.
# ---------------------------------------------------------------------------

STATE_BLANK = "blank"
STATE_CANONICAL = "canonical"
STATE_REVERSIBLE = "reversible"
STATE_CORRUPTED = "corrupted"
STATE_UNPARSEABLE = "unparseable"

# '+964' immediately followed by the Egyptian trunk prefix '0' — the exact
# silhouette of digits handed to the Iraq-default normalizer.
_LEGACY_WRAP = f"+{LEGACY_DEFAULT_COUNTRY_CODE}0"


class LegacyFabrication(NamedTuple):
    """What the old default wrapped, and what it therefore probably was."""

    legacy_raw: str
    suspected_phone: str | None


def legacy_fabrication(raw: str | None) -> LegacyFabrication | None:
    """Name a ``+964``-wrapped Egyptian number, or ``None`` for anything else.

    The tell is the leading ``0``: an E.164 subscriber number never carries its
    country's trunk prefix, so ``+9640…`` is not a dialable Iraqi number, while
    every genuine Iraqi row (``+9647…``, ``+9641…``) stays out of the queue.
    ``legacy_raw`` is the digit string the old code wrapped — a FACT about the
    corruption, not a guess about the customer — which is why it is safe to hand
    a human. The recovered form is labelled *suspected* and is never written
    over the real column: only a person can say whether ``+96401001234567`` was
    a mangled Egyptian number or an Iraqi one.
    """
    if raw is None:
        return None
    value = _SEPARATORS.sub("", raw)
    if not value.startswith(_LEGACY_WRAP):
        return None
    wrapped = value[len(LEGACY_DEFAULT_COUNTRY_CODE) + 1 :]
    body = wrapped[1:]
    if not body.isdigit():
        return None
    try:
        suspected = normalize_phone(body)
    except ContactNormalizationError:
        suspected = None
    return LegacyFabrication(legacy_raw=wrapped, suspected_phone=suspected)


def classify_stored_phone(raw: str | None) -> str:
    """One of ``STATE_*`` for a value ALREADY in ``customers.phone``.

    The corruption test runs FIRST on purpose: ``+96401001234567`` is a legal
    13-digit E.164 string, so "is it already canonical?" answers yes and the
    fabrication walks free.
    """
    if raw is None or not raw.strip():
        return STATE_BLANK
    if legacy_fabrication(raw) is not None:
        return STATE_CORRUPTED
    try:
        canonical = normalize_phone(raw)
    except ContactNormalizationError:
        return STATE_UNPARSEABLE
    return STATE_CANONICAL if canonical == raw else STATE_REVERSIBLE


def classify_stored_email(raw: str | None) -> str:
    """``STATE_*`` for a stored email — no corruption is possible here."""
    if raw is None or not raw.strip():
        return STATE_BLANK
    try:
        canonical = normalize_email(raw)
    except ContactNormalizationError:
        return STATE_UNPARSEABLE
    return STATE_CANONICAL if canonical == raw else STATE_REVERSIBLE


def find_canonical_collisions(
    rows: Iterable[tuple[object, object, str | None]],
) -> list[dict]:
    """Rows in ONE tenant that would land on the same canonical phone.

    Input is ``(tenant_id, row_id, stored_phone)``; output is one dict per
    clashing group — ``{"tenant_id", "canonical", "row_ids"}`` — sorted by
    (tenant, value) with ids sorted too, because a migration that picks its
    order at runtime is not reproducible.

    Only values that would actually be REWRITTEN or already occupy a canonical
    slot are considered; corrupted and unparseable ones stay where they are and
    so can never clash. A group of two means the second UPDATE would raise
    23505 against ``uq_customers_tenant_phone`` — the caller must not write it.
    """
    buckets: dict[tuple[str, str], tuple[object, list[object]]] = {}
    for tenant_id, row_id, phone in rows:
        state = classify_stored_phone(phone)
        if state not in (STATE_CANONICAL, STATE_REVERSIBLE):
            continue
        canonical = phone if state == STATE_CANONICAL else normalize_phone(phone)
        buckets.setdefault((str(tenant_id), canonical), (tenant_id, []))[1].append(row_id)
    return [
        {
            "tenant_id": original_tenant,
            "canonical": canonical,
            "row_ids": sorted(ids, key=str),
        }
        for (tenant_key, canonical), (original_tenant, ids) in sorted(buckets.items())
        if len(ids) > 1
    ]
