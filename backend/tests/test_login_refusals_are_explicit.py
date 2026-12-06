"""The sign-in answer says which half failed.

The product is a B2B platform with named customers, so the old neutral answer
("email or password is incorrect") left the person with a dead end: a typo in the
address and a mistyped password are different problems. These tests pin the split
so a future "anti-enumeration" cleanup cannot quietly merge them back.
"""

from __future__ import annotations

from app.core.user_messages import arabic_for
from app.modules.identity.errors import (
    AccountNotFoundError,
    InvalidCredentialsError,
)


def test_the_two_refusals_carry_different_codes() -> None:
    assert AccountNotFoundError.code == "account_not_found"
    assert InvalidCredentialsError.code == "invalid_credentials"
    assert AccountNotFoundError.code != InvalidCredentialsError.code


def test_both_refusals_read_as_arabic_on_screen() -> None:
    for message in (
        AccountNotFoundError.default_message,
        InvalidCredentialsError.default_message,
    ):
        arabic = arabic_for(message)
        assert arabic, f"no Arabic line for {message!r}"
        assert any("\u0600" <= ch <= "\u06ff" for ch in arabic)


def test_the_wrong_password_line_no_longer_blames_the_email() -> None:
    assert "email" not in InvalidCredentialsError.default_message.lower()
    assert "البريد" not in (arabic_for(InvalidCredentialsError.default_message) or "")
