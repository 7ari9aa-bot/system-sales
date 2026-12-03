"""A dead refresh token answers 401, not 403.

The deployed client reads 401 as "this session is over, sign in again" and 403 as
"you are not allowed to do this". Answering a revoked, expired or unknown refresh
token with 403 left the browser on a permission wall instead of the sign-in page,
which is what a person sees when their session ends.
"""

from __future__ import annotations

import inspect
import re

from app.core.errors import AccountInactiveError, SessionRevokedError
from app.modules.identity.services import auth as auth_service


def test_session_revoked_is_a_401() -> None:
    assert SessionRevokedError.code == "session_revoked"
    assert SessionRevokedError.http_status == 401


def test_inactive_account_is_a_403_with_its_own_code() -> None:
    assert AccountInactiveError.code == "account_inactive"
    assert AccountInactiveError.http_status == 403


def test_refresh_never_refuses_with_a_bare_permission_error() -> None:
    """Guards the three refusal points, which have no database-free test."""
    source = inspect.getsource(auth_service.AuthService.refresh)
    refused = re.findall(r"raise (\w+)\(\"([^\"]+)\"\)", source)
    assert refused, "the refresh path stopped refusing anything; the guard is blind"
    for cls, message in refused:
        assert cls in {"SessionRevokedError", "AccountInactiveError"}, (
            f"refresh refuses {message!r} with {cls}, which the client reads as a "
            "permission problem instead of an ended session"
        )
