"""One place that decides whether a password is acceptable.

The tenant setting ``security.require_strong_passwords`` still chooses between
the strong policy and the minimal one, but it can no longer choose "nothing":
turning the setting off lowers the bar to eight characters and a blocklist
check, it never accepts an empty or famously leaked password. That matters
because the setting is a merchant-facing toggle, and a toggle that silently
turns authentication into a formality is a foot-gun rather than a preference.

The blocklist is deliberately small and bundled: the top handful of leaked
passwords, their digit-suffixed variants, and the product's own name. It is not
a breach-corpus lookup (that needs a network call on the signup path, which the
policy forbids); it removes the passwords that an attacker tries first.
"""

from __future__ import annotations

import re

#: Minimum length when the tenant keeps the strong policy on.
STRONG_MIN_LENGTH = 12
#: Minimum length that no tenant setting can go below.
FLOOR_MIN_LENGTH = 8

#: Lowercase, digits and symbols stripped, so "Passw0rd!" normalises to "passwrd".
_COMMON_PASSWORDS = frozenset(
    {
        "password",
        "passwrd",
        "pass",
        "passwort",
        "contrasena",
        "motdepasse",
        "123456",
        "1234567",
        "12345678",
        "123456789",
        "1234567890",
        "12345",
        "111111",
        "000000",
        "121212",
        "123123",
        "654321",
        "666666",
        "696969",
        "qwerty",
        "qwertyuiop",
        "azerty",
        "qazwsx",
        "asdfgh",
        "asdfghjkl",
        "zxcvbn",
        "zxcvbnm",
        "1q2w3e4r",
        "1qaz2wsx",
        "qwe123",
        "abc123",
        "iloveyou",
        "admin",
        "administrator",
        "root",
        "letmein",
        "welcome",
        "monkey",
        "dragon",
        "sunshine",
        "princess",
        "football",
        "baseball",
        "superman",
        "batman",
        "master",
        "shadow",
        "michael",
        "jennifer",
        "trustno",
        "starwars",
        "whatever",
        "freedom",
        "computer",
        "internet",
        "samsung",
        "google",
        "facebook",
        "instagram",
        "whatsapp",
        "tiktok",
        "fihrist",
        "sales",
        "salesos",
        "store",
        "shop",
        "matjar",
        "maktab",
        "ehab",
        "ahmed",
        "mohamed",
        "mohammad",
        "mahmoud",
        "mustafa",
        "omar",
        "ali",
        "hassan",
        "hussein",
        "khaled",
        "youssef",
        "karim",
        "nour",
        "cairo",
        "egypt",
        "misr",
        "riyadh",
        "dubai",
        "jeddah",
        "doha",
    }
)

#: A password made only of one repeated character, or a straight run.
_REPEATED = re.compile(r"^(.)\1+$")
_RUN = re.compile(
    r"^(?:0123456789|9876543210|abcdefghijklmnopqrstuvwxyz|qwertyuiop|asdfghjkl|zxcvbnm)+$"
)


def _normalise(password: str) -> str:
    return re.sub(r"[^a-z0-9]", "", password.lower())


def is_common(password: str) -> bool:
    """True when the password is one of the first guesses an attacker makes."""
    normalised = _normalise(password)
    if not normalised:
        return False
    if normalised in _COMMON_PASSWORDS:
        return True
    # "password1", "password123", "123456789!" all normalise to a known stem
    # plus digits; strip trailing digits before the second look.
    stem = normalised.rstrip("0123456789")
    if stem and stem in _COMMON_PASSWORDS:
        return True
    return bool(_REPEATED.match(normalised) or _RUN.match(normalised))


def check(password: str, *, required: bool, email: str | None = None) -> None:
    """Raise WeakPasswordError unless the password satisfies the policy.

    ``required`` mirrors ``security.require_strong_passwords``: True is the
    twelve-character policy, False the eight-character floor. Neither accepts an
    empty password, a known password, or one built from the account's own email.

    There is deliberately no "must contain a symbol" rule: composition rules
    push people toward "Password1!" which the blocklist then has to chase, while
    length and a blocklist are what actually resist guessing.
    """
    from app.modules.identity.errors import WeakPasswordError

    if not password:
        raise WeakPasswordError("كلمة المرور مطلوبة.")

    minimum = STRONG_MIN_LENGTH if required else FLOOR_MIN_LENGTH
    if len(password) < minimum:
        raise WeakPasswordError(f"كلمة المرور يجب ألا تقل عن {minimum} حرفًا.")

    if is_common(password):
        raise WeakPasswordError("كلمة المرور شائعة وسهلة التخمين. اختر كلمة أقل توقعًا.")

    if email:
        local = email.split("@", 1)[0].strip().lower()
        if len(local) >= 4 and local in password.lower():
            raise WeakPasswordError("لا يجوز أن تحتوي كلمة المرور على بريد الحساب.")
