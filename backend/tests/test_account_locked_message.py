"""The lockout refusal must state the wait, not "بعد قليل".

Round 2026-12-03 23:50: the live lockout row showed a correct 403 account_locked
but a sentence with no duration and no retry_after, so a person could not tell
whether to wait a minute or a quarter of an hour.
"""

from __future__ import annotations

from app.core import auth_lockout
from app.core.errors import build_error_body, error_headers
from app.modules.identity.services.auth import account_locked_error


def _status(seconds: float) -> auth_lockout.LockoutStatus:
    return auth_lockout.LockoutStatus(locked=True, failures=5, retry_after_seconds=seconds)


def test_message_states_the_remaining_minutes_in_arabic_digits() -> None:
    err = account_locked_error(_status(842.0))
    assert "١٥ دقيقة" in err.message
    assert "قليل" not in err.message


def test_rounds_partial_minutes_up() -> None:
    assert "١ دقيقة" in account_locked_error(_status(12.0)).message
    assert "٢ دقيقة" in account_locked_error(_status(61.0)).message


def test_retry_after_rides_in_body_and_header() -> None:
    err = account_locked_error(_status(300.0))
    body = build_error_body(err, request_id="req-1")
    assert body["error"]["code"] == "account_locked"
    assert body["error"]["message"] == err.message
    assert body["retry_after"] == 300
    assert error_headers(err)["Retry-After"] == "300"
