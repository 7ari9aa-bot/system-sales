"""The copy for `security.require_strong_passwords` must describe what the code runs.

The settings screen prints ``description_ar``/``description_en`` verbatim
(``frontend/src/components/settings/SettingField.jsx:64``), so the description is
the rule the merchant believes is in force. It said "8 characters, with numbers
and letters" while ``identity/password_policy.py`` asks for twelve when the
setting is on and has no composition rule in either branch. Copy that promises a
weaker rule than the code enforces gets a merchant refused at signup for a
password the screen told them was fine; copy that promises a rule the code
dropped makes a strong passphrase look invalid.

These tests read the constants and the behaviour, never a second copy of the text.
"""

from __future__ import annotations

import pytest

from app.modules.identity import password_policy
from app.modules.identity.errors import WeakPasswordError
from app.modules.settings.registry import get_definition

KEY = "security.require_strong_passwords"


def test_the_description_states_the_length_the_code_enforces() -> None:
    """On: STRONG_MIN_LENGTH. Off: FLOOR_MIN_LENGTH. Both must be in the copy."""
    definition = get_definition(KEY)
    strong = str(password_policy.STRONG_MIN_LENGTH)
    floor = str(password_policy.FLOOR_MIN_LENGTH)
    assert strong != floor
    for language, text in (("ar", definition.description_ar), ("en", definition.description_en)):
        assert strong in text, (
            f"{language} description omits the {strong}-character rule the code enforces: {text!r}"
        )
        assert floor in text, (
            f"{language} description omits the {floor}-character floor the setting falls back to "
            f"when it is off: {text!r}"
        )


def test_the_description_does_not_claim_a_composition_rule_the_code_dropped() -> None:
    """`check` has no letter/digit/symbol rule; a description promising one is stale."""
    definition = get_definition(KEY)
    assert "أرقام وحروف" not in definition.description_ar, definition.description_ar
    assert "numbers and letters" not in definition.description_en.lower(), definition.description_en


def test_the_code_behaves_the_way_the_description_now_reads() -> None:
    """Twelve letters pass with the setting on; eleven fail; eight is the floor when off."""
    password_policy.check("abcdefghijkl", required=True)  # twelve letters, no digit: accepted
    with pytest.raises(WeakPasswordError):
        password_policy.check("abcdefghijk", required=True)  # eleven
    password_policy.check("abcdefgh", required=False)  # the floor, not zero
    with pytest.raises(WeakPasswordError):
        password_policy.check("12345678", required=False)  # the blocklist still applies
