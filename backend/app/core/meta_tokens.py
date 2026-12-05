"""Small shared helpers for Meta access-token lifecycle metadata."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def token_expiry(expires_in: object, *, now: datetime | None = None) -> str | None:
    """Convert Graph's expires_in seconds to an ISO timestamp."""
    try:
        seconds = int(expires_in)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    return ((now or datetime.now(UTC)) + timedelta(seconds=seconds)).isoformat()


#: A token inside this window is "expiring soon" — the same window the
#: refresh sweep works inside, so the owner is warned while a refresh can
#: still save the token.
TOKEN_EXPIRING_SOON = timedelta(days=7)


def parse_token_expiry(value: object) -> datetime | None:
    """An ISO expiry timestamp, or None when the value is not one.

    ``_meta.expires_at`` is not uniformly an ISO string: Instagram Login rows
    stored the raw ``expires_in`` seconds. A non-string / non-ISO value is
    "unknown", never a guessed date — the refresh worker treats it the same
    way (it cannot schedule from a number it cannot place on a clock).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        expiry = datetime.fromisoformat(value)
    except ValueError:
        return None
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    return expiry


def token_state(expires_at: object, *, now: datetime | None = None) -> str:
    """``ok`` | ``expiring_soon`` | ``expired`` | ``unknown`` for one expiry.

    "unknown" is a real state, not a missing one: rows connected before the
    expiry was recorded, and rows whose stored value is not an ISO timestamp,
    report it until a reconnect records a real expiry. A refresh cannot
    rescue them — the sweep only schedules from an ISO string (see
    ``_due`` in meta_token_refresh), so a row holding raw ``expires_in``
    seconds stays unknown forever, however close the number is to now.
    """
    expiry = parse_token_expiry(expires_at)
    if expiry is None:
        return "unknown"
    at = now or datetime.now(UTC)
    if expiry <= at:
        return "expired"
    if expiry <= at + TOKEN_EXPIRING_SOON:
        return "expiring_soon"
    return "ok"


def mirror_token_expiry(config: dict | None, expires_at: object) -> dict:
    """Stamp a token's expiry into the plaintext ``_connection`` metadata.

    The expiry itself lives encrypted in ``credentials._meta``; reading it
    would mean decrypting (and audit-logging) on every status call. The
    expiry is not a secret — Meta's own docs print it — so every place that
    persists credentials with an expiry mirrors the ISO timestamp here, and
    the status endpoints read the mirror. Returns a NEW config dict: the
    JSONB column only notices a reassignment, not a nested mutation.
    A value that is not an ISO timestamp clears the mirror (unknown).
    """
    config = dict(config or {})
    connection = dict(config.get("_connection") or {})
    expiry = parse_token_expiry(expires_at)
    if expiry is None:
        connection.pop("token_expires_at", None)
    else:
        connection["token_expires_at"] = expiry.isoformat()
    config["_connection"] = connection
    return config
