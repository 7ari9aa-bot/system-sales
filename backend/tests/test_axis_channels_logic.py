"""Axis channels logic details: dedupe identity, opt-in/out, automation wiring.

Each test pins a defect found by comparing our channel logic with the big
platforms' published rules (Meta windows/templates/opt-out, Stripe/Shopify
webhook dedupe+retry, Zapier loop guards).
"""

from __future__ import annotations

import uuid

import pytest

from app.core.consent import consent_signal
from app.modules.conversations.gateway.telegram import telegram_adapter
from app.modules.conversations.gateway.webchat import webchat_adapter


def _telegram(chat_id: int, message_id: int = 5) -> object:
    return telegram_adapter.parse_inbound(
        {
            "message": {
                "message_id": message_id,
                "chat": {"id": chat_id},
                "from": {"first_name": "عميل"},
                "text": "مرحبا",
            }
        }
    )[0]


def test_telegram_message_ids_are_namespaced_per_chat() -> None:
    """Telegram message_id is sequential PER CHAT. Two customers both send
    message 5; tenant-wide dedupe on the bare id dropped the second one."""
    first, second = _telegram(111), _telegram(222)
    assert first.channel_message_id == "111:5"
    assert second.channel_message_id == "222:5"
    assert first.channel_message_id != second.channel_message_id


def test_telegram_reply_target_uses_the_same_namespace() -> None:
    message = telegram_adapter.parse_inbound(
        {
            "message": {
                "message_id": 9,
                "chat": {"id": 111},
                "from": {"first_name": "عميل"},
                "text": "تمام",
                "reply_to_message": {"message_id": 5},
            }
        }
    )[0]
    assert message.reply_to_message_id == "111:5"


def test_webchat_client_ids_are_namespaced_per_visitor() -> None:
    """client_message_id is chosen by one visitor's widget; two visitors can
    pick the same value and must not dedupe each other away."""
    one = webchat_adapter.parse_inbound(
        {"session_key": "s1", "body": "hi", "client_message_id": "1"}
    )[0]
    two = webchat_adapter.parse_inbound(
        {"session_key": "s2", "body": "hi", "client_message_id": "1"}
    )[0]
    assert one.channel_message_id == "s1:1"
    assert two.channel_message_id == "s2:1"
    bare = webchat_adapter.parse_inbound({"session_key": "s1", "body": "hi"})[0]
    assert bare.channel_message_id is None


@pytest.mark.parametrize(
    "body",
    [
        "STOP",
        " stop ",
        "Unsubscribe.",
        "إلغاء الاشتراك",
        "الغاء الاشتراك!",
        "وقف الرسائل",
        "متبعتش",
    ],
)
def test_whole_message_opt_out_is_a_consent_signal(body: str) -> None:
    assert consent_signal(body) == "revoked"


@pytest.mark.parametrize("body", ["START", "اشترك", "تفعيل الاشتراك"])
def test_whole_message_opt_in_is_a_consent_signal(body: str) -> None:
    assert consent_signal(body) == "granted"


@pytest.mark.parametrize(
    "body",
    [
        "وقف الطلب لو سمحت",
        "لا ترسل قبل الجمعة",
        "عايز ألغي الاشتراك في الباقة دي بس",
        "stop the order please",
        "",
        None,
        "مرحبا، عندي استفسار عن مقاس",
    ],
)
def test_a_sentence_containing_stop_words_is_not_a_signal(body: str | None) -> None:
    """Only the whole message counts — a customer talking about an order
    must not silently lose (or gain) marketing consent."""
    assert consent_signal(body) is None


def test_automation_worker_is_registered_and_consumes_the_fanout_stream() -> None:
    """execute_for_event had no caller: automation never fired on events."""
    from app.core.events.outbox import AUTOMATION_STREAM
    from app.workers.automation_worker import AutomationWorker
    from app.workers.run import POOLS

    assert POOLS["automation"] is AutomationWorker
    assert AutomationWorker.stream == AUTOMATION_STREAM


async def test_automation_worker_ignores_its_own_output_events() -> None:
    """Loop guard at the consumer: notification./webhook./workflow. events
    (what automation steps emit) never re-enter the engine."""
    from app.core.events.bus import Event
    from app.workers.automation_worker import AutomationWorker

    worker = AutomationWorker.__new__(AutomationWorker)
    for event_type in ("notification.created", "webhook.deliver", "workflow.step"):
        event = Event(
            id=str(uuid.uuid4()),
            stream="automation.events",
            payload={"event_type": event_type},
            meta={
                "type": event_type,
                "tenant_id": str(uuid.uuid4()),
                "aggregate_type": "x",
                "aggregate_id": str(uuid.uuid4()),
                "occurred_at": "2026-12-09T00:00:00Z",
            },
        )
        # Returns without touching the database (no session is opened).
        await worker.handle(event)
