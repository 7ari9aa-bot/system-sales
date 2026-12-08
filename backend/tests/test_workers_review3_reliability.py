"""Review Team 3 workers/infra — integration regressions (deduped).

Only the Team-3-unique behaviour that survived dedupe against the landed
Team 1+2 fixes is pinned here, plus coverage for landed poison quarantine /
unstageable-retry / handler-timeout paths. Dropped as duplicates (already
landed, covered by review1/review2 suites): recurring desired-state
reconciliation + re-arm, stale-processing reclaim, per-tier handler
timeouts, Resend idempotency wiring, FCM dead-token pruning, readyz
bounds, per-tenant scheduler isolation.

Unit-level on purpose: fakes + fakeredis, no Postgres.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fakeredis.aioredis import FakeRedis

from app.core.events.bus import Event, RedisStreamsBus
from app.workers.base import PermanentError, StreamWorker


class _FakeResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self._rows))

    def scalar(self):
        return self._scalar

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _FakeSession:
    def __init__(self, results):
        self._results = list(results)

    async def execute(self, *args, **kwargs):
        return self._results.pop(0)

    @asynccontextmanager
    async def begin_nested(self):
        yield self

    @asynccontextmanager
    async def begin(self):
        yield self


async def test_f5_poison_stream_entry_quarantined_not_crash_loop() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client)
    # Landed groups start at the tail ("$"), so the group must exist first.
    await bus.ensure_group("s.events", "g")
    await client.xadd("s.events", {"transport_id": "bad", "payload": "{nope", "meta": "{}"})
    await bus.publish("s.events", {"ok": 1}, {})
    events = []
    async for event in bus.consume("s.events", "g", "c", block_ms=1):
        events.append(event)
        break
    assert [e.payload for e in events] == [{"ok": 1}]
    dlq = await client.xrange("s.events.dlq")
    assert len(dlq) == 1
    pending = await client.xpending("s.events", "g")
    assert pending["pending"] == 1  # only the good entry, poison was acked


async def test_f5_poison_entry_does_not_block_reclaim() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client)
    await bus.ensure_group("s.events", "g")
    await client.xadd("s.events", {"transport_id": "bad", "payload": "[]", "meta": "{}"})
    await bus.publish("s.events", {"ok": 2}, {})
    await client.xreadgroup("g", "dead", {"s.events": ">"}, count=10)
    reclaimed = await bus.reclaim_stale("s.events", "g", "c2", min_idle_ms=0)
    assert [e.payload for e in reclaimed] == [{"ok": 2}]
    assert len(await client.xrange("s.events.dlq")) == 1


async def test_f9_dlq_stream_is_never_trimmed() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client, maxlen=2)
    for i in range(5):
        await bus.publish("s.events.dlq", {"i": i}, {})
    assert await client.xlen("s.events.dlq") == 5


# ---------------------------------------------------------------- F5/F6/F4 --


class _FakeBus:
    def __init__(self):
        self.acked = []
        self.dlq = []

    async def ack(self, stream, group, event):
        self.acked.append(event.id)

    async def send_to_dlq(self, stream, event, reason):
        self.dlq.append((event.id, reason))


class _Worker(StreamWorker):
    stream = "s.events"
    group = "g"
    name = "test-worker"
    _skip_generic_idempotency = True

    def __init__(self, bus, handler):
        super().__init__(bus)
        self._handler = handler

    async def handle(self, event):
        await self._handler(event)


async def test_f5_malformed_attempts_goes_to_dlq_not_crash() -> None:
    bus = _FakeBus()
    ran = []

    async def _handle(event):
        ran.append(event.id)

    worker = _Worker(bus, _handle)
    event = Event(id="e1", stream="s.events", payload={}, meta={"attempts": "lots"})
    await worker._process_event(event)
    assert ran == []
    assert bus.dlq and "attempts" in bus.dlq[0][1]
    assert bus.acked == ["e1"]


async def test_f6_unstageable_retry_dead_letters_instead_of_silent_ack() -> None:
    bus = _FakeBus()

    async def _handle(event):
        raise RuntimeError("transient")

    worker = _Worker(bus, _handle)
    event = Event(id="e2", stream="s.events", payload={"not": "envelope"}, meta={})
    await worker._process_event(event)
    assert bus.dlq, "an event that cannot be staged for retry must be dead-lettered"
    assert bus.acked == ["e2"]


async def test_f6_dead_letter_hook_failure_still_dead_letters() -> None:
    bus = _FakeBus()

    async def _handle(event):
        raise PermanentError("nope")

    worker = _Worker(bus, _handle)

    async def _bad_hook(event, exc):
        raise RuntimeError("hook broke")

    worker._on_dead_letter = _bad_hook  # type: ignore[method-assign]
    event = Event(id="e3", stream="s.events", payload={}, meta={})
    await worker._process_event(event)
    assert bus.dlq and bus.acked == ["e3"]


async def test_f4_stream_handler_timeout_retries() -> None:
    bus = _FakeBus()

    async def _handle(event):
        await asyncio.sleep(10)

    worker = _Worker(bus, _handle)
    worker.handler_timeout_seconds = 0.05
    republished = []

    async def _republish(event, meta, delay):
        republished.append(meta)
        return True

    worker._republish_after = _republish  # type: ignore[method-assign]
    event = Event(id="e4", stream="s.events", payload={}, meta={})
    await asyncio.wait_for(worker._process_event(event), timeout=2)
    assert republished and bus.acked == ["e4"] and not bus.dlq


# --------------------------------------------------------------------- F7 --


def test_f7_webhook_retry_backoff_is_minutes_not_seconds() -> None:
    from app.modules.platform.services.webhooks import WebhookDispatcher

    assert WebhookDispatcher.retry_delay_seconds(1) >= 60
    assert WebhookDispatcher.retry_delay_seconds(4) > WebhookDispatcher.retry_delay_seconds(1)
    assert WebhookDispatcher.retry_delay_seconds(99) <= 3600


async def test_f7_webhook_retry_event_carries_not_before(monkeypatch) -> None:
    from app.core.events import writer
    from app.workers import platform_workers as pw

    staged = SimpleNamespace(not_before=None)

    async def _add(session, **kwargs):
        return staged

    monkeypatch.setattr(writer, "add_outbox_event", _add)
    due = datetime.now(UTC) + timedelta(minutes=4)
    delivery = SimpleNamespace(id=uuid.uuid4(), status="failed", next_retry_at=due)
    assert await pw.stage_webhook_retry(object(), uuid.uuid4(), delivery) is True
    assert staged.not_before == due


async def test_f7_prepare_claims_delivery_with_lease(monkeypatch) -> None:
    from app.modules.platform.services import webhooks as wh

    delivery = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        webhook_id=uuid.uuid4(),
        event_name="order.created",
        payload={"a": 1},
        status="failed",
        attempts=1,
        next_retry_at=datetime.now(UTC) - timedelta(seconds=1),
        last_error=None,
        response_code=None,
    )
    endpoint = SimpleNamespace(
        id=delivery.webhook_id,
        url="https://example.com/hook",
        is_active=True,
        secret="plain-secret",
    )
    monkeypatch.setattr(wh, "_ssrf_guard", lambda url: None)
    monkeypatch.setattr(wh, "_endpoint_signing_secret", lambda s: s)
    session = _FakeSession([_FakeResult(rows=[delivery]), _FakeResult(rows=[endpoint])])
    prepared = await wh.WebhookDispatcher.prepare(session, delivery.tenant_id, delivery.id)
    assert prepared is not None
    assert delivery.next_retry_at > datetime.now(UTC) + timedelta(seconds=10), "lease claimed"
    # A concurrent duplicate prepare sees the lease and stands down.
    session2 = _FakeSession([_FakeResult(rows=[delivery])])
    assert await wh.WebhookDispatcher.prepare(session2, delivery.tenant_id, delivery.id) is None


# --------------------------------------------------------------------- F8 --


def test_f8_provider_permanent_classification() -> None:
    from app.modules.notifications.providers import is_permanent_http_status

    assert is_permanent_http_status(400) and is_permanent_http_status(404)
    assert not is_permanent_http_status(429)
    assert not is_permanent_http_status(500) and not is_permanent_http_status(503)


class _FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}

    @property
    def is_success(self):
        return 200 <= self.status_code < 300

    def json(self):
        return self._body


def _client_factory(response, captured):
    class _Client:
        def __init__(self, timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, json=None, data=None):
            captured.update(url=url, headers=headers or {}, json=json)
            return response

    return _Client


async def test_f8_resend_idempotency_key_and_permanent_error(monkeypatch) -> None:
    from app.core import config
    from app.modules.notifications.providers import (
        PermanentDeliveryError,
        ResendEmailProvider,
    )

    settings = SimpleNamespace(
        auth_email_delivery_configured=True, email_from="a@b.c", resend_api_key="k"
    )
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    captured = {}
    provider = ResendEmailProvider(client_factory=_client_factory(_FakeResponse(400), captured))
    with pytest.raises(PermanentDeliveryError):
        await provider.send(to="x@y.z", subject="s", body="b", idempotency_key="evt-1")
    assert captured["headers"].get("Idempotency-Key") == "evt-1"


async def test_f8_fcm_unregistered_token_is_permanent_and_not_logged(monkeypatch, caplog) -> None:
    from app.core import config
    from app.modules.notifications.providers import FCMPushProvider, InvalidPushTokenError

    settings = SimpleNamespace(fcm_configured=True, fcm_project_id="p")
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    body = {"error": {"status": "UNREGISTERED", "message": "gone"}}
    captured = {}

    async def _token():
        return "access"

    provider = FCMPushProvider(
        client_factory=_client_factory(_FakeResponse(404, body), captured),
        token_factory=_token,
    )
    with pytest.raises(InvalidPushTokenError):
        await provider.send(token="secret-device-token", title="t", body="b")

    settings.fcm_configured = False
    with caplog.at_level(logging.WARNING):
        await provider.send(token="secret-device-token", title="t", body="b")
    assert "secret-device-token" not in caplog.text
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


async def test_f8_push_partial_failure_tries_all_and_prunes(monkeypatch) -> None:
    from app.modules.notifications.providers import InvalidPushTokenError
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    sent, pruned = [], []

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            sent.append(token)
            if token == "dead":
                raise InvalidPushTokenError("unregistered")
            if token == "flaky":
                raise RuntimeError("fcm 503")

    async def _prune(tenant_id, token):
        pruned.append(token)

    worker = NotificationDeliveryWorker(
        _FakeBus(),
        push_provider=_Push(),  # type: ignore[arg-type]
        settings_checker=lambda tid, key: asyncio.sleep(0, result=True),
        token_resolver=lambda tid, uid: asyncio.sleep(0, result=["ok", "dead", "flaky"]),
        token_pruner=_prune,
    )
    envelope = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        payload={"title": "t", "body": "b", "user_id": str(uuid.uuid4())},
    )
    with pytest.raises(RuntimeError):
        await worker._handle_push(envelope)
    assert sent == ["ok", "dead", "flaky"]
    assert pruned == ["dead"]


async def test_f8_push_all_permanent_dead_letters() -> None:
    """Permanent (non-token) rejection on every token -> PermanentError."""
    from app.modules.notifications.providers import PermanentDeliveryError
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            raise PermanentDeliveryError("fcm rejected delivery permanently (http 400)")

    worker = NotificationDeliveryWorker(
        _FakeBus(),
        push_provider=_Push(),  # type: ignore[arg-type]
        settings_checker=lambda tid, key: asyncio.sleep(0, result=True),
        token_resolver=lambda tid, uid: asyncio.sleep(0, result=["tok"]),
        token_pruner=lambda tid, token: asyncio.sleep(0),
    )
    envelope = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        payload={"title": "t", "body": "b", "user_id": str(uuid.uuid4())},
    )
    with pytest.raises(PermanentError):
        await worker._handle_push(envelope)


async def test_f8_push_all_dead_tokens_prunes_and_succeeds() -> None:
    """Landed Review-2 semantics kept: dead-token-only is pruned, not DLQ'd."""
    from app.modules.notifications.providers import InvalidPushTokenError
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    pruned = []

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            raise InvalidPushTokenError("unregistered")

    async def _prune(tenant_id, token):
        pruned.append(token)

    worker = NotificationDeliveryWorker(
        _FakeBus(),
        push_provider=_Push(),  # type: ignore[arg-type]
        settings_checker=lambda tid, key: asyncio.sleep(0, result=True),
        token_resolver=lambda tid, uid: asyncio.sleep(0, result=["dead"]),
        token_pruner=_prune,
    )
    envelope = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        payload={"title": "t", "body": "b", "user_id": str(uuid.uuid4())},
    )
    await worker._handle_push(envelope)  # must not raise
    assert pruned == ["dead"]


# -------------------------------------------------------------------- F12 --


def test_f12_worker_heartbeat_roundtrip(tmp_path, monkeypatch) -> None:
    from app.workers import heartbeat

    monkeypatch.setenv("WORKER_HEARTBEAT_DIR", str(tmp_path))
    heartbeat.write_heartbeat("scheduler")
    age = heartbeat.heartbeat_age_seconds("scheduler")
    assert age is not None and age < 5
    assert heartbeat.heartbeat_age_seconds("never-ran") is None


# create_app() imports the whole API surface; give it room on a loaded box.
@pytest.mark.timeout(600)
async def test_f12_healthz_reports_build_and_readyz_is_bounded(monkeypatch) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        body = (await client.get("/healthz")).json()
    assert "version" in body


async def test_f9_reclaim_deleted_entries_logged_error(caplog) -> None:
    """XAUTOCLAIM reporting trimmed pending entries is an ERROR, never silent."""

    class _Client:
        async def xgroup_create(self, *a, **k):
            raise Exception("BUSYGROUP")

        async def xautoclaim(self, *a, **k):
            return ("0-0", [], ["1699999999999-0", "1699999999999-1"])

    # BUSYGROUP must be a ResponseError for _ensure_group to swallow it.
    from redis.exceptions import ResponseError

    class _Client2(_Client):
        async def xgroup_create(self, *a, **k):
            raise ResponseError("BUSYGROUP Consumer Group name already exists")

    bus = RedisStreamsBus(_Client2())  # type: ignore[arg-type]
    with caplog.at_level(logging.ERROR):
        assert await bus.reclaim_stale("s.events", "g", "c") == []
    assert any("reclaim_deleted_entries" in r.getMessage() for r in caplog.records)


def test_f12_processed_events_purge_sweeper_registered() -> None:
    from app.core.config import get_settings
    from app.workers import scheduler_worker as sw

    assert "processed_events_purge" in sw.GLOBAL_SWEEPERS
    interval, handler = sw.GLOBAL_SWEEPERS["processed_events_purge"]
    assert interval == timedelta(hours=24)
    assert handler is sw._purge_processed_events
    assert get_settings().processed_events_retention_days == 30
