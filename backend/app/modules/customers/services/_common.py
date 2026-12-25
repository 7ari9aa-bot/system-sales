"""Common constants and normalization helpers for customer services."""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.contact_norm import ContactNormalizationError

_RESOLVE_ATTEMPTS = 2


def _canonical_or_raw(raw: str | None, normalize) -> str | None:
    """Canonical form when we are confident, otherwise the value as it came in.

    Deliberately tolerant because this is the channel/webhook entry: raising a
    400 there makes the provider retry the delivery forever. An unparseable
    value is stored UNCHANGED — never as a fabricated ``+…`` — and then matches
    as itself, exactly as before the normalization layer. The human write path
    (`update_customer`) is strict instead, because there a typo is the caller's
    to fix.
    """
    if not raw or not raw.strip():
        return None
    try:
        return normalize(raw)
    except ContactNormalizationError:
        return raw.strip()


def _now() -> datetime:
    return datetime.now(UTC)


def redacted_customer_extra(extra: dict | None) -> dict:
    """``customers.extra`` as a caller WITHOUT ``pii:read`` may see it (§146).

    The bag is free-form (PATCH accepts it whole), so anything PII-shaped
    at the top level goes, and the clienteling profile keeps sizes /
    preferences but loses the birthday. The stored row is untouched —
    this copies, never mutates.
    """
    from app.core.field_auth import INTERNAL_FIELDS, PII_FIELDS, SECRET_FIELDS

    out = {
        key: value
        for key, value in dict(extra or {}).items()
        if key not in PII_FIELDS | INTERNAL_FIELDS | SECRET_FIELDS
    }
    profile = out.get("profile")
    if isinstance(profile, dict):
        out["profile"] = {k: v for k, v in profile.items() if k != "birthday"}
    return out
