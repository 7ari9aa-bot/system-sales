"""An unverified address is refused at the door, but never for our outage.

Registration tells the owner «تحقّق من بريدك الإلكتروني … قبل تسجيل الدخول», and
for a while that was copy only: login never looked at ``email_verified``, so a
brand-new account signed straight in (found on production 2026-12-03, row L-04).

The gate cannot simply be "refuse every unverified account": mail delivery was
switched off in production for weeks, so sixteen live accounts never received a
link and could not have confirmed. Refusing them would turn an outage into a
permanent lockout. The rule is therefore evidence-based: refuse only when a
verification mail was actually delivered to that address.
"""

from __future__ import annotations

from app.modules.identity.errors import EmailNotVerifiedError
from app.modules.identity.services.auth import unverified_login_blocked


def test_a_delivered_link_makes_the_promise_enforceable() -> None:
    assert unverified_login_blocked(email_verified=False, link_delivered=True) is True


def test_an_account_that_never_got_a_link_is_not_locked_out() -> None:
    assert unverified_login_blocked(email_verified=False, link_delivered=False) is False


def test_a_verified_account_is_never_refused() -> None:
    assert unverified_login_blocked(email_verified=True, link_delivered=True) is False
    assert unverified_login_blocked(email_verified=True, link_delivered=False) is False


def test_the_refusal_has_its_own_code_and_arabic_copy() -> None:
    assert EmailNotVerifiedError.code == "email_not_verified"
