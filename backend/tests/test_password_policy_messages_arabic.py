"""Every password refusal speaks Arabic, even to a caller reading the raw API.

The app maps ``password_too_weak`` to an Arabic sentence, so the UI was fine while
the API body still said "password must be at least 12 characters long". A person
using the API, or the network tab, met English in an otherwise Arabic product.
"""

from __future__ import annotations

import re

import pytest

from app.modules.identity.errors import WeakPasswordError
from app.modules.identity.password_policy import check

LATIN = re.compile(r"[A-Za-z]")


def _message(password: str, *, email: str | None = None) -> str:
    with pytest.raises(WeakPasswordError) as caught:
        check(password, email=email, required=True)
    return caught.value.message


@pytest.mark.parametrize(
    ("password", "email"),
    [
        ("", None),
        ("short", None),
        ("password1234", None),
        ("Str0ngPassphrase!2026", "str0ngpassphrase!2026@example.com"),
    ],
)
def test_refusal_message_has_no_latin_letters(password: str, email: str | None) -> None:
    message = _message(password, email=email)
    assert message, "a refusal without a message leaves the caller with a bare code"
    assert not LATIN.search(message), f"English leaked into an Arabic refusal: {message}"


def test_too_short_names_the_real_minimum() -> None:
    """The floor drops to eight when a store weakens the policy; the text follows."""
    with pytest.raises(WeakPasswordError) as caught:
        check("Ab3!xyz", required=False)
    assert "8" in caught.value.message
