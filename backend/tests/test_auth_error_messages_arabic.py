"""Every error a person can read from the identity layer is Modern Standard Arabic.

The domain raises in English on purpose: logs, tests and the audit trail key on
those exact lines. The HTTP boundary is where a human reads them, and the product
is Arabic-first, so ``build_error_body`` swaps in the Arabic line from
``app.core.user_messages``. These tests keep the two sides in step by walking the
raise sites themselves: a new English message without an Arabic line fails here
instead of reaching a merchant at the login screen.
"""

from __future__ import annotations

import ast
from pathlib import Path

from app.core.errors import PermissionDeniedError, ValidationError, build_error_body
from app.core.user_messages import ARABIC_MESSAGES, arabic_for

IDENTITY_FILES = (
    "app/modules/identity/routers/auth.py",
    "app/modules/identity/routers/google.py",
    "app/modules/identity/services/auth.py",
    "app/modules/identity/services/tenant.py",
    "app/modules/identity/deps.py",
)
ROOT = Path(__file__).resolve().parents[1]
ARABIC_RANGE = ("\u0600", "\u06ff")


def _is_arabic(text: str) -> bool:
    return any(ARABIC_RANGE[0] <= ch <= ARABIC_RANGE[1] for ch in text)


def _raised_literals() -> set[str]:
    messages: set[str] = set()
    for rel in IDENTITY_FILES:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                continue
            for arg in node.exc.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    messages.add(arg.value)
    return messages


def test_the_walk_actually_finds_the_raise_sites() -> None:
    # Guards the test itself: an empty scan would pass everything below.
    assert len(_raised_literals()) >= 30


def test_every_identity_error_has_an_arabic_line() -> None:
    missing = sorted(m for m in _raised_literals() if not arabic_for(m))
    assert not missing, "raise sites without an Arabic message:\n" + "\n".join(missing)


def test_every_arabic_line_is_actually_arabic() -> None:
    untranslated = [m for m, ar in ARABIC_MESSAGES.items() if not _is_arabic(ar)]
    assert not untranslated, untranslated


def test_no_arabic_line_still_holds_the_english_one() -> None:
    echoed = [m for m, ar in ARABIC_MESSAGES.items() if ar.strip() == m.strip()]
    assert not echoed, echoed


def test_the_envelope_carries_arabic_and_keeps_the_code() -> None:
    exc = PermissionDeniedError("invalid token")

    body = build_error_body(exc, request_id="req_1")

    assert body["error"]["message"] == ARABIC_MESSAGES["invalid token"]
    assert _is_arabic(body["error"]["message"])
    assert body["error"]["code"] == exc.code
    assert body["error"]["request_id"] == "req_1"


def test_a_validation_error_is_arabic_too() -> None:
    body = build_error_body(ValidationError("invitation expired"))

    assert body["error"]["message"] == ARABIC_MESSAGES["invitation expired"]


def test_an_internal_message_is_passed_through_untouched() -> None:
    body = build_error_body(ValidationError("column overflow on shard 3"))

    assert body["error"]["message"] == "column overflow on shard 3"


def test_identity_error_class_defaults_are_translated() -> None:
    """A default message never passes through a ``raise`` call, so the scan above
    cannot see it — and that is exactly how ``invalid_credentials`` reached a
    merchant in English. Every identity error class must have its Arabic line."""
    import inspect

    from app.modules.identity import errors as identity_errors

    missing = []
    checked = 0
    for _name, cls in inspect.getmembers(identity_errors, inspect.isclass):
        if cls.__module__ != identity_errors.__name__:
            continue
        default = getattr(cls, "default_message", "")
        if not default:
            continue
        checked += 1
        arabic = ARABIC_MESSAGES.get(default)
        if not arabic or not _is_arabic(arabic):
            missing.append((cls.__name__, default))
    assert checked >= 8, "the identity error scan found nothing to check"
    assert not missing, f"identity errors with no Arabic line: {missing}"
