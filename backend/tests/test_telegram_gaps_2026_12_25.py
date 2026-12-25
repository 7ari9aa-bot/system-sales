"""Telegram Bot API gaps: callback ack, reactions, typing, edit/delete, poll, 429."""

import httpx
import pytest

from app.modules.conversations.gateway.base import OutboundMessage, ProviderCredentials
from app.modules.conversations.gateway.telegram import TelegramAdapter

CREDS = ProviderCredentials(config={"bot_token": "123:abc"})


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_429_waits_retry_after_and_succeeds():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(
                429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 0}}
            )
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    adapter = TelegramAdapter()
    async with _client(handler) as client:
        out = await adapter.send(
            CREDS,
            OutboundMessage(
                tenant_id=None, conversation_id=None, message_id=None, customer_ref="42", body="hi"
            ),
            _client=client,
        )
    assert out == "42:7" and len(calls) == 2


@pytest.mark.asyncio
async def test_reaction_typing_edit_delete_poll_callback_methods():
    seen = []

    def handler(request):
        import json

        seen.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    adapter = TelegramAdapter()
    async with _client(handler) as client:
        await adapter.answer_callback(CREDS, "cb1", client)
        await adapter.send_chat_action(CREDS, "42", "typing", client)
        await adapter.set_reaction(CREDS, "42", "5", "❤️", client)
        await adapter.edit_message(CREDS, "42", "5", "new", client)
        await adapter.delete_message(CREDS, "42", "5", client)
        out = await adapter.send(
            CREDS,
            OutboundMessage(
                tenant_id=None,
                conversation_id=None,
                message_id=None,
                customer_ref="42",
                body="[poll]",
                meta={"telegram_poll": {"question": "أي لون؟", "options": ["أسود", "أبيض"]}},
            ),
            _client=client,
        )
        await adapter.send(
            CREDS,
            OutboundMessage(
                tenant_id=None,
                conversation_id=None,
                message_id=None,
                customer_ref="42",
                body="اختر",
                meta={"quick_replies": [{"title": "أسود", "payload": "أسود"}]},
            ),
            _client=client,
        )
    assert out == "42:9"
    methods = [m for m, _ in seen]
    assert methods == [
        "answerCallbackQuery",
        "sendChatAction",
        "setMessageReaction",
        "editMessageText",
        "deleteMessage",
        "sendPoll",
        "sendMessage",
    ]
    assert seen[2][1]["reaction"] == [{"type": "emoji", "emoji": "❤️"}]
    assert seen[5][1]["is_anonymous"] is False
    assert seen[6][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "أسود"


def test_parse_inbound_reaction_and_poll_answer():
    adapter = TelegramAdapter()
    reaction = adapter.parse_inbound(
        {
            "message_reaction": {
                "chat": {"id": 42, "type": "private"},
                "message_id": 5,
                "date": 1,
                "user": {"id": 42, "first_name": "ملك"},
                "new_reaction": [{"type": "emoji", "emoji": "🔥"}],
            }
        }
    )
    assert reaction[0].content_type == "reaction" and reaction[0].body == "🔥"
    assert reaction[0].reply_to_message_id == "42:5"
    answer = adapter.parse_inbound(
        {
            "poll_answer": {
                "poll_id": "p1",
                "user": {"id": 42, "first_name": "ملك"},
                "option_ids": [1],
            }
        }
    )
    assert "2" in answer[0].body
