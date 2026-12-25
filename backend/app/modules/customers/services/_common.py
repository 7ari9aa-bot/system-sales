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

    The bag is free-form (PATCH accepts it whole), so this is an
    ALLOWLIST, never a denylist: a denylist of known PII key names
    leaked every other spelling and every nested shape
    (``whatsapp_number``, ``contact: {mobile: ...}``, ``dob``...).
    Only the facts the profile screen actually shows a non-PII caller
    survive: the acquisition ``source`` and the clienteling sizes /
    preferences. The birthday is PII and stays out. Inside the kept
    values, PII-shaped keys still go at EVERY depth (lists walked
    too) under ANY spelling (``whatsapp_number``, ``contactMobile``,
    ``tel_no`` — SEC01), and free-text values are scrubbed, so a
    phone typed into ``profile.preferences`` prose, used as a dict
    key, or stored as a bare number cannot ride the allowlist out
    either. The stored row is untouched — this copies, never mutates.
    """
    from app.core.field_auth import (
        INTERNAL_FIELDS,
        PII_FIELDS,
        SECRET_FIELDS,
        is_pii_key,
        scrub_phone_text,
    )

    blocked = PII_FIELDS | INTERNAL_FIELDS | SECRET_FIELDS | {"birthday", "dob"}

    def clean(value, depth=0):
        if depth > 8:
            return None
        if isinstance(value, dict):
            return {
                key: clean(item, depth + 1)
                for key, item in value.items()
                if str(key).lower() not in blocked
                and not is_pii_key(key)
                # A phone/email used AS the key is the same leak.
                and scrub_phone_text(key) == str(key)
            }
        if isinstance(value, list):
            return [clean(item, depth + 1) for item in value]
        if isinstance(value, str):
            return scrub_phone_text(value)
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and len(str(abs(int(value)))) >= 8:
            # A bare number with a phone's digit count is a phone.
            return "[phone hidden]"
        return value

    raw = dict(extra or {})
    out: dict = {}
    source = raw.get("source")
    if isinstance(source, str) and source:
        scrubbed = scrub_phone_text(source)
        if scrubbed and scrubbed != "[phone hidden]":
            out["source"] = scrubbed
    profile = raw.get("profile")
    if isinstance(profile, dict):
        kept = {key: clean(profile[key]) for key in ("sizes", "preferences") if key in profile}
        if kept:
            out["profile"] = kept
    return out
