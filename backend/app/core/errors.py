"""Domain exception hierarchy.

Every domain error carries a stable machine-readable ``code`` and the HTTP
status it should map to at the API edge (see the DomainError handler in
app.main). Callers can catch ``DomainError`` and serialize code / message /
details without knowing the concrete class.

The unified API error contract (v2) is::

    {"error": {"code": ..., "message": ..., "retryable": bool, "request_id": ...}}

built by :func:`build_error_body` (domain errors) and
:func:`build_error_envelope` (failures the framework raises before/around a
route, which carry no ``DomainError``), and rendered by the handlers in app.main.
Every error status the API answers — domain error, permission denial, 404 for
an unmatched path, 413 body cap, 422 validation refusal, 429 rate limit, 500
crash — carries that object, with the same four keys, and its ``request_id`` is
the id the ``x-request-id`` response header echoes.

Two diagnostic keys ride BESIDE the envelope, both deliberately:
``detail`` on a framework-shaped refusal (the structured per-field list a 422
has no other place to live, and what ``frontend/src/lib/api.ts`` falls back to)
and ``tier`` / ``retry_after`` on a 429 (the only way to tell which bucket
denied). They are additive: a client that only reads ``error`` is never wrong.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from app.core.user_messages import arabic_for

# Request id published per-request (see app.main middleware); None outside a
# request or when the edge middleware has not run.
request_id_contextvar: ContextVar[str | None] = ContextVar("request_id", default=None)

# §65: correlation id — links HTTP requests to domain events. Generated per
# request (or honored from x-correlation-id header) and passed to
# add_outbox_event so every event traces back to the request that caused it.
correlation_id_contextvar: ContextVar[str | None] = ContextVar("correlation_id", default=None)


class DomainError(Exception):
    """Base class for all expected (non-bug) failures."""

    code: str = "domain_error"
    http_status: int = 400
    default_message: str = "Domain error"
    # Transient failures (rate limits, circuit open, provider blips) may be
    # retried; set True per-class or per-instance.
    retryable: bool = False
    # ``details`` is internal by default (budgets, ids, reasons for logs). A class whose details
    # are written for the client - the till needs to know WHICH limit was crossed - opts in.
    expose_details: bool = False

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details: dict[str, Any] = dict(details or {})
        # Only a rate limit knows when the caller may try again. Carried on the
        # exception so the handler can emit the standard header without the
        # router having to build a response by hand.
        self.retry_after_seconds = retry_after_seconds
        # None → inherit the class default; explicit True/False wins.
        self.retryable = self.retryable if retryable is None else retryable
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


class NotFoundError(DomainError):
    code = "not_found"
    http_status = 404
    default_message = "Resource not found"


class ValidationError(DomainError):
    code = "validation_error"
    http_status = 400
    default_message = "Validation failed"


class CaptchaRequiredError(ValidationError):
    """A Turnstile token is missing, expired, reused or refused.

    One code for every one of those reasons on purpose: the caller learns only
    "solve the challenge and retry", never which check failed, and the answer
    never depends on whether the account exists (the auth routes answer
    neutrally to stay clear of an enumeration oracle).
    """

    code = "captcha_required"
    default_message = "Please complete the verification challenge and try again."


class InvalidCursorError(ValidationError):
    """Malformed / expired pagination cursor (subclass of ValidationError)."""

    code = "invalid_cursor"
    default_message = "Invalid pagination cursor"


class ConflictError(DomainError):
    code = "conflict"
    http_status = 409
    default_message = "Conflict"


class PermissionDeniedError(DomainError):
    code = "permission_denied"
    http_status = 403
    default_message = "Permission denied"


class WorkspaceUnavailableError(PermissionDeniedError):
    """The requested workspace/location scope does not belong to this account.

    A subclass of PermissionDeniedError (same 403, same handler) with its own
    ``code`` so a client can tell "the scope you sent is stale or ungranted"
    from any other permission refusal without reading prose — the message a
    merchant reads is Arabic now, so prose matching silently stops matching
    (the same reason UnauthenticatedError carries its own code). Raised only
    by ``identity.deps.resolve_scope``: a scope header that names a workspace
    or location of another tenant, or one the caller holds no grant for. The
    client answers by clearing the stored scope and offering the workspace
    picker instead of repeating the same 403 on every card.
    """

    code = "workspace_unavailable"
    default_message = "workspace not available for this tenant"


class UnauthenticatedError(PermissionDeniedError):
    """No usable credential on the request: none sent, the wrong kind, or a
    malformed/expired access token.

    A subclass of PermissionDeniedError so the permission-shaped refusals keep
    their handler, but the status is 401: a missing or expired credential is what
    401 means, and the client that is already deployed treats 401 as "renew the
    session and retry" — the behaviour a 403 permission denial must never
    trigger. The distinct ``code`` is the durable half: a client must be able to
    tell "your session needs renewing" from "you are not allowed to do this"
    without reading prose, because the message a merchant reads is Arabic now
    and prose matching silently stops matching.
    """

    code = "unauthenticated"
    http_status = 401
    default_message = "missing bearer token"


class SessionRevokedError(PermissionDeniedError):
    """The access token is well formed but its session was ended (a password
    change, a reset, or "sign out everywhere" moved ``auth_version``)."""

    code = "session_revoked"
    http_status = 401
    default_message = "session revoked by password reset"


class AccountInactiveError(PermissionDeniedError):
    """The account is deactivated or closed. Refreshing cannot help."""

    code = "account_inactive"
    default_message = "account is inactive"


class RateLimitExceededError(DomainError):
    code = "rate_limit_exceeded"
    http_status = 429
    default_message = "Rate limit exceeded"
    retryable = True


class AIKillSwitchError(RateLimitExceededError):
    """The v1 global kill switch (AI_KILL_SWITCH) is engaged.

    Defined in core so every live AI surface — gateway calls, voice
    sessions — refuses with the same code without importing the ai
    module. ``ai.budget`` subclasses it with its budget-exhausted error
    so existing graceful paths keep catching it there.
    """

    code = "ai_kill_switch_engaged"
    default_message = "AI service is stopped by the operator kill switch"
    retryable = False


class InsufficientStockError(DomainError):
    code = "insufficient_stock"
    http_status = 409
    default_message = "Insufficient stock"


class CircuitOpenError(DomainError):
    code = "circuit_open"
    http_status = 503
    default_message = "Circuit breaker is open"
    retryable = True


class StorageUnavailableError(DomainError):
    # Durable storage is required for this operation but is not configured.
    code = "storage_unavailable"
    http_status = 503
    default_message = "Object storage is unavailable"
    retryable = True


class ExternalProviderError(DomainError):
    code = "external_provider_error"
    http_status = 502
    default_message = "External provider error"
    retryable = True


class PayloadTooLargeError(DomainError):
    code = "payload_too_large"
    http_status = 413
    default_message = "Request body too large"


def retryable_for_status(status: int) -> bool:
    """Whether an HTTP status is one the client may send again.

    The rule the envelope needs and that no caller should re-derive: a 5xx is
    the server's fault and worth a retry, a 4xx is the client's and is not.
    """
    return status >= 500


def build_error_envelope(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The one writer of the v2 envelope's key set.

    Framework-shaped failures (a request that never reached a route, an
    unhandled crash) carry no ``DomainError``, so they build the same body
    through here rather than hand-assembling a fifth shape.
    """
    body: dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "request_id": request_id,
        }
    }
    # Only when there is something to say, so every error that has none keeps its exact old shape.
    if details:
        body["error"]["details"] = details
    return body


def retry_after_seconds(exc: DomainError) -> int | None:
    """The whole seconds to advertise in ``Retry-After``, or ``None``.

    At least one second: ``Retry-After: 0`` tells a client to retry immediately,
    which is exactly what a limiter is trying to prevent.
    """
    hint = getattr(exc, "retry_after_seconds", None)
    if hint is None:
        return None
    return max(1, int(round(hint)))


def error_headers(exc: DomainError) -> dict[str, str]:
    """Response headers an error contract requires (today: ``Retry-After``)."""
    seconds = retry_after_seconds(exc)
    return {"Retry-After": str(seconds)} if seconds is not None else {}


def build_error_body(exc: DomainError, request_id: str | None = None) -> dict[str, Any]:
    """Unified error body: ``{error: {code, message, retryable, request_id}}`` plus ``details``.

    ``message`` is the one a person reads, so it is translated to Modern Standard
    Arabic whenever the catalogue knows the canonical text. The exception itself
    keeps the English line: that is what logs and tests key on, and it never
    changes shape under them.
    """
    body = build_error_envelope(
        exc.code,
        arabic_for(exc.message) or exc.message,
        retryable=exc.retryable,
        request_id=request_id,
        details=exc.details if exc.expose_details else None,
    )
    # A throttled client needs the wait even when the internal details stay
    # internal; this is the one detail that is always for the caller.
    seconds = retry_after_seconds(exc)
    if seconds is not None:
        body["retry_after"] = seconds
    return body
