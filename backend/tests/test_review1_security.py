"""Review Team 1 (security) regressions.

Each test pins a hole found by tracing the flow end to end:

1. Email-change confirm accepted a code with NO inbox named. A wrong guess
   then belonged to no account, so the 5-attempt budget never counted it —
   the only bound left was the per-IP bucket, and a correct guess confirmed
   a side outright. The inbox is now required, like verify-email.
2. The IP allowlist compared the socket peer (the proxy, in production)
   against exact strings, so CIDR entries the settings validator accepts
   never matched, and it was checked for the token's tenant only — naming
   another tenant in X-Tenant-Id walked around it.
3. Google OAuth state was signed but not bound to the browser that started
   the flow (login CSRF: a callback URL minted for the attacker's Google
   account signs the victim's browser into the attacker's store).
4. Cookie-sourced refresh/logout skipped the CSRF double-submit every other
   cookie mutation owes (logout CSRF / refresh rotation from a cross-site
   form; SameSite=None cookies ride along).
5. The reply-agent money gate's name backstop missed whole verb families
   (delete/edit an order, adjust/set a price, create/place an order, a
   payment link) — a future LOW tool with one of those names would have
   registered and run inline.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.modules.identity import schemas


def test_email_change_confirm_requires_the_inbox() -> None:
    with pytest.raises(PydanticValidationError):
        schemas.EmailChangeConfirm(code="123456")
    body = schemas.EmailChangeConfirm(code="123456", email="old@example.com")
    assert body.email == "old@example.com"


def test_client_ip_is_proxy_aware_and_allowlist_understands_cidr() -> None:
    from app.core.client_ip import client_ip, ip_allowed

    request = SimpleNamespace(
        headers={"x-forwarded-for": "203.0.113.9, 198.51.100.2"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    # One trusted proxy appends its peer: the real client is one hop from
    # the right, the entry left of it is attacker-injectable.
    assert client_ip(request, trusted_proxy_count=1) == "198.51.100.2"
    assert ip_allowed("198.51.100.2", ["198.51.100.0/24"]) is True
    assert ip_allowed("203.0.113.9", ["198.51.100.0/24"]) is False
    assert ip_allowed("2001:db8::1", ["2001:db8::/32"]) is True
    assert ip_allowed("not-an-ip", ["198.51.100.0/24"]) is False
    assert ip_allowed("198.51.100.2", ["garbage", "198.51.100.2"]) is True


def test_google_state_is_bound_to_the_starting_browser() -> None:
    from app.modules.identity import cookies
    from app.modules.identity.routers.google import state_cookie_matches

    request = SimpleNamespace(cookies={cookies.OAUTH_STATE_COOKIE: "nonce-abc"})
    assert state_cookie_matches(request, {"nonce": "nonce-abc"}) is True
    assert state_cookie_matches(request, {"nonce": "nonce-xyz"}) is False
    assert state_cookie_matches(request, {}) is False
    bare = SimpleNamespace(cookies={})
    assert state_cookie_matches(bare, {"nonce": "nonce-abc"}) is False


@pytest.mark.asyncio
async def test_cookie_sourced_refresh_and_logout_owe_csrf() -> None:
    from app.core.errors import PermissionDeniedError
    from app.modules.identity.routers import auth as auth_router

    request = SimpleNamespace(
        method="POST",
        headers={},
        cookies={"refresh_token": "cookie-token", "csrf_token": "csrf-1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    body = schemas.RefreshRequest()
    with pytest.raises(PermissionDeniedError):
        await auth_router.refresh(body, request, session=None, response=None)
    with pytest.raises(PermissionDeniedError):
        await auth_router.logout(body, request, session=None, response=None)


@pytest.mark.asyncio
async def test_money_gate_backstop_covers_the_verb_families() -> None:
    from app.modules.ai.tools import ToolSpec, _money_action_for_tool, requires_approval

    for name in (
        "delete_order",
        "edit_order",
        "adjust_price",
        "set_price",
        "create_order",
        "place_order",
        "send_payment_link",
        "remove_discount",
    ):
        assert _money_action_for_tool(name) is not None, name
        spec = ToolSpec(name=name, description="", risk_level="LOW", handler=None, args_schema=None)
        assert await requires_approval(spec, autonomy=None) is True, name
    # Read-only lookups stay out of the net.
    assert _money_action_for_tool("price_lookup") is None
    assert _money_action_for_tool("order_status") is None
