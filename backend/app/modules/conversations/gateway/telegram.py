"""Telegram Bot API adapter.

Tenant resolution: the webhook URL carries ?tenant_key=<public_key> (Telegram
updates contain no stable bot identifier), matched against integrations config.
Outbound: sendMessage via the Bot API.
"""

from __future__ import annotations

import asyncio

import httpx

from app.core.circuit_breaker import PROVIDER_TELEGRAM, get_breaker
from app.core.config import get_settings
from app.core.errors import ExternalProviderError
from app.modules.conversations.gateway.base import (
    ChannelAdapter,
    InboundMessage,
    OutboundMessage,
    ProviderCredentials,
    StatusUpdate,
    parse_provider_body,
)
from app.modules.conversations.gateway.telegram_media import (
    MAX_CAPTION_CHARS,
    TelegramLimitError,
    check_file,
    file_field,
    send_method,
)

API_BASE = "https://api.telegram.org"

# §155: Telegram update kind → canonical Message.content_type. Checked in this
# order — an `animation` update also carries a `document` field, so animation
# must win over document; a `video_note` is a round video message.
_MEDIA_CONTENT: dict[str, str] = {
    "photo": "image",
    "voice": "voice",
    "video": "video",
    "video_note": "video",
    "animation": "video",
    "audio": "file",
    "document": "file",
}


def _split_4096(text: str) -> list[str]:
    """Telegram caps sendMessage at 4096 chars; split preferring whitespace."""
    limit = 4096
    if len(text) <= limit:
        return [text]
    chunks, rest = [], text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit + 1)
        if cut < limit // 2:
            cut = rest.rfind(" ", 0, limit + 1)
        if cut < limit // 2:
            chunks.append(rest[:limit])
            rest = rest[limit:]
        else:
            chunks.append(rest[:cut])
            rest = rest[cut + 1 :]
    if rest:
        chunks.append(rest)
    return chunks


class TelegramAdapter(ChannelAdapter):
    name = "telegram"

    def verify_request(self, query_params: dict[str, str]) -> str | None:
        return None  # no handshake

    def check_signature(self, headers: dict[str, str], raw_body: bytes) -> bool:
        # §176 fail-closed: an unconfigured secret rejects ALL traffic rather
        # than leaving a pre-auth injection path into any tenant.
        import hmac as _hmac

        secret = get_settings().telegram_webhook_secret
        if not secret:
            return False
        provided = headers.get("x-telegram-bot-api-secret-token", "")
        # Compared on BYTES: a str compare_digest raises TypeError on non-ASCII
        # input, which would turn a hostile header into a 500.
        return _hmac.compare_digest(provided.encode(), secret.encode())

    def resolve_tenant_key(self, payload: dict) -> str | None:
        query = payload.get("_query") or {}
        return query.get("tenant_key") or query.get("public_key")

    def parse_inbound(self, payload: dict) -> list[InboundMessage]:
        # Inline-button tap: a customer turn carrying the button's data.
        callback = payload.get("callback_query")
        if isinstance(callback, dict) and isinstance(callback.get("message"), dict):
            msg = callback["message"]
            chat = msg.get("chat", {})
            sender = callback.get("from", {}) or {}
            if chat.get("id") is None:
                return []
            chat_id = str(chat.get("id"))
            name = " ".join(
                x for x in (sender.get("first_name"), sender.get("last_name")) if x
            ) or chat.get("title")
            return [
                InboundMessage(
                    channel=self.name,
                    channel_message_id=f"{chat_id}:callback:{callback.get('id')}",
                    customer_ref=chat_id,
                    customer_name=name,
                    username=sender.get("username"),
                    body=str(callback.get("data") or ""),
                    media_url=None,
                    media_type=None,
                    content_type="text",
                    reply_to_message_id=f"{chat_id}:{msg.get('message_id')}",
                    raw={
                        **msg,
                        "_telegram": {"chat_id": chat_id, "callback_query_id": callback.get("id")},
                    },
                )
            ]
        reaction = payload.get("message_reaction")
        if isinstance(reaction, dict) and isinstance(reaction.get("chat"), dict):
            chat = reaction["chat"]
            sender = reaction.get("user") or {}
            new = reaction.get("new_reaction") or []
            emoji = ""
            for item in new:
                if isinstance(item, dict) and item.get("type") == "emoji":
                    emoji = str(item.get("emoji") or "")
                    break
            chat_id = str(chat.get("id"))
            name = " ".join(
                x for x in (sender.get("first_name"), sender.get("last_name")) if x
            ) or chat.get("title")
            return [
                InboundMessage(
                    channel=self.name,
                    channel_message_id=f"{chat_id}:reaction:{reaction.get('message_id')}:{sender.get('id')}:{reaction.get('date')}",
                    customer_ref=chat_id,
                    customer_name=name,
                    username=sender.get("username"),
                    body=emoji,
                    media_url=None,
                    media_type=None,
                    content_type="reaction",
                    reply_to_message_id=f"{chat_id}:{reaction.get('message_id')}",
                    raw={
                        "_telegram": {
                            "chat_id": chat_id,
                            "chat_type": chat.get("type"),
                            "sender_name": name,
                        }
                    },
                )
            ]
        poll_answer = payload.get("poll_answer")
        if isinstance(poll_answer, dict):
            sender = poll_answer.get("user") or {}
            chat_id = str(sender.get("id") or "")
            if chat_id:
                name = " ".join(x for x in (sender.get("first_name"), sender.get("last_name")) if x)
                options = poll_answer.get("option_ids") or []
                return [
                    InboundMessage(
                        channel=self.name,
                        channel_message_id=f"{chat_id}:poll:{poll_answer.get('poll_id')}",
                        customer_ref=chat_id,
                        customer_name=name,
                        username=sender.get("username"),
                        body="[إجابة استطلاع: "
                        + ", ".join(str(int(o) + 1) for o in options if isinstance(o, int))
                        + "]",
                        media_url=None,
                        media_type=None,
                        content_type="unsupported",
                        raw={
                            "_telegram": {
                                "chat_id": chat_id,
                                "poll_id": poll_answer.get("poll_id"),
                                "option_ids": options,
                            }
                        },
                    )
                ]
        # A post in the store's OWN channel is not a customer conversation.
        if payload.get("channel_post") or payload.get("edited_channel_post"):
            return []
        edited = bool(payload.get("edited_message"))
        update_message = payload.get("message") or payload.get("edited_message") or {}
        chat = update_message.get("chat", {})
        if not chat or update_message.get("message_id") is None:
            return []
        # Service messages (joins, pins, title changes) are not customer turns.
        if any(
            k in update_message
            for k in ("new_chat_members", "left_chat_member", "pinned_message", "new_chat_title")
        ):
            return []
        sender = update_message.get("from", {}) or {}
        caption = update_message.get("caption")
        media_kind, content_type, file_id, mime = self._extract_media(update_message)
        chat_id = str(chat.get("id"))
        # message_id is unique ONLY within its chat: unscoped, the same id
        # from two customers collided and the second message was dropped.
        scoped_id = f"{chat_id}:{update_message.get('message_id')}"
        reply = (update_message.get("reply_to_message") or {}).get("message_id")
        body = update_message.get("text") or caption
        if body is None and file_id is None:
            body, content_type = self._placeholder(update_message)
            if body is None:
                return []
        name = " ".join(
            x for x in (sender.get("first_name"), sender.get("last_name")) if x
        ) or chat.get("title")
        raw = {
            **update_message,
            "_telegram": {
                "chat_id": chat_id,
                "chat_type": chat.get("type"),
                "edited": edited,
                "sender_name": " ".join(
                    x for x in (sender.get("first_name"), sender.get("last_name")) if x
                )
                or None,
                "sender_id": str(sender.get("id")) if sender.get("id") is not None else None,
                **({"file_id": file_id, "media_kind": media_kind} if file_id else {}),
            },
        }
        return [
            InboundMessage(
                channel=self.name,
                channel_message_id=scoped_id,
                customer_ref=chat_id,
                customer_name=name,
                username=sender.get("username"),
                body=body,
                media_url=None,
                media_type=mime,
                content_type=content_type,
                reply_to_message_id=f"{chat_id}:{reply}" if reply is not None else None,
                raw=raw,
            )
        ]

    @staticmethod
    def _placeholder(msg: dict) -> tuple[str | None, str]:
        """Honest placeholder for types with no media file to fetch."""
        if isinstance(msg.get("location"), dict):
            loc = msg["location"]
            return f"[موقع: {loc.get('latitude')}, {loc.get('longitude')}]", "location"
        if isinstance(msg.get("venue"), dict):
            v = msg["venue"]
            return f"[مكان: {v.get('title') or ''} {v.get('address') or ''}]".strip(), "location"
        if isinstance(msg.get("contact"), dict):
            c = msg["contact"]
            name = " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x)
            return f"[جهة اتصال: {name} {c.get('phone_number') or ''}]".strip(), "contact"
        if isinstance(msg.get("poll"), dict):
            return f"[استطلاع: {msg['poll'].get('question') or ''}]", "unsupported"
        if isinstance(msg.get("dice"), dict):
            return f"[نرد: {msg['dice'].get('value')}]", "unsupported"
        for kind, label in (
            ("game", "لعبة"),
            ("invoice", "فاتورة"),
            ("successful_payment", "دفعة ناجحة"),
            ("web_app_data", "بيانات تطبيق"),
            ("story", "قصة"),
        ):
            if kind in msg:
                return f"[{label}]", "unsupported"
        return None, "text"

    def parse_status_updates(self, payload: dict) -> list[StatusUpdate]:
        return []  # Bot API has no delivery receipts

    def _extract_media(self, msg: dict) -> tuple[str | None, str, str | None, str | None]:
        """(kind, canonical content_type, file_id, mime) for the first media kind.

        The file_id is resolved via getFile at ingest (the download URL embeds
        the bot token, so it must never be stored as a media_url).
        """
        for kind, content_type in _MEDIA_CONTENT.items():
            if kind not in msg:
                continue
            node = msg[kind]
            if kind == "photo" and isinstance(node, list) and node:
                node = max(node, key=lambda s: (s or {}).get("file_size") or 0)
            if isinstance(node, dict) and node.get("file_id"):
                return kind, content_type, str(node["file_id"]), node.get("mime_type")
        sticker = msg.get("sticker")
        if isinstance(sticker, dict) and sticker.get("file_id"):
            return "sticker", "image", str(sticker["file_id"]), "image/webp"
        return None, "text", None, None

    async def resolve_media(
        self, credentials: ProviderCredentials, file_id: str, _client=None
    ) -> tuple[bytes, str | None]:
        """getFile -> download (<=20MB Bot API limit). Returns (bytes, mime).

        The download URL embeds the bot token: it is used here and never
        returned, stored or logged.
        """
        token = credentials.get("bot_token") or credentials.get("api_key")
        if not token:
            raise ExternalProviderError("telegram integration missing bot_token")

        async def _run(client: httpx.AsyncClient) -> tuple[bytes, str | None]:
            resp = await client.get(f"{API_BASE}/bot{token}/getFile", params={"file_id": file_id})
            data = parse_provider_body(resp, "telegram getFile")
            result = data.get("result") or {}
            file_path = result.get("file_path")
            if resp.status_code >= 400 or not data.get("ok") or not file_path:
                raise ExternalProviderError("telegram getFile refused the file")
            if (result.get("file_size") or 0) > 20 * 1024 * 1024:
                raise ExternalProviderError("telegram file exceeds the 20MB bot download limit")
            dl = await client.get(f"{API_BASE}/file/bot{token}/{file_path}")
            if dl.status_code >= 400 or len(dl.content) > 20 * 1024 * 1024:
                raise ExternalProviderError("telegram file download failed")
            return dl.content, dl.headers.get("content-type")

        if _client is not None:
            return await _run(_client)
        async with httpx.AsyncClient(timeout=30) as client:
            return await _run(client)

    async def _api(self, token: str, method: str, payload: dict, _client=None) -> dict:
        """One Bot API call; 429 waits Telegram's own retry_after (capped) and retries."""

        async def run(client):
            for attempt in range(3):
                resp = await client.post(f"{API_BASE}/bot{token}/{method}", json=payload)
                try:
                    data = resp.json()
                except ValueError:
                    data = {}
                if resp.status_code == 429 or (
                    isinstance(data, dict) and data.get("error_code") == 429
                ):
                    wait = (
                        (data.get("parameters") or {}).get("retry_after")
                        if isinstance(data, dict)
                        else None
                    ) or 1
                    if attempt < 2:
                        await asyncio.sleep(min(float(wait), 10.0))
                        continue
                if resp.status_code >= 400 or not isinstance(data, dict) or not data.get("ok"):
                    raise ExternalProviderError(
                        f"telegram {method} failed: {resp.status_code} {str(data)[:200]}"
                    )
                return data
            raise ExternalProviderError(f"telegram {method} rate limited")

        if _client is not None:
            return await run(_client)
        async with httpx.AsyncClient(timeout=30) as client:
            return await run(client)

    def _token(self, credentials):
        token = credentials.get("bot_token") or credentials.get("api_key")
        if not token:
            raise ExternalProviderError("telegram integration missing bot_token")
        return token

    async def answer_callback(self, credentials, callback_id: str, _client=None) -> None:
        await self._api(
            self._token(credentials),
            "answerCallbackQuery",
            {"callback_query_id": callback_id},
            _client,
        )

    async def send_chat_action(
        self, credentials, chat_id: str, action: str = "typing", _client=None
    ) -> None:
        await self._api(
            self._token(credentials),
            "sendChatAction",
            {"chat_id": chat_id, "action": action},
            _client,
        )

    async def set_reaction(
        self, credentials, chat_id: str, message_id: str, emoji: str, _client=None
    ) -> None:
        reaction = [{"type": "emoji", "emoji": emoji}] if emoji else []
        await self._api(
            self._token(credentials),
            "setMessageReaction",
            {"chat_id": chat_id, "message_id": int(message_id), "reaction": reaction},
            _client,
        )

    async def edit_message(
        self, credentials, chat_id: str, message_id: str, text: str, _client=None
    ) -> None:
        await self._api(
            self._token(credentials),
            "editMessageText",
            {"chat_id": chat_id, "message_id": int(message_id), "text": text[:4096]},
            _client,
        )

    async def delete_message(
        self, credentials, chat_id: str, message_id: str, _client=None
    ) -> None:
        await self._api(
            self._token(credentials),
            "deleteMessage",
            {"chat_id": chat_id, "message_id": int(message_id)},
            _client,
        )

    async def send(
        self,
        credentials: ProviderCredentials,
        message: OutboundMessage,
        _client: httpx.AsyncClient | None = None,
    ) -> str:
        """_client is an injection point for tests (MockTransport)."""
        token = credentials.get("bot_token")
        if not token:
            raise ExternalProviderError("telegram integration missing bot_token")
        if message.meta.get("reaction_to_provider_id") is not None or message.meta.get(
            "telegram_reaction"
        ):
            target = str(message.meta.get("reaction_to_provider_id") or "").rsplit(":", 1)[-1]
            emoji = message.body or ""
            from app.modules.conversations.gateway.whatsapp import REACTION_REMOVED

            if emoji == REACTION_REMOVED:
                emoji = ""
            await self.set_reaction(credentials, message.customer_ref, target, emoji, _client)
            return ""
        markup = message.meta.get("reply_markup")
        quick = message.meta.get("quick_replies") or []
        if quick and not markup:
            markup = {
                "inline_keyboard": [
                    [
                        {
                            "text": str(q.get("title") if isinstance(q, dict) else q)[:64],
                            "callback_data": str(q.get("payload") if isinstance(q, dict) else q)[
                                :64
                            ],
                        }
                    ]
                    for q in quick[:8]
                ]
            }
        reply_to = str(message.meta.get("reply_to_provider_id") or "")
        # Stored ids are chat-scoped ("<chat>:<id>"); Bot API wants the bare id.
        reply_id = reply_to.rsplit(":", 1)[-1] if reply_to else ""
        reply_params = {"message_id": int(reply_id)} if reply_id.isdigit() else None
        # (Bot API method, its parameters) for each call this message needs, in order.
        calls: list[tuple[str, dict]] = []
        poll = message.meta.get("telegram_poll")
        if isinstance(poll, dict):
            calls.append(
                (
                    "sendPoll",
                    {
                        "chat_id": message.customer_ref,
                        "question": str(poll.get("question") or "")[:300],
                        "options": [
                            {"text": str(o)[:100]} for o in (poll.get("options") or [])[:10]
                        ],
                        "is_anonymous": False,
                    },
                )
            )
        elif message.media_url:
            method = send_method(message.meta.get("media_type"))
            try:
                check_file(
                    method,
                    message.media_url,
                    message.meta.get("media_size_bytes"),
                    message.meta.get("filename"),
                )
            except TelegramLimitError as exc:
                raise ExternalProviderError(f"telegram send refused: {exc}") from exc
            params: dict = {"chat_id": message.customer_ref, file_field(method): message.media_url}
            caption = message.body or ""
            # A caption rides with the file when it fits; a longer text follows as its own message.
            if caption and len(caption) <= MAX_CAPTION_CHARS:
                params["caption"] = caption
                caption = ""
            if markup and not caption:
                params["reply_markup"] = markup
            calls.append((method, params))
            if caption:
                for chunk in _split_4096(caption):
                    text = {"chat_id": message.customer_ref, "text": chunk}
                    calls.append(("sendMessage", text))
                if markup:
                    calls[-1][1]["reply_markup"] = markup
        else:
            chunks = _split_4096(message.body or "[media]")
            for chunk in chunks:
                calls.append(("sendMessage", {"chat_id": message.customer_ref, "text": chunk}))
            if markup:
                calls[-1][1]["reply_markup"] = markup

        if reply_params and calls:
            calls[0][1]["reply_parameters"] = reply_params

        async def _call(client: httpx.AsyncClient, method: str, payload: dict) -> str:
            data = await self._api(token, method, payload, client)
            try:
                message_id = data["result"]["message_id"]
            except (KeyError, TypeError) as exc:
                raise ExternalProviderError(
                    f"telegram send: ok but no result.message_id: {str(data)[:200]}"
                ) from exc
            if not message_id:
                raise ExternalProviderError("telegram send: empty message id in response")
            return f"{message.customer_ref}:{message_id}"

        async def _post() -> str:
            """Post every call and return the FIRST message id — entirely inside the breaker."""
            ids: list[str] = []
            if _client is not None:
                for method, params_ in calls:
                    ids.append(await _call(_client, method, params_))
            else:
                async with httpx.AsyncClient(timeout=30) as client:
                    for method, params_ in calls:
                        ids.append(await _call(client, method, params_))
            return ids[0]

        # §47: the outbound call goes through the process-wide `provider.telegram`
        # breaker, so a dead provider is backed off instead of hammered. An OPEN
        # breaker raises CircuitOpenError; deciding whether that retries, defers or
        # fails is the caller's job, not the adapter's.
        return await get_breaker(PROVIDER_TELEGRAM).call(_post)


telegram_adapter = TelegramAdapter()
