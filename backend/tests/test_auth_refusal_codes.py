"""A credential refusal carries a stable code, because the prose is Arabic now.

The frontend decides two very different things from one 403: "renew the session
and try again" (an expired, missing or revoked access token) or "you are not
allowed to do this" (a real permission denial, never refreshed). It used to
decide that by matching the English message ("missing bearer token"), which
worked until the message a merchant reads became Modern Standard Arabic
(``app/core/user_messages.py``). Matching prose then silently stopped matching,
every expired session landed on a dead "sign in to continue" wall with no
refresh attempt, and the session could only be recovered by signing in again.

So the code is the contract, and these tests hold both ends of it: the identity
layer raises the specific class, and the client's own list names every code.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.errors import (
    AccountInactiveError,
    SessionRevokedError,
    UnauthenticatedError,
    build_error_body,
)
from app.core.user_messages import arabic_for

ROOT = Path(__file__).resolve().parents[2]
API_CLIENT = ROOT / "frontend" / "src" / "lib" / "api.js"

# (class, canonical message, the code the client keys on, status it must keep)
REFUSALS = (
    (UnauthenticatedError, "missing bearer token", "unauthenticated", 403),
    (UnauthenticatedError, "wrong token type", "unauthenticated", 403),
    (UnauthenticatedError, "invalid token", "unauthenticated", 403),
    (SessionRevokedError, "session revoked by password reset", "session_revoked", 403),
    (AccountInactiveError, "account is inactive", "account_inactive", 403),
)


def test_each_refusal_carries_its_own_code() -> None:
    for cls, message, code, _status in REFUSALS:
        assert cls(message).code == code, message


def test_the_status_stays_403_for_clients_that_already_handle_it() -> None:
    # Changing 403 to 401 would be more correct HTTP and a breaking change for
    # every client in the wild; the code carries the distinction instead.
    for cls, message, _code, status in REFUSALS:
        assert cls(message).http_status == status, message


def test_the_person_still_reads_arabic() -> None:
    for cls, message, _code, _status in REFUSALS:
        body = build_error_body(cls(message), request_id="req_1")
        assert body["error"]["message"] == arabic_for(message), message
        assert re.search(r"[\u0600-\u06ff]", body["error"]["message"]), message


def test_the_client_keys_on_exactly_these_codes() -> None:
    # The guard against drift in the direction that broke production: a new
    # refusal code that the client does not list is a session that cannot renew.
    source = API_CLIENT.read_text(encoding="utf-8")
    block = re.search(
        r"AUTHENTICATION_DENIAL_CODES = new Set\(\[(.*?)\]\)", source, re.S
    )
    assert block, "the client's code list is gone; the prose match alone cannot work"
    known = set(re.findall(r'"([a-z_]+)"', block.group(1)))
    assert {code for _cls, _m, code, _s in REFUSALS} <= known, sorted(known)


def test_a_permission_denial_is_not_in_that_list() -> None:
    # A role that lacks settings:write must never trigger a token refresh.
    source = API_CLIENT.read_text(encoding="utf-8")
    block = re.search(
        r"AUTHENTICATION_DENIAL_CODES = new Set\(\[(.*?)\]\)", source, re.S
    )
    assert block
    assert "permission_denied" not in block.group(1)
