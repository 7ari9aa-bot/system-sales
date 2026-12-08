"""Identity errors the client has to tell apart.

The generic classes in ``app.core.errors`` carry one code each
(``validation_error``, ``permission_denied``), which is right for logs and wrong
for a sign-in form: "wrong password" and "your email is not confirmed yet" both
arrive as ``permission_denied`` and the page cannot say which one happened. Each
class here pins a stable code that the frontend maps to one Arabic sentence, so
the wording lives in one place and the message in the log stays precise.

Codes are part of the API contract: renaming one is a breaking change for
``frontend/src/lib/errorMessages.js``.
"""

from __future__ import annotations

from app.core.errors import NotFoundError, PermissionDeniedError, ValidationError


class InvalidCredentialsError(PermissionDeniedError):
    code = "invalid_credentials"
    # Says which half failed. The product is a B2B platform with named
    # customers, not a public site with thousands of anonymous visitors, so
    # hiding whether the address exists buys nothing and costs the person a
    # dead end: "no such account" and "wrong password" are different problems
    # with different next steps. The per-email pre-auth budget still caps
    # probing, which is the protection that matters here.
    default_message = "password is incorrect"


class AccountNotFoundError(NotFoundError):
    """The address has no account — said out loud, on purpose.

    The neutral answer ("email or password is incorrect") was written for a
    consumer product with a mass audience. For a B2B platform the person at the
    keyboard is a known customer or an invited colleague, and telling them the
    account does not exist is the honest, useful answer.

    404, not 403: nothing was forbidden, the resource simply is not there. The
    frontend treats 403 as "you are not allowed" and stops, which would hide the
    sentence the sign-in page needs to show.
    """

    code = "account_not_found"
    default_message = "no account with this email address"


class AccountLockedError(PermissionDeniedError):
    code = "account_locked"
    default_message = "too many failed sign-in attempts — try again later"


class EmailNotVerifiedError(PermissionDeniedError):
    code = "email_not_verified"
    default_message = "account email is not verified"


class AccountUnavailableError(PermissionDeniedError):
    code = "account_unavailable"
    default_message = "account not available"


class ResetTokenInvalidError(ValidationError):
    code = "reset_token_invalid"
    default_message = "password reset link is invalid or expired"


class VerificationTokenInvalidError(ValidationError):
    code = "verification_token_invalid"
    default_message = "email verification code is invalid or expired"


class VerificationCodeInvalidError(ValidationError):
    """A code was entered that matches no live code — a wrong guess.

    Deliberately distinct from ``VerificationTokenInvalidError``: the
    frontend (``emailVerification.js`` ``classifyVerificationError``)
    reads a wrong code as "wrong — try again" and an expired/consumed
    code as "expired — ask for a fresh code". One error for both would
    tell the owner to ask for a fresh code after a typo.
    """

    code = "verification_code_invalid"
    default_message = "email verification code is incorrect"


class VerificationCodeLockedError(PermissionDeniedError):
    """Too many wrong verification codes: the account's guess budget is spent.

    Carries ``retry_after_seconds`` like the login lockout, so the screen can
    show a countdown instead of inviting an immediate retry that is refused
    again. 403, not 429: the address is (briefly) not allowed to verify.
    """

    code = "verification_code_locked"
    default_message = "too many wrong verification codes — try again later"


class WeakPasswordError(ValidationError):
    code = "password_too_weak"
    default_message = "password does not meet the strength policy"


class CurrentPasswordIncorrectError(ValidationError):
    code = "current_password_incorrect"
    default_message = "current password is incorrect"


class MissingRefreshCookieError(ValidationError):
    """The route has to know which device is asking; a bearer-only caller cannot say.

    Refusing beats guessing: the previous fallback treated "unknown caller" as
    "close every chain", which signed out the device that asked for the others
    to be signed out.
    """

    code = "missing_refresh_cookie"
    default_message = "cannot tell which device is signed in — send the refresh cookie"
