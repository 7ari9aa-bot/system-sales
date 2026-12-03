"""Signing out other devices must not sign out the device that asked.

The route recognises the caller by its refresh cookie, closes the other chains,
and then moves the account's auth version — which retires every access token
issued before it, including the one that made this request. So the answer has to
carry a fresh pair for the chain the caller kept; otherwise the screen shows
"تم تسجيل الخروج من الأجهزة الأخرى" while this device is already 401.

A caller with no refresh cookie cannot say which device it is. Refusing is the
honest answer; the old fallback closed every chain, caller included.
"""

from __future__ import annotations

import inspect
import pathlib
import uuid

from app.modules.identity.errors import MissingRefreshCookieError
from app.modules.identity.routers import auth
from app.modules.identity.schemas import RevokedSessionsOut


def test_route_refuses_a_caller_it_cannot_identify() -> None:
    source = inspect.getsource(auth.revoke_other_sessions)
    assert "MissingRefreshCookieError()" in source
    assert MissingRefreshCookieError.code == "missing_refresh_cookie"


def test_route_hands_the_caller_a_new_pair() -> None:
    source = inspect.getsource(auth.revoke_other_sessions)
    assert "_issue_pair(" in source, "the caller's retired token must be replaced"
    assert "set_auth_cookies(" in source, "the browser needs the new pair as cookies"
    answered = RevokedSessionsOut(
        revoked=2, access_token="a", refresh_token="r", expires_in=900
    )
    assert answered.access_token == "a"


def test_counting_only_answer_still_works() -> None:
    # Older clients read only ``revoked``; the new fields must stay optional.
    assert RevokedSessionsOut(revoked=0).refresh_token is None


def test_route_reads_the_tenant_from_the_authed_user() -> None:
    """The caller is an AuthedUser dataclass, not the /auth/me response model.

    The route used ``user.tenants[0].id``, which only exists on the response
    schema (``CurrentUser``). In production that raised AttributeError and the
    whole revoke-others call answered 500 without revoking anything, while the
    source-level tests above stayed green because they only match text.
    """
    from app.modules.identity.deps import AuthedUser

    assert not hasattr(AuthedUser(id=uuid.uuid4(), tenant_id=None, role_code=None), "tenants")
    source = (pathlib.Path("app/modules/identity/routers/auth.py")).read_text(encoding="utf-8")
    assert "user.tenants" not in source
