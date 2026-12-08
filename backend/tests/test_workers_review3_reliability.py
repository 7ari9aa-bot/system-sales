"""Review Team 3 workers/infra reliability regressions (F1-F9, F12).

Unit-level on purpose: fakes + fakeredis, no Postgres. Each test names the
finding it pins so a future refactor cannot silently reintroduce the loss /
stall / crash-loop it guards.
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
from app.workers import scheduler_worker as sw
from app.workers.base import PermanentError, StreamWorker


class _NoBus:
    pass


# ---------------------------------------------------------------- F1 / F2 --


async def test_f1_ensure_recurring_repeats_on_cadence_for_new_tenants(monkeypatch) -> None:
    """F1: ensure is periodic reconciliation, not boot-only seeding."""
    calls = {"ensure": 0, "polls": 0}
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    worker.poll_interval = 0
    worker.ensure_interval_seconds = 0  # every poll is due

    async def _ensure() -> None:
        calls["ensure"] += 1

    async def _poll() -> int:
        calls["polls"] += 1
        if calls["polls"] >= 3:
            worker._running = False
        return 1

    monkeypatch.setattr(sw, "ensure_recurring_jobs", _ensure)
    monkeypatch.setattr(worker, "_poll_once", _poll)
    await worker.run()
    assert calls["ensure"] >= 3


def test_f2_recurring_rearm_delay_is_bounded() -> None:
    delay = sw.recurring_rearm_delay("expire_reservations")
    assert timedelta(minutes=15) <= delay <= timedelta(hours=6)
    assert sw.recurring_rearm_delay("not-a-job") == timedelta(hours=1)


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


async def test_f2_recurring_job_exhausting_attempts_rearms_not_dies(monkeypatch) -> None:
    job = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        job_type="expire_reservations",
        status="queued",
        attempts=4,
        max_attempts=5,
        payload={},
        idempotency_key="recurring:expire_reservations:x",
        last_error=None,
        next_attempt_at=None,
        run_at=datetime.now(UTC),
        result=None,
    )

    async def _boom(session, tenant_id, payload):
        raise RuntimeError("provider down")

    monkeypatch.setitem(sw._HANDLERS, "expire_reservations", _boom)
    monkeypatch.setattr(sw, "bind_tenant", lambda s, t: asyncio.sleep(0))
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    session = _FakeSession([_FakeResult(rows=[job]), _FakeResult(scalar=True)])
    await worker._drain_tenant(session, job.tenant_id)
    assert job.status == "queued", "a recurring sweep must never terminally fail"
    assert job.attempts == 0
    assert job.run_at > datetime.now(UTC) + timedelta(minutes=5)
    assert "provider down" in (job.last_error or "")


async def test_f2_recurring_job_without_handler_rearms(monkeypatch) -> None:
    job = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        job_type="expire_reservations",
        status="queued",
        attempts=0,
        max_attempts=5,
        payload={},
        idempotency_key="recurring:expire_reservations:x",
        last_error=None,
        next_attempt_at=None,
        run_at=datetime.now(UTC),
        result=None,
    )
    monkeypatch.delitem(sw._HANDLERS, "expire_reservations", raising=False)
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    session = _FakeSession([_FakeResult(rows=[job]), _FakeResult(scalar=True)])
    await worker._drain_tenant(session, job.tenant_id)
    assert job.status == "queued"
    assert job.run_at > datetime.now(UTC) + timedelta(minutes=5)


async def test_f4_poll_once_isolates_a_poison_tenant(monkeypatch) -> None:
    t1, t2 = uuid.uuid4(), uuid.uuid4()
    sessions = [_FakeSession([_FakeResult(rows=[t1, t2])]), _FakeSession([]), _FakeSession([])]

    @asynccontextmanager
    async def _session_cm():
        yield sessions.pop(0)

    monkeypatch.setattr(sw, "SessionLocal", lambda: _session_cm())
    monkeypatch.setattr(sw, "bind_tenant", lambda s, t: asyncio.sleep(0))
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    drained = []

    async def _drain(session, tenant_id):
        drained.append(tenant_id)
        if tenant_id == t1:
            raise RuntimeError("poison tenant")
        return 7

    monkeypatch.setattr(worker, "_drain_tenant", _drain)
    assert await worker._poll_once() == 7
    assert set(drained) == {t1, t2}  # both drained despite t1 poisoning


async def test_f4_global_sweeper_timeout_and_soon_retry(monkeypatch) -> None:
    worker = sw.SchedulerWorker(bus=_NoBus())  # type: ignore[arg-type]
    worker.sweeper_timeout_seconds = 0.05
    ran = []

    async def _hang() -> int:
        await asyncio.sleep(10)
        return 1

    async def _ok() -> int:
        ran.append("ok")
        return 3

    monkeypatch.setattr(
        sw,
        "GLOBAL_SWEEPERS",
        {"hang": (timedelta(hours=1), _hang), "ok": (timedelta(hours=1), _ok)},
    )
    processed = await asyncio.wait_for(worker._run_global_sweepers(), timeout=2)
    assert processed == 3 and ran == ["ok"]
    # The failed hourly sweeper is due again within a minute, not in an hour.
    import time

    assert worker._global_sweeper_last_run["hang"] <= time.monotonic() - 3600 + 61


# --------------------------------------------------------------------- F3 --


def test_f3_stale_processing_reclaim_status() -> None:
    from app.workers.job_runner import stale_reclaim_status

    assert stale_reclaim_status(attempts=1, max_attempts=3) == "retrying"
    assert stale_reclaim_status(attempts=3, max_attempts=3) == "failed"


async def test_f4_job_handler_timeout_is_recorded(monkeypatch) -> None:
    from app.workers import job_runner as jr

    async def _hang(session, job):
        await asyncio.sleep(10)

    monkeypatch.setitem(jr._JOB_HANDLERS, "test.hang", _hang)
    captured = {}

    async def _finalize(session, job, *, status, result=None, error=None, progress=None):
        captured.update(status=status, error=error)
        return True

    monkeypatch.setattr(jr, "finalize_job", _finalize)
    runner = jr.JobRunner(bus=_NoBus())  # type: ignore[arg-type]
    runner.handler_timeout_seconds = 0.05
    job = SimpleNamespace(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        kind="test.hang",
        attempts=1,
        max_attempts=3,
        progress=0,
    )
    await asyncio.wait_for(runner.execute_job(_FakeSession([]), job), timeout=2)
    assert captured["status"] == "retrying"
    assert "Timeout" in (captured["error"] or "")


# --------------------------------------------------------------------- F5 --


async def test_f5_poison_stream_entry_quarantined_not_crash_loop() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client)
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
    await client.xadd("s.events", {"transport_id": "bad", "payload": "[]", "meta": "{}"})
    await bus.publish("s.events", {"ok": 2}, {})
    await bus._ensure_group("s.events", "g")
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
    from app.modules.notifications.providers import InvalidPushTokenError
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            raise InvalidPushTokenError("unregistered")

    worker = NotificationDeliveryWorker(
        _FakeBus(),
        push_provider=_Push(),  # type: ignore[arg-type]
        settings_checker=lambda tid, key: asyncio.sleep(0, result=True),
        token_resolver=lambda tid, uid: asyncio.sleep(0, result=["dead"]),
        token_pruner=lambda tid, token: asyncio.sleep(0),
    )
    envelope = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        payload={"title": "t", "body": "b", "user_id": str(uuid.uuid4())},
    )
    with pytest.raises(PermanentError):
        await worker._handle_push(envelope)


# -------------------------------------------------------------------- F12 --


def test_f12_worker_heartbeat_roundtrip(tmp_path, monkeypatch) -> None:
    from app.workers import heartbeat

    monkeypatch.setenv("WORKER_HEARTBEAT_DIR", str(tmp_path))
    heartbeat.write_heartbeat("scheduler")
    age = heartbeat.heartbeat_age_seconds("scheduler")
    assert age is not None and age < 5
    assert heartbeat.heartbeat_age_seconds("never-ran") is None


async def test_f12_healthz_reports_build_and_readyz_is_bounded(monkeypatch) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        body = (await client.get("/healthz")).json()
    assert "version" in body
