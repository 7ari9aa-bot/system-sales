"""The register confirmation is a message a person reads, so it is Arabic.

The route returns a plain body, not an error, so the localization layer that
covers error messages never touched it: the English key from user_messages went
out to the screen verbatim. This guard keeps the answer Arabic and keeps it
honest — the sign-in gate closes only after a confirmation link is delivered.
"""

from __future__ import annotations

import inspect

from app.modules.identity.routers import auth


def test_register_answer_is_arabic_and_keeps_the_promise() -> None:
    source = inspect.getsource(auth.register)
    assert "تحقق من بريدك لتأكيد حسابك قبل تسجيل الدخول." in source
    assert "Check your email to confirm your account before signing in." not in source


def test_the_english_key_still_translates_for_older_clients() -> None:
    from app.core.user_messages import arabic_for

    assert arabic_for("Check your email to confirm your account before signing in.") == (
        "تحقق من بريدك لتأكيد حسابك قبل تسجيل الدخول."
    )
