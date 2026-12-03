"""The password policy: twelve characters, a blocklist, and no way to switch it off."""

from __future__ import annotations

import pytest

from app.modules.identity import password_policy
from app.modules.identity.errors import WeakPasswordError


def test_empty_password_is_refused_even_when_the_tenant_policy_is_off() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("", required=False)


def test_a_known_password_is_refused_even_when_the_policy_is_off() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("password1", required=False)


def test_the_strong_policy_asks_for_twelve_characters() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("short12", required=True)


def test_a_long_letters_only_passphrase_is_accepted() -> None:
    password_policy.check("onlylettershere", required=True)


def test_a_common_password_is_refused_whatever_its_length() -> None:
    for candidate in ("Password1", "12345678", "qwertyuiop12", "iloveyou1234"):
        with pytest.raises(WeakPasswordError):
            password_policy.check(candidate, required=True)


def test_a_repeated_character_run_is_refused() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("aaaaaaaaaaaa", required=True)


def test_a_passphrase_is_accepted() -> None:
    password_policy.check("correct-horse-42", required=True)


def test_the_floor_policy_accepts_eight_characters() -> None:
    password_policy.check("sunset12", required=False)


def test_the_floor_policy_still_refuses_seven() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("sunset1", required=False)


def test_the_account_email_may_not_be_inside_the_password() -> None:
    with pytest.raises(WeakPasswordError):
        password_policy.check("hamada-1990-shop", required=False, email="hamada@example.com")
