"""Instagram API gaps, batch 2: history sync, messaging_optins, standby, insights gate.

Everything here runs against a fake Graph (httpx.MockTransport) — no live Meta account is
involved, and nothing in this file proves Meta accepts these calls, only that FIHRIST makes
the documented ones and handles the documented shapes.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.modules.conversations.gateway.ingest import IngestService
from app.modules.conversations.gateway.instagram import InstagramAdapter
from app.modules.conversations.gateway.instagram_backfill import InstagramBackfill
from app.modules.conversations.instagram_insights import insights_permission_state
from app.modules.conversations.messenger_backfill_service import MessengerBackfillService
from app.modules.conversations.routers.webhooks import webhook_fields
from app.modules.conversations.service import ConversationService
from app.modules.customers import instagram_login
from app.modules.customers.meta_channel_diagnostics import DASHBOARD_FIELDS
from app.modules.customers.service import CustomerService

IG = "17841400000000001"
PAGE = "111222333"
CUSTOMER = "99887766"
TENANT = uuid.uuid4()


def _graph(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _history_handler(seen: list[str]):
    """One thread, 25 message stubs, details for whichever ids are asked."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        assert request.headers.get("authorization") == "Bearer tok"
        if "/conversations" in url:
            assert "platform=instagram" in url
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "t_ig1",
                            "updated_time": "2026-12-20T10:00:00+0000",
                            "participants": {
                                "data": [
                                    {"id": IG, "username": "shop"},
                                    {"id": CUSTOMER, "username": "mona"},
                                ]
                            },
                        }
                    ]
                },
            )
        if "/t_ig1" in url:
            assert "fields=messages" in url
            return httpx.Response(
                200,
                json={
                    "messages": {
                        "data": [
                            {"id": f"m_{i}", "created_time": f"2026-12-{i + 1:02d}T10:00:00+0000"}
                            for i in range(25)
                        ]
                    }
                },
            )
        mid = url.split("?")[0].rstrip("/").split("/")[-1]
        assert mid.startswith("m_"), url
        return httpx.Response(
            200,
            json={
                "id": mid,
                "created_time": "2026-12-20T10:00:00+0000",
                "from": {"id": CUSTOMER, "username": "mona"},
                "to": {"data": [{"id": IG, "username": "shop"}]},
                "message": f"رسالة {mid}",
            },
        )

    return handler


@pytest.mark.asyncio
async def test_instagram_login_history_walks_the_instagram_host_and_caps_details_at_20():
    seen: list[str] = []
    async with _graph(_history_handler(seen)) as http:
        result = await InstagramBackfill().walk(http, account_id=IG, token="tok", login="instagram")
    assert result.stopped == "exhausted"
    assert result.conversation_ids == ["t_ig1"]
    # Meta returns details for only the 20 most recent messages: never ask for more,
    # and the ones asked are the newest (m_24..m_5), not the first stubs listed.
    detail_ids = {m["id"] for m in result.messages}
    assert detail_ids == {f"m_{i}" for i in range(5, 25)}
    assert all(url.startswith("https://graph.instagram.com/") for url in seen)
    assert f"/{IG}/conversations" in seen[0]


@pytest.mark.asyncio
async def test_facebook_login_history_lists_off_the_page_on_the_facebook_host():
    seen: list[str] = []
    async with _graph(_history_handler(seen)) as http:
        result = await InstagramBackfill().walk(
            http, account_id=IG, token="tok", login=None, page_id=PAGE
        )
    assert result.stopped == "exhausted"
    assert all(url.startswith("https://graph.facebook.com/") for url in seen)
    assert f"/{PAGE}/conversations" in seen[0]


@pytest.mark.asyncio
async def test_facebook_login_without_a_page_id_reports_instead_of_guessing():
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("no Graph call may be guessed without a page id")

    async with _graph(handler) as http:
        result = await InstagramBackfill().walk(http, account_id=IG, token="tok")
    assert result.stopped == "error"
    assert "page id" in (result.error or "")


class _Result:
    def __init__(self, value=None) -> None:
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    """The writer's only read is the dedupe lookup; its bound params carry the mid."""

    def __init__(self, existing: set[str] | None = None) -> None:
        self.existing = existing or set()

    async def execute(self, stmt):
        params = stmt.compile().params
        mid = next((v for v in params.values() if isinstance(v, str) and v.startswith("m_")), None)
        return _Result(uuid.uuid4() if mid in self.existing else None)


@pytest.mark.asyncio
async def test_history_persist_dedupes_against_webhooks_and_keeps_unread(monkeypatch):
    seen: list[str] = []
    async with _graph(_history_handler(seen)) as http:
        walk = await InstagramBackfill().walk(http, account_id=IG, token="tok", login="instagram")

    sent: list[dict] = []
    conversation = SimpleNamespace(
        id=uuid.uuid4(), unread_count=3, last_customer_message_at=None, last_message_at=None
    )

    async def get_customer(session_, tenant_id, *, channel, external_id, name):
        assert channel == "instagram" and external_id == CUSTOMER and name == "mona"
        return SimpleNamespace(id=uuid.uuid4())

    async def get_conversation(session_, tenant_id, *, customer_id, channel):
        assert channel == "instagram"
        return conversation

    async def add_message(session_, tenant_id, **kwargs):
        sent.append(kwargs)
        conversation.unread_count += 1  # what the real add_message does for inbound
        return SimpleNamespace(id=uuid.uuid4())

    monkeypatch.setattr(CustomerService, "get_or_create_by_identity", get_customer)
    monkeypatch.setattr(ConversationService, "get_or_create", get_conversation)
    monkeypatch.setattr(ConversationService, "add_message", add_message)

    # m_24 already arrived by webhook: stored once, counted as a duplicate, never twice.
    summary = await MessengerBackfillService.persist(
        _Session(existing={"m_24"}),
        TENANT,
        page_id=IG,
        result=walk,
        channel="instagram",
        max_messages_per_conversation=20,
    )
    assert summary["duplicates"] == 1
    assert summary["messages_stored"] == 19
    assert all(m["provider_metadata"] == {"backfilled": True} for m in sent)
    assert all(m["payload"]["source"] == "instagram_backfill" for m in sent)
    # Instagram's list carries no unread_count: the live count is restored, not wiped
    # and not inflated by history.
    assert conversation.unread_count == 3


# ------------------------------------------------------------------- standby --


def _standby_payload() -> dict:
    return {
        "object": "instagram",
        "entry": [
            {
                "id": IG,
                "standby": [
                    {
                        "sender": {"id": CUSTOMER},
                        "recipient": {"id": IG},
                        "timestamp": 1766000000000,
                        "message": {"mid": "m_standby", "text": "أهلاً"},
                    }
                ],
            }
        ],
    }


def test_standby_messages_are_parsed_and_marked():
    messages = InstagramAdapter().parse_inbound(_standby_payload())
    assert [m.body for m in messages] == ["أهلاً"]
    assert messages[0].raw["_ig"]["standby"] is True
    assert webhook_fields(_standby_payload()) == ["standby"]


@pytest.mark.asyncio
async def test_standby_is_stored_without_waking_the_agent(monkeypatch):
    """No message.received outbox event and no auto-reply: another app owns the thread."""
    from app.modules.conversations.gateway import ingest as ingest_module

    message = InstagramAdapter().parse_inbound(_standby_payload())[0]
    conversation = SimpleNamespace(id=uuid.uuid4(), channel="instagram")
    customer = SimpleNamespace(id=uuid.uuid4(), name="mona")
    created = SimpleNamespace(id=uuid.uuid4(), media_url=None)
    added: list[dict] = []

    async def already_processed(session, scope, mid):
        return False

    async def get_customer(session, tenant_id, *, channel, external_id, name, identity_extra=None):
        return customer

    async def get_conversation(session, tenant_id, *, customer_id, channel):
        return conversation

    async def add_message(session, tenant_id, **kwargs):
        added.append(kwargs)
        return created

    async def mark_processed(session, scope, mid, payload):
        return None

    class _Session2:
        async def execute(self, *a, **k):
            return _Result(None)

        def add(self, row):
            pass

        def begin_nested(self):
            class _Ctx:
                async def __aenter__(self):
                    return None

                async def __aexit__(self, *exc):
                    return False

            return _Ctx()

    monkeypatch.setattr(IngestService, "already_processed", already_processed)
    monkeypatch.setattr(IngestService, "mark_processed", mark_processed)
    monkeypatch.setattr(IngestService, "_enrich_profile_soon", staticmethod(lambda *a: None))
    monkeypatch.setattr(CustomerService, "get_or_create_by_identity", get_customer)
    monkeypatch.setattr(ConversationService, "get_or_create", get_conversation)
    monkeypatch.setattr(ConversationService, "add_message", add_message)

    outbox: list = []

    async def fake_outbox(*a, **k):
        outbox.append(k)

    monkeypatch.setattr(ingest_module, "add_outbox_event", fake_outbox, raising=False)

    result = await IngestService.ingest(
        _Session2(), tenant_id=TENANT, message=message, idempotency_scope="webhook:instagram"
    )
    assert result == conversation.id
    assert added[0]["provider_metadata"]["standby"] is True
    assert outbox == []  # the AI hook is never fed a standby message


# -------------------------------------------------------------------- optins --


def _optin_payload() -> dict:
    return {
        "object": "instagram",
        "entry": [
            {
                "id": IG,
                "messaging": [
                    {
                        "sender": {"id": CUSTOMER},
                        "recipient": {"id": IG},
                        "timestamp": 1766000000000,
                        "optin": {
                            "ref": "welcome",
                            "type": "recurring_notifications",
                            "title": "عروض",
                            "notification_messages_token": "SECRET-TOKEN",
                            "token_expiry_timestamp": 1796000000,
                        },
                    }
                ],
            }
        ],
    }


def test_optins_are_parsed_without_the_token():
    optins = InstagramAdapter().parse_optins(_optin_payload())
    assert len(optins) == 1
    assert optins[0]["customer_ref"] == CUSTOMER
    assert optins[0]["has_notification_token"] is True
    assert "SECRET-TOKEN" not in str(optins)  # a credential is not evidence
    assert webhook_fields(_optin_payload()) == ["messaging_optins"]


@pytest.mark.asyncio
async def test_optin_records_service_consent_never_marketing(monkeypatch):
    from app.core import consent as consent_module

    recorded: list[dict] = []

    async def get_customer(session, tenant_id, *, channel, external_id, name):
        return SimpleNamespace(id=uuid.uuid4())

    async def fake_record(session, tenant_id, *, customer_id, channel, proof):
        recorded.append({"channel": channel, "proof": proof})
        return "granted"

    monkeypatch.setattr(CustomerService, "get_or_create_by_identity", get_customer)
    monkeypatch.setattr(consent_module, "record_meta_messaging_optin", fake_record)

    optins = InstagramAdapter().parse_optins(_optin_payload())
    count = await IngestService.apply_optins(None, TENANT, "instagram", optins)
    assert count == 1
    assert recorded[0]["channel"] == "instagram"
    assert "SECRET-TOKEN" not in str(recorded)


# -------------------------------------------------------------- subscriptions --


def test_optins_and_standby_are_subscribed_on_both_surfaces():
    fields = set(instagram_login.INSTAGRAM_WEBHOOK_FIELDS.split(","))
    assert {"messaging_optins", "standby"} <= fields
    assert {"messaging_optins", "standby"} <= set(DASHBOARD_FIELDS["instagram"])


def test_story_insights_subscribes_only_with_the_insights_permission(monkeypatch):
    from app.core import config as config_module

    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(meta_instagram_insights_enabled=False),
    )
    assert "story_insights" not in instagram_login.instagram_webhook_fields()
    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(meta_instagram_insights_enabled=True),
    )
    assert "story_insights" in instagram_login.instagram_webhook_fields()


# ------------------------------------------------------------------- insights --


def test_insights_gate_is_honest_when_the_scope_was_never_granted(monkeypatch):
    from app.core import config as config_module

    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(meta_instagram_insights_enabled=False),
    )
    # Measured grant without insights: needs_permission, no Graph call spent.
    state = insights_permission_state(
        {"_connection": {"granted_scopes": ["instagram_basic", "instagram_manage_messages"]}}
    )
    assert state["state"] == "needs_permission" and state["reason"]
    # Unmeasured (Instagram Login) with the flag off: the dialog never asked.
    assert insights_permission_state({})["state"] == "needs_permission"
    # A grant that DID include insights keeps working even with the flag off.
    granted = {"_connection": {"granted_scopes": ["instagram_manage_insights"]}}
    assert insights_permission_state(granted)["state"] == "available"


def test_insights_scope_is_requested_in_both_dialogs_when_enabled(monkeypatch):
    from app.core import config as config_module
    from app.modules.customers import meta_oauth

    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(meta_instagram_insights_enabled=True),
    )
    assert "instagram_business_manage_insights" in instagram_login.instagram_login_scopes()
    assert "instagram_manage_insights" in meta_oauth._instagram_scopes()
    # Unmeasured scopes + flag on: the dialog asked, so reading is attempted.
    assert insights_permission_state({})["state"] == "available"

    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(meta_instagram_insights_enabled=False),
    )
    assert "insights" not in instagram_login.instagram_login_scopes()
    assert "insights" not in meta_oauth._instagram_scopes()
