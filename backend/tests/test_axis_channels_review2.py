"""Axis channels re-review fixes: scope refusal parity, page union, IG subscribe,
telegram callback/channel-post, diagnostics scope truth."""

from __future__ import annotations

import pytest

from app.modules.conversations.gateway.telegram import TelegramAdapter
from app.modules.customers.meta_channel_diagnostics import _required_scopes
from app.modules.customers.meta_oauth import _union_pages
from app.modules.customers.meta_scopes import missing_messenger_scopes


def test_missing_messenger_scopes_names_unticked():
    granted = ["pages_show_list", "pages_read_engagement"]
    assert missing_messenger_scopes(granted) == ["pages_manage_metadata", "pages_messaging"]
    assert (
        missing_messenger_scopes(
            ["pages_show_list", "pages_read_engagement", "pages_manage_metadata", "pages_messaging"]
        )
        == []
    )


def test_union_pages_dedupes_and_keeps_portfolio_page():
    accounts = [{"id": "1", "access_token": "a"}]
    portfolio = [{"id": "2", "access_token": "b"}, {"id": "1", "access_token": "dup"}]
    union = _union_pages(accounts, portfolio, [])
    assert [p["id"] for p in union] == ["1", "2"]
    assert union[0]["access_token"] == "a"


def test_diagnostics_required_scopes_are_truthful():
    assert "pages_manage_metadata" in _required_scopes("facebook")
    assert "whatsapp_business_messaging" in _required_scopes("whatsapp")
    ig_login = _required_scopes("instagram", {"login": "instagram"})
    assert "instagram_business_manage_insights" not in ig_login


def test_telegram_callback_query_is_a_customer_turn():
    adapter = TelegramAdapter()
    out = adapter.parse_inbound(
        {
            "callback_query": {
                "id": "cb1",
                "from": {"first_name": "Mona", "username": "mona"},
                "data": "size:L",
                "message": {"message_id": 9, "chat": {"id": 42, "type": "private"}},
            }
        }
    )
    assert len(out) == 1
    assert out[0].body == "size:L"
    assert out[0].customer_ref == "42"


def test_telegram_channel_post_is_not_a_customer():
    adapter = TelegramAdapter()
    out = adapter.parse_inbound(
        {"channel_post": {"message_id": 1, "chat": {"id": -100, "type": "channel"}, "text": "hi"}}
    )
    assert out == []


def test_telegram_edit_is_not_deduped_away():
    adapter = TelegramAdapter()
    base = {"message_id": 5, "chat": {"id": 7, "type": "private"}, "text": "a"}
    first = adapter.parse_inbound({"message": base})
    edited = adapter.parse_inbound({"edited_message": {**base, "text": "b", "edit_date": 99}})
    # Same scoped id by contract: ingest updates the row in place.
    assert first[0].channel_message_id == edited[0].channel_message_id
    assert edited[0].body == "b"


@pytest.mark.asyncio
async def test_instagram_login_subscribes_webhooks():
    from app.modules.customers.instagram_login import subscribe_webhooks

    calls = []

    class FakeResp:
        status_code = 200

        def json(self):
            return {"success": True}

    class FakeHttp:
        async def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return FakeResp()

    await subscribe_webhooks(FakeHttp(), account_id="123", access_token="tok")
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert url.endswith("/123/subscribed_apps")
    assert "messages" in kwargs["params"]["subscribed_fields"]
    assert "comments" in kwargs["params"]["subscribed_fields"]
