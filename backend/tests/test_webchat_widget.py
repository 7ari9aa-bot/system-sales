"""Website-chat widget batch: settings, allowlist, media, prechat, CSAT, read.

Pure rules run everywhere; DB tests skip honestly without a database.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from starlette.requests import Request

from app.core.errors import ValidationError
from app.core.security import create_visitor_token
from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.webchat import webchat_adapter
from app.modules.conversations.models import Conversation, Message
from app.modules.conversations.routers.webchat import (
    CsatRequest,
    WebchatInbound,
    webchat_inbound,
    webchat_visitor_csat,
    webchat_visitor_read,
)
from app.modules.conversations.service import ConversationService
from app.modules.conversations.webchat_media import check_webchat_media
from app.modules.conversations.webchat_service import (
    WebchatSettingsService,
    clean_contact,
    clean_page_context,
    clean_widget_config,
    origin_allowed,
)
from app.modules.platform.models import Integration

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# --------------------------------------------------------------------- pure --


def test_widget_config_defaults_and_validation():
    cfg = clean_widget_config(None)
    assert cfg["color"] == "#0f766e" and cfg["prechat_enabled"] is True
    cfg = clean_widget_config(
        {
            "color": "#A1B2C3",
            "allowed_domains": [
                "https://Shop.Example.com/path",
                "*.example.com",
                "shop.example.com",
            ],
            "proactive_enabled": True,
            "proactive_text": "",
            "unknown_key": "dropped",
        }
    )
    assert cfg["color"] == "#a1b2c3"
    assert cfg["allowed_domains"] == ["shop.example.com", "*.example.com"]
    # Proactive without text is off, never a blank teaser.
    assert cfg["proactive_enabled"] is False
    assert "unknown_key" not in cfg
    with pytest.raises(ValidationError):
        clean_widget_config({"color": "red;evil"})
    with pytest.raises(ValidationError):
        clean_widget_config({"allowed_domains": ["not a domain"]})
    with pytest.raises(ValidationError):
        clean_widget_config({"proactive_delay_seconds": 1})


def test_origin_allowlist():
    assert origin_allowed([], "https://anything.example") is True
    assert origin_allowed(["shop.example.com"], "https://shop.example.com") is True
    assert origin_allowed(["shop.example.com"], "https://evil.example") is False
    assert origin_allowed(["shop.example.com"], None) is False
    assert origin_allowed(["*.example.com"], "https://a.example.com") is True
    assert origin_allowed(["*.example.com"], "https://example.com") is False
    assert origin_allowed(["*.example.com"], "https://badexample.com") is False


def test_visitor_media_allowlist_and_magic_bytes():
    spec = check_webchat_media(content_type="image/png", data=PNG, filename="x.png")
    assert spec.kind == "image" and spec.content_type == "image"
    with pytest.raises(ValidationError):
        check_webchat_media(content_type="image/svg+xml", data=b"<svg/>", filename="x.svg")
    with pytest.raises(ValidationError):
        # Declared PNG, actual HTML: the bytes decide.
        check_webchat_media(content_type="image/png", data=b"<html>hi</html>", filename="x.png")
    with pytest.raises(ValidationError):
        check_webchat_media(
            content_type="application/zip", data=b"PK\x03\x04xxxx", filename="x.zip"
        )


def test_contact_and_page_context_cleaning():
    assert clean_contact("0100 123 4567", "A@B.com") == ("0100 123 4567", "a@b.com")
    with pytest.raises(ValidationError):
        clean_contact("not-a-phone", None)
    ctx = clean_page_context(
        {
            "url": "https://shop.example/p/1",
            "title": "قميص",
            "utm": {"utm_source": "fb", "evil": "x"},
        }
    )
    assert ctx["url"].startswith("https://") and ctx["utm"] == {"utm_source": "fb"}
    assert clean_page_context({"url": "javascript:alert(1)"}) == {}


def test_assistant_knowledge_says_widget_exists():
    import json
    import pathlib

    data = json.loads(pathlib.Path("app/modules/ai/system_knowledge/knowledge.json").read_text())
    bodies = " ".join(c.get("body", "") for c in data["chunks"] if "webchat" in c.get("id", ""))
    assert "مش موجودة" not in bodies
    assert "كود التضمين" in bodies


# ----------------------------------------------------------------------- db --


async def _integration(db, tenant_id, public_key):
    db.add(
        Integration(
            tenant_id=tenant_id,
            provider="webchat",
            kind="channel",
            status="connected",
            config={"public_key": public_key},
            credentials={},
        )
    )
    await db.flush()


def _request(token: str | None = None) -> Request:
    headers = [(b"host", b"test")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers})


async def test_widget_settings_roundtrip_keeps_public_key(db, tenant_ctx):
    public_key = f"pk-{uuid.uuid4().hex[:12]}"
    await _integration(db, tenant_ctx.tenant_id, public_key)
    saved = await WebchatSettingsService.put(
        db,
        tenant_ctx.tenant_id,
        {
            "color": "#112233",
            "allowed_domains": ["shop.example.com"],
            "proactive_text": "hi",
            "proactive_enabled": True,
        },
    )
    assert saved["public_key"] == public_key
    assert saved["widget"]["color"] == "#112233"
    assert saved["widget"]["allowed_domains"] == ["shop.example.com"]
    again = await WebchatSettingsService.get(db, tenant_ctx.tenant_id)
    assert again["widget"]["proactive_enabled"] is True


async def test_prechat_identity_fills_blanks_only(db, tenant_ctx):
    public_key = f"pk-{uuid.uuid4().hex[:12]}"
    await _integration(db, tenant_ctx.tenant_id, public_key)
    session_key = uuid.uuid4().hex
    result = await webchat_inbound(
        public_key,
        WebchatInbound(
            body="عايز مقاس لارج",
            visitor_name="سارة",
            visitor_phone="01001234567",
            visitor_email="sara@example.com",
            page_context={"url": "https://shop.example/p/1", "utm": {"utm_source": "fb"}},
            page_origin="https://shop.example",
        ),
        _request(create_visitor_token(session_key, str(tenant_ctx.tenant_id), widget=public_key)),
        db,
    )
    assert result["accepted"] == 1
    row = (
        await db.execute(
            text(
                "SELECT c.name, c.phone, c.email FROM customers c "
                "JOIN customer_identities ci ON ci.customer_id = c.id "
                "WHERE ci.channel = 'webchat' AND ci.external_id = :s"
            ),
            {"s": session_key},
        )
    ).first()
    assert row == ("سارة", "01001234567", "sara@example.com")
    # A later prechat cannot rewrite the phone that is already there.
    await webchat_inbound(
        public_key,
        WebchatInbound(body="تاني", visitor_name="سارة", visitor_phone="01119998888"),
        _request(create_visitor_token(session_key, str(tenant_ctx.tenant_id), widget=public_key)),
        db,
    )
    phone = (
        await db.execute(
            text(
                "SELECT c.phone FROM customers c JOIN customer_identities ci "
                "ON ci.customer_id = c.id WHERE ci.external_id = :s"
            ),
            {"s": session_key},
        )
    ).scalar_one()
    assert phone == "01001234567"
    # Page context rode the first message payload.
    payload = (
        await db.execute(select(Message.payload).order_by(Message.created_at.asc()).limit(1))
    ).scalar_one()
    assert payload["raw"]["page_context"]["utm"] == {"utm_source": "fb"}


async def test_allowlist_and_honeypot_refuse(db, tenant_ctx):
    public_key = f"pk-{uuid.uuid4().hex[:12]}"
    await _integration(db, tenant_ctx.tenant_id, public_key)
    await WebchatSettingsService.put(
        db, tenant_ctx.tenant_id, {"allowed_domains": ["shop.example.com"]}
    )
    with pytest.raises(Exception) as exc:
        await webchat_inbound(
            public_key,
            WebchatInbound(body="hi", page_origin="https://evil.example"),
            _request(),
            db,
        )
    assert "not allowed" in str(exc.value)
    with pytest.raises(ValidationError):
        await webchat_inbound(
            public_key,
            WebchatInbound(body="spam", website="http://spam.example"),
            _request(),
            db,
        )


async def test_real_read_signals_and_csat(db, tenant_ctx):
    public_key = f"pk-{uuid.uuid4().hex[:12]}"
    await _integration(db, tenant_ctx.tenant_id, public_key)
    session_key = uuid.uuid4().hex
    token = create_visitor_token(session_key, str(tenant_ctx.tenant_id), widget=public_key)
    await webchat_inbound(public_key, WebchatInbound(body="سؤال"), _request(token), db)
    conversation = await ConversationService.find_webchat_conversation(
        db, tenant_ctx.tenant_id, session_key
    )
    assert conversation is not None
    # Staff reply starts as queued/sent — never read until the visitor reads.
    reply = await ConversationService.add_message(
        db,
        tenant_ctx.tenant_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="agent",
        body="أهلًا بيك",
    )
    reply.status = "sent"
    await db.flush()
    assert reply.status == "sent"
    out = await webchat_visitor_read(public_key, _request(token), db)
    assert out["read"] == 1
    await db.refresh(reply)
    assert reply.status == "read"
    # Staff opening the chat is the visitor's ✓✓ signal.
    inbound = (
        await db.execute(
            select(Message).where(
                Message.conversation_id == conversation.id, Message.direction == "inbound"
            )
        )
    ).scalar_one()
    assert inbound.status == "received"
    await ConversationService.mark_read(db, tenant_ctx.tenant_id, conversation.id)
    await db.refresh(inbound)
    assert inbound.status == "read"
    # CSAT records once per cycle.
    first = await webchat_visitor_csat(
        public_key, CsatRequest(rating=5, comment="ممتاز"), _request(token), db
    )
    second = await webchat_visitor_csat(public_key, CsatRequest(rating=1), _request(token), db)
    assert first["already_recorded"] is False
    assert second["already_recorded"] is True
    csat_rows = (
        (
            await db.execute(
                select(Message).where(
                    Message.conversation_id == conversation.id,
                    Message.payload["csat"].astext.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(csat_rows) == 1
    assert csat_rows[0].payload["csat"]["rating"] == 5
    assert "★★★★★" in csat_rows[0].body


async def test_blocked_visitor_cannot_send(db, tenant_ctx):
    public_key = f"pk-{uuid.uuid4().hex[:12]}"
    await _integration(db, tenant_ctx.tenant_id, public_key)
    session_key = uuid.uuid4().hex
    token = create_visitor_token(session_key, str(tenant_ctx.tenant_id), widget=public_key)
    await webchat_inbound(public_key, WebchatInbound(body="hi"), _request(token), db)
    await db.execute(
        text(
            "UPDATE customers SET is_blocked = true WHERE id IN "
            "(SELECT customer_id FROM customer_identities WHERE external_id = :s)"
        ),
        {"s": session_key},
    )
    await db.flush()
    assert await WebchatSettingsService.customer_blocked(db, tenant_ctx.tenant_id, session_key)
    with pytest.raises(Exception) as exc:
        await webchat_inbound(public_key, WebchatInbound(body="again"), _request(token), db)
    assert "blocked" in str(exc.value)
    # Ingest itself stays untouched for other channels.
    assert webchat_adapter.parse_inbound({"session_key": "x", "body": "y"})
    assert IngestService is not None
    assert Conversation is not None


async def test_webchat_upload_body_limit_and_config_robustness():
    # The 1 MiB default body cap refused every real visitor photo while the
    # widget advertised 10-25 MB; the upload route carries its own ceiling.
    from app.core.middleware import (
        MAX_BODY_BYTES,
        MAX_WEBCHAT_UPLOAD_BYTES,
        BodySizeLimitMiddleware,
    )
    from app.modules.conversations.webchat_media import ABSOLUTE_MAX_BYTES

    assert MAX_WEBCHAT_UPLOAD_BYTES >= ABSOLUTE_MAX_BYTES

    async def _app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def _status(path, size):
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b"x" * size, "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [(b"content-length", str(size).encode())],
        }
        await BodySizeLimitMiddleware(_app)(scope, receive, send)
        return next(m["status"] for m in sent if m["type"] == "http.response.start")

    assert await _status("/api/v1/webchat/pk1/uploads", 5 * 1024 * 1024) == 200
    assert await _status("/api/v1/webchat/pk1/uploads", MAX_WEBCHAT_UPLOAD_BYTES + 1) == 413
    assert await _status("/api/v1/webchat/pk1/messages", MAX_BODY_BYTES + 1) == 413

    with pytest.raises(ValidationError):
        clean_widget_config({"allowed_domains": "shop.example.com"})
    with pytest.raises(ValidationError):
        clean_widget_config({"proactive_delay_seconds": True})


async def test_upload_cap_per_session():
    from app.modules.conversations.webchat_service import MAX_UPLOADS_PER_HOUR, allow_upload

    key = f"pk-{uuid.uuid4().hex[:8]}"
    session_key = uuid.uuid4().hex
    for _ in range(MAX_UPLOADS_PER_HOUR):
        assert await allow_upload(key, session_key) is True
    assert await allow_upload(key, session_key) is False
    # Another visitor is unaffected.
    assert await allow_upload(key, uuid.uuid4().hex) is True
