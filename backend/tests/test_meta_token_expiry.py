"""Token-expiry helpers (fix #3) — pure unit tests, no DB.

The status endpoints never decrypt credentials on read: writers mirror the
expiry into plaintext ``_connection.token_expires_at`` and these helpers are
the only readers. "unknown" is a real state — rows connected before expiry
was recorded have no date to show.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.meta_tokens import (
    TOKEN_EXPIRING_SOON,
    mirror_token_expiry,
    parse_token_expiry,
    token_state,
)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def test_parse_accepts_iso_strings_and_rejects_everything_else():
    now = datetime.now(UTC)
    assert parse_token_expiry(_iso(now)) == now
    assert parse_token_expiry(_iso(now).replace("+00:00", "Z")) == now
    assert parse_token_expiry(None) is None
    assert parse_token_expiry("") is None
    assert parse_token_expiry(1_700_000_000) is None  # raw expires_in seconds
    assert parse_token_expiry("tomorrow") is None


def test_token_state_ok_when_expiry_is_beyond_the_refresh_window():
    future = datetime.now(UTC) + TOKEN_EXPIRING_SOON + timedelta(days=1)
    assert token_state(_iso(future)) == "ok"


def test_token_state_expiring_soon_inside_the_refresh_window():
    soon = datetime.now(UTC) + timedelta(days=3)
    assert token_state(_iso(soon)) == "expiring_soon"


def test_token_state_expired_in_the_past():
    past = datetime.now(UTC) - timedelta(hours=1)
    assert token_state(_iso(past)) == "expired"


def test_token_state_boundaries_are_exact():
    now = datetime.now(UTC)
    # Exactly at the refresh window's edge: still inside it.
    assert token_state(_iso(now + TOKEN_EXPIRING_SOON), now=now) == "expiring_soon"
    # Exactly now: expired, not expiring soon.
    assert token_state(_iso(now), now=now) == "expired"


def test_token_state_unknown_without_a_usable_date():
    assert token_state(None) == "unknown"
    assert token_state("") == "unknown"
    assert token_state(1_700_000_000) == "unknown"


def test_mirror_stamps_the_expiry_and_returns_a_new_dict():
    config = {"phone_number_id": "123", "_connection": {"verified_at": "2026-01-01"}}
    expiry = _iso(datetime.now(UTC) + timedelta(days=30))
    mirrored = mirror_token_expiry(config, expiry)
    assert mirrored is not config
    assert mirrored["_connection"]["token_expires_at"] == expiry
    assert mirrored["_connection"]["verified_at"] == "2026-01-01"
    assert "_connection" in config and "token_expires_at" not in config["_connection"]


def test_mirror_clears_a_stale_mirror_when_the_new_value_is_not_iso():
    config = {
        "_connection": {"token_expires_at": "2020-01-01T00:00:00+00:00"},
    }
    mirrored = mirror_token_expiry(config, 1_700_000_000)
    assert "token_expires_at" not in mirrored["_connection"]


def test_mirror_creates_the_connection_block_when_missing():
    mirrored = mirror_token_expiry({}, _iso(datetime.now(UTC) + timedelta(days=1)))
    assert mirrored["_connection"]["token_expires_at"]
