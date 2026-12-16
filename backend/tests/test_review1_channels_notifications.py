"""Review Team 1 (channels/agent/notifications) — failing-first regressions.

1. The live bell: ``NotificationService.create`` staged an outbox event only
   when email/push routing fired. With the shipped defaults (email master
   off, person push off) nothing reached ``notification.events``, so the
   SSE bell + sound waited for the 60s quiet poll. The in-app row must
   announce itself regardless of the external gates.
2. Aggregation bump: a second message in the same conversation bumped the
   unread row silently — no event, so no live toast/sound.
3. SSE payload leak: the realtime gateway forwarded notification payloads
   (recipient email, subject, body) to every tenant member subscribed to
   ``notification.events``. Frames must be user-scoped and trigger-only.
4. TTS: the general client posted ``{gateway}/audio/speech``, a path the
   Vercel AI Gateway never served; the v4 ``speech-model`` endpoint is the
   real one. An explicit OpenAI-shaped vendor keeps the old shape.
5. Automation: replaying ``execute_for_event`` staged duplicate executions,
   a notify step could ring a non-member, unknown step actions were only
   refused at run time, and a workflow could trigger on the very events
   its own steps emit (loop).
"""

from __future__ import annotations

import base64
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.core.model_registry  # noqa: F401  (complete FK metadata, as in prod)
from app.core.errors import ValidationError
from app.modules.automation.service import WorkflowService
from app.modules.notifications.service import NotificationService


async def _outbox(db: AsyncSession, tenant_id: uuid.UUID) -> list[dict]:
    rows = (
        await db.execute(
            text(
                "SELECT payload FROM outbox_events "
                "WHERE meta->>'tenant_id' = :tid AND stream = 'notification.events' "
                "ORDER BY created_at"
            ),
            {"tid": str(tenant_id)},
        )
    ).scalars()
    return list(rows)


# ------------------------------------------------------------- live bell --


async def test_create_announces_in_app_row_even_with_external_gates_closed(
    db: AsyncSession, tenant_ctx
) -> None:
    """Defaults: email master off, person push off — the bell must still ring live."""
    row = await NotificationService.create(
        db,
        tenant_ctx.tenant.id,
        tenant_ctx.user.id,
        kind="order_received",
        title="طلب جديد",
        body="طلب جديد بمبلغ 450.00 ج.م",
    )
    events = await _outbox(db, tenant_ctx.tenant.id)
    created = [e for e in events if e.get("event_type") == "notification.created"]
    assert len(created) == 1, events
    assert created[0]["notification_id"] == str(row.id)
    assert created[0]["user_id"] == str(tenant_ctx.user.id)
    # Trigger-only: no body/email rides the stream.
    assert "body" not in created[0] and "to" not in created[0]


async def test_dedup_replay_does_not_reannounce(db: AsyncSession, tenant_ctx) -> None:
    kwargs = dict(kind="health", body="x", dedup_key="monitor:abc:2026-12-08")
    await NotificationService.create(db, tenant_ctx.tenant.id, tenant_ctx.user.id, **kwargs)
    await NotificationService.create(db, tenant_ctx.tenant.id, tenant_ctx.user.id, **kwargs)
    events = await _outbox(db, tenant_ctx.tenant.id)
    assert [e["event_type"] for e in events].count("notification.created") == 1


async def test_new_message_bump_announces_update(db: AsyncSession, tenant_ctx) -> None:
    conversation_id = uuid.uuid4()
    for preview in ("أول رسالة", "رسالة تانية"):
        await NotificationService.notify_new_message(
            db,
            tenant_ctx.tenant.id,
            conversation_id=conversation_id,
            channel="whatsapp",
            customer_name="سارة",
            preview=preview,
        )
    types = [e["event_type"] for e in await _outbox(db, tenant_ctx.tenant.id)]
    assert types.count("notification.created") == 1, types
    assert types.count("notification.updated") == 1, types


async def test_route_external_db_failure_does_not_poison_caller_transaction(
    db: AsyncSession, tenant_ctx, monkeypatch
) -> None:
    """Best-effort means best-effort: a DB error while routing must roll back
    to a savepoint, not abort the checkout/ingest transaction around it."""

    async def boom(*args, **kwargs):
        await db.execute(text("SELECT * FROM table_that_does_not_exist_r1"))

    monkeypatch.setattr(NotificationService, "_send_email", staticmethod(boom))
    monkeypatch.setattr(NotificationService, "_send_push", staticmethod(boom))
    # Force both gates open so routing actually runs.
    from app.modules.notifications.service import NotificationPreferencesService
    from app.modules.settings.registry import Scope
    from app.modules.settings.service import SettingsService

    svc = SettingsService(db, tenant_ctx.tenant.id)
    await svc.set("notifications.email_enabled", True, scope=Scope.TENANT)
    await NotificationPreferencesService.update(
        db, tenant_ctx.tenant.id, tenant_ctx.user.id, email_enabled=True
    )
    row = await NotificationService.create(
        db, tenant_ctx.tenant.id, tenant_ctx.user.id, kind="order_received", body="x"
    )
    assert row.id is not None
    # The caller's transaction is still usable after the routing failure.
    assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
    types = [e["event_type"] for e in await _outbox(db, tenant_ctx.tenant.id)]
    assert "notification.created" in types


# ------------------------------------------------------------- SSE frames --


def test_notification_frame_is_user_scoped_and_trigger_only() -> None:
    from app.modules.realtime.router import _frame_payload_for

    owner = str(uuid.uuid4())
    payload = {
        "event_type": "notification.email",
        "to": "owner@shop.example",
        "subject": "طلب جديد",
        "body": "سارة طلبت بمبلغ 450 ج.م",
        "user_id": owner,
        "notification_id": "n-1",
        "kind": "order_received",
    }
    # Another tenant member never sees it.
    assert _frame_payload_for("notification.events", payload, str(uuid.uuid4())) is None
    # The owner sees a trigger, never the body or their email address.
    frame = _frame_payload_for("notification.events", payload, owner)
    assert frame == {"notification_id": "n-1", "kind": "order_received"}
    # A frame with no user claim fails closed.
    assert _frame_payload_for("notification.events", {"body": "x"}, owner) is None
    # Other streams are trigger-only too: ids + event type, never bodies.
    assert _frame_payload_for("message.events", payload, owner) == {
        "event_type": "notification.email"
    }


def test_sse_stream_allowlist() -> None:
    from app.modules.realtime.router import _selected_streams

    assert _selected_streams(None)
    assert _selected_streams(["notification.events"]) == ["notification.events"]
    # Internal worker streams are not a client subscription.
    with pytest.raises(ValidationError):
        _selected_streams(["webhook.events"])
    with pytest.raises(ValidationError):
        _selected_streams(["settings.events", "notification.events"])


# ------------------------------------------------------------------- TTS --


class _FakeResponse:
    def __init__(self, *, json_body=None, content=b"", status_code=200):
        self._json = json_body
        self.content = content
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _capture_httpx(monkeypatch, response):
    captured = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return response

    monkeypatch.setattr("httpx.AsyncClient", FakeClient)
    return captured


async def test_tts_via_gateway_uses_v4_speech_model(monkeypatch) -> None:
    from app.modules.conversations.voice import OpenAITTSProvider

    pcm = b"\x01\x00" * 100
    captured = _capture_httpx(
        monkeypatch,
        _FakeResponse(json_body={"audio": base64.b64encode(pcm).decode()}),
    )
    provider = OpenAITTSProvider(
        api_key="test-key", base_url="https://ai-gateway.vercel.sh/v1", model="openai/tts-1"
    )
    audio, mime = await provider.synthesize(text="أهلاً بيك", voice="alloy")
    assert captured["url"] == "https://ai-gateway.vercel.sh/v4/ai/speech-model"
    assert captured["headers"]["ai-model-id"] == "openai/tts-1"
    assert captured["json"]["text"] == "أهلاً بيك"
    assert mime == "audio/wav"
    assert audio[:4] == b"RIFF" and audio[44:] == pcm


async def test_tts_explicit_vendor_keeps_openai_shape(monkeypatch) -> None:
    from app.modules.conversations.voice import OpenAITTSProvider

    captured = _capture_httpx(monkeypatch, _FakeResponse(content=b"mp3-bytes"))
    provider = OpenAITTSProvider(
        api_key="test-key", base_url="https://tts.example/v1", model="tts-1"
    )
    audio, mime = await provider.synthesize(text="hello", voice="alloy")
    assert captured["url"] == "https://tts.example/v1/audio/speech"
    assert captured["json"] == {"model": "tts-1", "input": "hello", "voice": "alloy"}
    assert (audio, mime) == (b"mp3-bytes", "audio/mpeg")


# -------------------------------------------------------------- automation --


async def test_execute_for_event_replay_stages_no_duplicates(db: AsyncSession, tenant_ctx) -> None:
    workflow = await WorkflowService.create(
        db,
        tenant_ctx.tenant.id,
        name="تنبيه الطلبات",
        trigger_event="order.created",
        definition={"steps": [{"action": "notify", "message": "طلب جديد"}]},
    )
    await WorkflowService.set_status(db, tenant_ctx.tenant.id, workflow.id, "active")
    event_id = uuid.uuid4()
    first = await WorkflowService.execute_for_event(
        db, tenant_ctx.tenant.id, event_type="order.created", event_id=event_id, context={}
    )
    second = await WorkflowService.execute_for_event(
        db, tenant_ctx.tenant.id, event_type="order.created", event_id=event_id, context={}
    )
    assert len(first) == 1
    assert [e.id for e in second] == [first[0].id]


async def test_workflow_cannot_trigger_on_its_own_output_events(
    db: AsyncSession, tenant_ctx
) -> None:
    for trigger in ("notification.created", "notification.email", "webhook.deliver"):
        with pytest.raises(ValidationError):
            await WorkflowService.create(
                db,
                tenant_ctx.tenant.id,
                name="حلقة",
                trigger_event=trigger,
                definition={"steps": [{"action": "notify", "message": "x"}]},
            )


async def test_unknown_step_action_refused_at_write_time(db: AsyncSession, tenant_ctx) -> None:
    with pytest.raises(ValidationError):
        await WorkflowService.create(
            db,
            tenant_ctx.tenant.id,
            name="خطوة غلط",
            trigger_event="order.created",
            definition={"steps": [{"action": "delete_everything"}]},
        )


async def test_notify_step_refuses_non_member_recipient(db: AsyncSession, tenant_ctx) -> None:
    workflow = await WorkflowService.create(
        db,
        tenant_ctx.tenant.id,
        name="تنبيه لغريب",
        trigger_event="order.created",
        definition={"steps": [{"action": "notify", "message": "x", "user_id": str(uuid.uuid4())}]},
    )
    await WorkflowService.set_status(db, tenant_ctx.tenant.id, workflow.id, "active")
    executions = await WorkflowService.execute_for_event(
        db,
        tenant_ctx.tenant.id,
        event_type="order.created",
        event_id=uuid.uuid4(),
        context={},
    )
    done = await WorkflowService.run_execution(db, tenant_ctx.tenant.id, executions[0].id)
    assert done.status == "failed"
    assert "not a member" in (done.error or "")


async def test_delivery_failed_bell_arabic_has_no_raw_status_code(
    db: AsyncSession, tenant_ctx
) -> None:
    from types import SimpleNamespace

    from sqlalchemy import select

    from app.modules.platform.models import Notification
    from app.workers.message_worker import MessageWorker

    message = SimpleNamespace(id=uuid.uuid4(), conversation_id=uuid.uuid4())
    worker = MessageWorker.__new__(MessageWorker)
    await worker._notify_delivery_failed(
        db, tenant_ctx.tenant.id, message=message, status="unknown", error="timeout"
    )
    bell = (
        await db.execute(
            select(Notification).where(
                Notification.tenant_id == tenant_ctx.tenant.id,
                Notification.kind == "delivery_failed",
            )
        )
    ).scalar_one()
    assert "unknown" not in (bell.body_ar or "")
    assert "مش متأكدين" in (bell.body_ar or "")
