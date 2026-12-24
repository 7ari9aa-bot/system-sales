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
