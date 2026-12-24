"""WhatsApp batch 1: inbound media ids, outbound Graph upload, the six
missing webhook fields, and BSUID replies.

The inbound fixtures are Meta's real shape — a media ``id`` and the caption
INSIDE the media object. The old fixture invented a ``link`` and a top-level
caption, which is exactly how a customer's photo killing its own ingest
stayed green.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.core.errors import ExternalProviderError
from app.modules.conversations.gateway import whatsapp as wa_module
from app.modules.conversations.gateway.base import OutboundMessage, ProviderCredentials
from app.modules.conversations.gateway.whatsapp import WhatsAppAdapter
from app.modules.conversations.gateway.whatsapp_coexistence import extract_content, extract_media
from app.modules.conversations.gateway.whatsapp_events import parse_whatsapp_events
from app.modules.conversations.gateway.whatsapp_templates import build_send_components
from app.workers.message_worker import whatsapp_bsuid_meta

adapter = WhatsAppAdapter()
CREDS = ProviderCredentials({"phone_number_id": "456", "access_token": "tok", "app_id": "999"})
BSUID = "EG.1234567890123456"


def _payload(*messages: dict, contacts: list | None = None) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1001",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "456"},
                            "contacts": contacts or [],
                            "messages": list(messages),
                        },
                    }
                ],
            }
        ],
    }


def _change(field: str, value: dict, entry_id: str = "1001") -> dict:
    return {"entry": [{"id": entry_id, "changes": [{"field": field, "value": value}]}]}


# ---------------------------------------------------------------- inbound media


def test_inbound_image_id_and_caption_inside_the_media_object() -> None:
    messages = adapter.parse_inbound(
        _payload(
            {
                "id": "wamid.img",
                "from": "201111111111",
                "from_user_id": BSUID,
                "timestamp": "1700000000",
                "type": "image",
                "image": {"id": "1234567890", "mime_type": "image/jpeg", "caption": "ده المقاس؟"},
            }
        )
    )
    (message,) = messages
    assert message.body == "ده المقاس؟"
    assert message.media_url is None  # the id is NOT a URL
    assert message.provider_media_id == "1234567890"
    assert message.media_mime_type == "image/jpeg"
    assert message.content_type == "image"
    assert message.bsuid == BSUID  # alias kept beside the phone identity


def test_inbound_document_keeps_its_filename_and_voice_is_audio() -> None:
    doc, voice = adapter.parse_inbound(
        _payload(
            {
                "id": "wamid.doc",
                "from": "201111111111",
                "type": "document",
                "document": {
                    "id": "222",
                    "mime_type": "application/pdf",
                    "filename": "../فاتورة.pdf",
                    "caption": "الفاتورة",
                },
            },
            {
                "id": "wamid.voice",
                "from": "201111111111",
                "type": "audio",
                "audio": {"id": "333", "mime_type": "audio/ogg; codecs=opus", "voice": True},
            },
        )
    )
    assert doc.media_filename == "فاتورة.pdf"  # basename only
    assert doc.content_type == "file"
    assert voice.content_type == "voice"
    assert voice.provider_media_id == "333"


def test_extract_content_never_returns_a_bare_id_as_a_url() -> None:
    body, media_url, media_type, content_type = extract_content(
        {"type": "video", "video": {"id": "999", "caption": "شوف"}}
    )
    assert (body, media_url, media_type, content_type) == ("شوف", None, "video", "video")
    assert extract_media({"type": "text", "text": {"body": "x"}}) is None


async def test_resolve_media_looks_up_then_downloads_with_the_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/1234567890"):
            return httpx.Response(
                200,
                json={
                    "url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1",
                    "mime_type": "image/jpeg",
                    "file_size": 4,
                    "id": "1234567890",
                },
            )
        return httpx.Response(
            200, content=b"\xff\xd8\xff\xe0", headers={"content-type": "image/jpeg"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        data, mime = await adapter.resolve_media(CREDS, "1234567890", _client=client)
    assert data == b"\xff\xd8\xff\xe0"
    assert mime == "image/jpeg"
    assert [r.headers["authorization"] for r in seen] == ["Bearer tok", "Bearer tok"]


async def test_resolve_media_refuses_oversize_and_path_injection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"url": "https://lookaside.fbsbx.com/x", "file_size": 999 * 1024 * 1024},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ExternalProviderError, match="size limit"):
            await adapter.resolve_media(CREDS, "123", _client=client)
        with pytest.raises(ExternalProviderError, match="unusable"):
            await adapter.resolve_media(CREDS, "../456/messages", _client=client)


# ---------------------------------------------------------------- outbound media


async def test_upload_media_posts_multipart_and_returns_the_id() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = request.content
        return httpx.Response(200, json={"id": "media-42"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        media_id = await adapter.upload_media(
            CREDS, data=b"\xff\xd8\xffx", mime="image/jpeg", filename="a.jpg", _client=client
        )
    assert media_id == "media-42"
    assert captured["url"].endswith("/456/media")
    assert b"messaging_product" in captured["body"]
    assert b"whatsapp" in captured["body"]
    assert b"image/jpeg" in captured["body"]


async def test_send_uploads_bytes_then_sends_by_media_id(monkeypatch) -> None:
    from app.modules.conversations.gateway import whatsapp_throughput

    async def _noop(_phone):
        return 0.0

    monkeypatch.setattr(whatsapp_throughput, "acquire", _noop)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-42"})
        return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})

    message = OutboundMessage(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref="201111111111",
        body="طلبك",
        media_url="s3://outbound-media/x.jpg",
        meta={
            "media_type": "image",
            "media_bytes": b"\xff\xd8\xffx",
            "media_mime": "image/jpeg",
            "filename": "x.jpg",
        },
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await adapter.send(CREDS, message, _client=client) == "wamid.out"
    sent = json.loads(requests[-1].content)
    assert sent["image"] == {"id": "media-42", "caption": "طلبك"}
    assert "link" not in sent["image"]


async def test_resumable_upload_returns_the_header_handle() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/999/uploads"):
            assert request.url.params["file_type"] == "image/png"
            assert request.url.params["file_length"] == "4"
            return httpx.Response(200, json={"id": "upload:abc"})
        assert request.headers["authorization"] == "OAuth tok"
        assert request.headers["file_offset"] == "0"
        assert request.content == b"\x89PNG"
        return httpx.Response(200, json={"h": "4::aGVsbG8="})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        handle = await adapter.upload_template_header_handle(
            CREDS, data=b"\x89PNG", mime="image/png", filename="h.png", _client=client
        )
    assert handle == "4::aGVsbG8="
    assert len(seen) == 2


async def test_resumable_upload_without_app_id_fails_honestly(monkeypatch) -> None:
    monkeypatch.setattr(wa_module, "get_settings", lambda: SimpleNamespace(meta_app_id=""))
    creds = ProviderCredentials({"phone_number_id": "456", "access_token": "tok"})
    with pytest.raises(ExternalProviderError, match="app id"):
        await adapter.upload_template_header_handle(creds, data=b"x", mime="image/png")


def test_template_header_send_accepts_a_media_id_not_both() -> None:
    components = build_send_components(
        {"header_media": {"type": "image", "id": "media-42"}, "body_params": ["أحمد"]}
    )
    assert components[0]["parameters"] == [{"type": "image", "image": {"id": "media-42"}}]
    with pytest.raises(Exception, match="exactly one"):
        build_send_components(
            {"header_media": {"type": "image", "id": "1", "link": "https://x.example/a.jpg"}}
        )


# ---------------------------------------------------------------- BSUID replies


def _outbound(**kw) -> OutboundMessage:
    return OutboundMessage(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        message_id=uuid.uuid4(),
        customer_ref=kw.pop("customer_ref", "201111111111"),
        **kw,
    )


def test_bsuid_reply_uses_recipient_and_omits_to() -> None:
    payload = adapter._build_send_payload(
        _outbound(customer_ref=BSUID, body="أهلًا", meta={"bsuid": BSUID})
    )
    assert payload["recipient"] == BSUID
    assert "to" not in payload


def test_phone_reply_still_uses_to_and_reaction_addresses_bsuid() -> None:
    payload = adapter._build_send_payload(_outbound(body="أهلًا"))
    assert payload["to"] == "201111111111"
    assert "recipient" not in payload
    reaction = adapter._build_send_payload(
        _outbound(
            customer_ref=BSUID,
            body="❤️",
            meta={"bsuid": BSUID, "reaction_to_provider_id": "wamid.1"},
        )
    )
    assert reaction["recipient"] == BSUID
    assert "to" not in reaction


def test_worker_marks_only_bsuid_identities() -> None:
    bsuid_identity = SimpleNamespace(external_id=BSUID, extra={"identity_type": "bsuid"})
    phone_identity = SimpleNamespace(
        external_id="201111111111", extra={"identity_type": "phone", "bsuid": BSUID}
    )
    legacy = SimpleNamespace(external_id=BSUID, extra={})
    assert whatsapp_bsuid_meta("whatsapp", bsuid_identity) == {"bsuid": BSUID}
    assert whatsapp_bsuid_meta("whatsapp", legacy) == {"bsuid": BSUID}
    assert whatsapp_bsuid_meta("whatsapp", phone_identity) == {}
    assert whatsapp_bsuid_meta("telegram", bsuid_identity) == {}


# ---------------------------------------------------------------- webhook fields


def test_user_preferences_stop_and_resume_parse() -> None:
    events = parse_whatsapp_events(
        _change(
            "user_preferences",
            {
                "messaging_product": "whatsapp",
                "metadata": {"phone_number_id": "456"},
                "user_preferences": [
                    {
                        "wa_id": "201111111111",
                        "user_id": BSUID,
                        "parent_user_id": "EG.ENT.1",
                        "category": "marketing_messages",
                        "value": "stop",
                        "detail": "User requested to stop marketing messages",
                        "timestamp": 1764750000,
                    }
                ],
            },
        )
    )
    assert events == [
        {
            "kind": "user_preference",
            "wa_id": "201111111111",
            "bsuid": BSUID,
            "category": "marketing_messages",
            "value": "stop",
            "detail": "User requested to stop marketing messages",
            "timestamp": 1764750000,
            "phone_number_id": "456",
        }
    ]


def test_calls_parse_without_storing_sdp() -> None:
    events = parse_whatsapp_events(
        _change(
            "calls",
            {
                "metadata": {"phone_number_id": "456"},
                "calls": [
                    {
                        "id": "wacid.1",
                        "from": "201111111111",
                        "from_user_id": BSUID,
                        "to": "201000000000",
                        "event": "connect",
                        "direction": "USER_INITIATED",
                        "timestamp": "1764750000",
                        "session": {"sdp_type": "offer", "sdp": "v=0 secret-session"},
                    },
                    {
                        "id": "wacid.1",
                        "from": "201111111111",
                        "to": "201000000000",
                        "event": "terminate",
                        "direction": "USER_INITIATED",
                        "status": "COMPLETED",
                        "duration": 134,
                        "timestamp": "1764750134",
                    },
                ],
            },
        )
    )
    assert [e["event"] for e in events] == ["connect", "terminate"]
    assert events[0]["customer_ref"] == "201111111111"
    assert events[1]["duration"] == 134
    assert "secret-session" not in json.dumps(events)


def test_template_quality_category_name_and_security_parse() -> None:
    quality = parse_whatsapp_events(
        _change(
            "message_template_quality_update",
            {
                "message_template_id": "77",
                "message_template_name": "order_ready",
                "message_template_language": "ar",
                "previous_quality_score": "GREEN",
                "new_quality_score": "RED",
            },
        )
    )[0]
    assert quality["kind"] == "template_quality"
    assert quality["new_quality"] == "RED"

    impending = parse_whatsapp_events(
        _change(
            "template_category_update",
            {
                "message_template_name": "order_ready",
                "message_template_language": "ar",
                "correct_category": "MARKETING",
                "new_category": "UTILITY",
                "category_update_timestamp": 1764800000,
            },
        )
    )[0]
    assert impending["correct_category"] == "MARKETING"
    assert impending["previous_category"] is None

    completed = parse_whatsapp_events(
        _change(
            "template_category_update",
            {
                "message_template_name": "order_ready",
                "previous_category": "UTILITY",
                "new_category": "MARKETING",
            },
        )
    )[0]
    assert completed["new_category"] == "MARKETING"

    name = parse_whatsapp_events(
        _change(
            "phone_number_name_update",
            {
                "decision": "REJECTED",
                "requested_verified_name": "FIHRIST",
                "rejection_reason": "NAME_NOT_MATCHING",
                "display_phone_number": "201000000000",
            },
        )
    )[0]
    assert name["decision"] == "REJECTED"

    security = parse_whatsapp_events(
        _change("security", {"event": "PIN_RESET_REQUEST", "requester": "201111111111"})
    )[0]
    assert security["event"] == "PIN_RESET_REQUEST"


def test_account_level_fields_route_by_business_account() -> None:
    """A template-quality delivery names no phone number; it must still place."""
    payload = _change(
        "message_template_quality_update",
        {"message_template_name": "x", "new_quality_score": "RED"},
        entry_id="waba-9",
    )
    assert adapter.resolve_template_account(payload) == "waba-9"
    security = _change("security", {"event": "PIN_CHANGED"}, entry_id="waba-9")
    assert adapter.resolve_template_account(security) == "waba-9"
