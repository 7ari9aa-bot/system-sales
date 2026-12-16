"""Messenger Platform settings: greeting, Get Started, menu, ice breakers, labels.

Verified before building: nothing in the backend touched /me/messenger_profile at all, so none of
these settings had a lifecycle. Each test pins the exact JSON Meta documents.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.errors import ValidationError
from app.modules.conversations.gateway.messenger_profile import MessengerProfile

TOKEN = "page-token"


def _record(payload: dict | None = None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=payload or {"result": "success"})

    return seen, httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_greeting_posts_metas_documented_shape():
    seen, transport = _record()
    async with httpx.AsyncClient(transport=transport) as http:
        await MessengerProfile().set_greeting(http, token=TOKEN, text="أهلاً بيك في المتجر")
    body = json.loads(seen[0].content)
    assert body == {"greeting": [{"locale": "default", "text": "أهلاً بيك في المتجر"}]}
    assert seen[0].url.path.endswith("/me/messenger_profile")


@pytest.mark.asyncio
async def test_get_started_and_menu_and_ice_breakers_use_their_own_fields():
    seen, transport = _record()
    profile = MessengerProfile()
    async with httpx.AsyncClient(transport=transport) as http:
        await profile.set_get_started(http, token=TOKEN)
        await profile.set_persistent_menu(
            http,
            token=TOKEN,
            items=[{"type": "postback", "title": "المنتجات", "payload": "PRODUCTS"}],
        )
        await profile.set_ice_breakers(
            http, token=TOKEN, questions=[{"question": "الشحن كام؟", "payload": "SHIPPING"}]
        )
    bodies = [json.loads(r.content) for r in seen]
    assert bodies[0] == {"get_started": {"payload": "GET_STARTED"}}
    assert bodies[1]["persistent_menu"][0]["call_to_actions"][0]["payload"] == "PRODUCTS"
    assert bodies[1]["persistent_menu"][0]["composer_input_disabled"] is False
    assert bodies[2] == {
        "ice_breakers": [
            {
                "locale": "default",
                "call_to_actions": [{"question": "الشحن كام؟", "payload": "SHIPPING"}],
            }
        ]
    }


@pytest.mark.asyncio
async def test_metas_limits_are_enforced_before_the_call():
    """One past Meta's cap is refused locally; exactly at the cap reaches Meta.

    The caps are Meta's — 4 ice breakers, 20 menu items, a 160-character
    greeting. This test once sent 4 questions and 6 items expecting refusal,
    encoding a narrower limit Meta never set (5 is its menu recommendation,
    not its cap), so the boundary itself is asserted allowed below.
    """
    seen, transport = _record()
    profile = MessengerProfile()
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(ValidationError):
            await profile.set_ice_breakers(
                http,
                token=TOKEN,
                questions=[{"question": f"q{i}", "payload": "P"} for i in range(5)],
            )
        with pytest.raises(ValidationError):
            await profile.set_persistent_menu(
                http,
                token=TOKEN,
                items=[{"type": "postback", "title": "t", "payload": "P"}] * 21,
            )
        with pytest.raises(ValidationError):
            await profile.set_greeting(http, token=TOKEN, text="x" * 161)
        assert seen == [], "an over-limit setting must never reach Meta"

        await profile.set_ice_breakers(
            http,
            token=TOKEN,
            questions=[{"question": f"q{i}", "payload": "P"} for i in range(4)],
        )
        await profile.set_persistent_menu(
            http,
            token=TOKEN,
            items=[{"type": "postback", "title": "t", "payload": "P"}] * 20,
        )
        await profile.set_greeting(http, token=TOKEN, text="x" * 160)
    assert len(seen) == 3


@pytest.mark.asyncio
async def test_labels_go_on_the_conversation_and_removal_uses_fields():
    seen, transport = _record()
    profile = MessengerProfile()
    async with httpx.AsyncClient(transport=transport) as http:
        await profile.add_labels(http, token=TOKEN, psid="PSID1", labels=["VIP"])
        await profile.remove_labels(http, token=TOKEN, psid="PSID1", labels=["VIP"])
    assert json.loads(seen[0].content) == {"custom_labels": ["VIP"]}
    assert seen[0].url.path.endswith("/PSID1/custom_labels")
    assert seen[1].method == "DELETE"
    assert seen[1].url.params["fields"] == "VIP"


@pytest.mark.asyncio
async def test_metas_refusal_is_carried_not_swallowed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": 100, "message": "Invalid parameter"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(Exception) as exc:
            await MessengerProfile().set_get_started(http, token=TOKEN)
    assert "Invalid parameter" in str(exc.value)
