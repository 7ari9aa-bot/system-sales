"""§146 — Field-level authorization.

Some fields are more sensitive than others. A customer service rep may see a
customer's name and phone, but not their internal margin or supplier cost.
A platform admin debugging a webhook never sees PII at all.

This module provides a declarative way to redact fields based on the caller's
role. The rule: the backend decides what the frontend may see — UI visibility
is NOT security (§12).
"""

from __future__ import annotations

import re
from typing import Any

# Fields that are PII — redacted for anyone without the pii:read permission.
PII_FIELDS: frozenset[str] = frozenset(
    {
        "phone",
        "email",
        "address",
        "date_of_birth",
        "national_id",
        "payment_method",
        "card_number",
        "card_last4",
        "bank_account",
    }
)

# Fields that are internal — redacted for anyone without the internal:read permission.
INTERNAL_FIELDS: frozenset[str] = frozenset(
    {
        "supplier_cost",
        "internal_margin",
        "cost",
        "profit",
        "markup",
        "wholesale_price",
        "internal_notes",
        "internal_tags",
    }
)

# Fields that are secret — never exposed through the API, only through SecretStorePort.
SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "password_hash",
        "api_key",
        "access_token",
        "refresh_token",
        "webhook_secret",
        "credentials",
        "secret_value",
        "vault_key",
    }
)


def redact_fields(
    data: dict[str, Any],
    *,
    permission_codes: set[str],
    fields_to_redact: frozenset[str] | None = None,
) -> dict[str, Any]:
    """Return a copy of *data* with sensitive fields replaced by None.

    By default, redacts PII fields unless the caller has ``pii:read``, and
    internal fields unless they have ``internal:read``. Secret fields are
    ALWAYS redacted.
    """
    result = dict(data)
    can_read_pii = "pii:read" in permission_codes
    can_read_internal = "internal:read" in permission_codes

    # Always redact secret fields
    for field in SECRET_FIELDS:
        if field in result:
            result[field] = None

    if fields_to_redact is None:
        # Default: redact PII + internal based on permissions
        if not can_read_pii:
            for field in PII_FIELDS:
                if field in result:
                    result[field] = None
        if not can_read_internal:
            for field in INTERNAL_FIELDS:
                if field in result:
                    result[field] = None
    else:
        # Custom redaction set
        for field in fields_to_redact:
            if field in result:
                result[field] = None

    return result


def redact_customer(
    customer_dict: dict[str, Any],
    *,
    permission_codes: set[str],
) -> dict[str, Any]:
    """Redact PII from a customer dict based on the caller's permissions (§146)."""
    return redact_fields(customer_dict, permission_codes=permission_codes)


def redact_order(
    order_dict: dict[str, Any],
    *,
    permission_codes: set[str],
) -> dict[str, Any]:
    """Redact internal fields (cost, margin) from an order dict (§146)."""
    return redact_fields(order_dict, permission_codes=permission_codes)


# Western, Arabic-Indic (٠-٩) and Eastern Arabic (۰-۹) digits: a phone
# typed with an Arabic keyboard is the same phone.
_DIGITS = r"0-9\u0660-\u0669\u06f0-\u06f9"
_PHONE_IN_TEXT = re.compile(
    rf"(?<![\w.])\+?[{_DIGITS}](?:[{_DIGITS}\s\-()./]{{5,}})[{_DIGITS}](?![\w.])"
)
_EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def scrub_phone_text(value: object) -> str:
    """Free text with phone/email-shaped runs removed (§146 for CSV cells).

    Export cells (activity subject/detail/before/after) and free-form
    ``extra`` values are prose, not fields: a customer phone typed into
    a note — ``0100.123.4567``, ``+20 (100) 123-4567``, Arabic-Indic
    digits, or an email — rode out for any caller without ``pii:read``.
    The digits go; the rest of the sentence stays readable. Short
    numbers (quantities, order numbers under 8 digits) are not phones
    and survive.
    """
    text = "" if value is None else str(value)
    text = _EMAIL_IN_TEXT.sub("[email hidden]", text)

    def _hide(match: re.Match) -> str:
        digits = re.sub(rf"[^{_DIGITS}]", "", match.group(0))
        return "[phone hidden]" if len(digits) >= 8 else match.group(0)

    return _PHONE_IN_TEXT.sub(_hide, text)


# Key spellings that carry contact/identity data, matched per token so
# ``whatsapp_number`` / ``contactMobile`` / ``tel_no`` are caught while
# ``hotel`` / ``model`` are not (``tel`` is a token there, never a
# substring rule). ``extra`` is free-form: the exact-name denylist in
# PII_FIELDS leaked every alternate spelling nested inside an allowed
# key (SEC01).
_PII_KEY_TOKENS = frozenset(
    {
        "phone",
        "mobile",
        "tel",
        "telephone",
        "whatsapp",
        "msisdn",
        "cellular",
        "cell",
        "email",
        "mail",
        "address",
        "birthday",
        "dob",
        "national",
        "passport",
        "iban",
        "bank",
        "card",
        "password",
        "secret",
        "token",
        "credential",
        "credentials",
        "contact",
    }
)
_PII_KEY_JOINED = frozenset(
    {
        "phonenumber",
        "mobilenumber",
        "whatsappnumber",
        "contactnumber",
        "cellphone",
        "dateofbirth",
        "nationalid",
        "apikey",
        "accesstoken",
        "refreshtoken",
    }
)


def is_pii_key(key: object) -> bool:
    """True when a free-form dict key names contact/identity data."""
    raw = str(key)
    # camelCase -> tokens, then split on any non-letter.
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", raw)
    tokens = [t for t in re.split(r"[^A-Za-z]+", spaced.lower()) if t]
    if any(token in _PII_KEY_TOKENS for token in tokens):
        return True
    return "".join(tokens) in _PII_KEY_JOINED
