"""Review Team 2 workers/infra fixes (base main 6a41760f).

HIGH-1 stranded ``processing`` jobs reclaim by lease; claim one-at-a-time.
HIGH-2 per-pool handler timeout into retry path; worker heartbeat in health.
MED-1 health DLQ list derived from the pool-stream registry.
MED-2 consumer groups created at ``$`` (no full-history replay).
MED-3 Resend idempotency key; FCM UNREGISTERED permanent + prune;
      per-token isolation; no token/email in debug logs.
MED-4 daily summary on the tenant's local day.
LOW-1 /readyz checks bounded by a timeout.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.events.bus import Event, RedisStreamsBus
from app.modules.platform.models import Job
from app.modules.platform.service import JobService
from app.workers.base import StreamWorker
from app.workers.job_runner import JobRunner, register_job_handler

# ------------------------------------------------------------ HIGH-1 jobs --


async def _make_job(db, tenant_id, *, status, attempts, max_attempts=3, age_seconds=0):
    job = await JobService.create(db, tenant_id, kind="test.reclaim", max_attempts=max_attempts)
    await db.flush()
    await db.execute(
        update(Job)
        .where(Job.id == job.id)
        .values(
            status=status,
            attempts=attempts,
            updated_at=datetime.now(UTC) - timedelta(seconds=age_seconds),
        )
    )
    await db.flush()
    return job.id


async def _status(db, job_id) -> Job:
    return (
        await db.execute(
            select(Job).where(Job.id == job_id).execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_stale_processing_job_is_reclaimed_and_rerun(db, tenant_ctx):
    ran = []

    @register_job_handler("test.reclaim")
    async def _handler(session, job):
        ran.append(job.id)
        return {"ok": True}

    job_id = await _make_job(
        db, tenant_ctx.tenant_id, status="processing", attempts=1, age_seconds=7200
    )
    runner = JobRunner(bus=None)
    claimed = await runner.claim_for_tenant(db, tenant_ctx.tenant_id)
    assert [j.id for j in claimed] == [job_id], "stale processing job was not reclaimed"
    assert await runner.execute_claimed(db, tenant_ctx.tenant_id, job_id) is True
    stored = await _status(db, job_id)
    assert stored.status == "completed"
    assert ran == [job_id]


async def test_fresh_processing_job_is_not_reclaimed(db, tenant_ctx):
    job_id = await _make_job(
        db, tenant_ctx.tenant_id, status="processing", attempts=1, age_seconds=5
    )
    claimed = await JobRunner(bus=None).claim_for_tenant(db, tenant_ctx.tenant_id)
    assert claimed == []
    assert (await _status(db, job_id)).status == "processing"


async def test_stale_processing_at_max_attempts_fails_not_reruns(db, tenant_ctx):
    job_id = await _make_job(
        db, tenant_ctx.tenant_id, status="processing", attempts=3, max_attempts=3, age_seconds=7200
    )
    claimed = await JobRunner(bus=None).claim_for_tenant(db, tenant_ctx.tenant_id)
    assert claimed == []
    stored = await _status(db, job_id)
    assert stored.status == "failed"
    assert stored.last_error and "lease" in stored.last_error


async def test_cancelled_job_is_never_resurrected_by_reclaim(db, tenant_ctx):
    job_id = await _make_job(
        db, tenant_ctx.tenant_id, status="cancelled", attempts=1, age_seconds=7200
    )
    claimed = await JobRunner(bus=None).claim_for_tenant(db, tenant_ctx.tenant_id)
    assert claimed == []
    assert (await _status(db, job_id)).status == "cancelled"


async def test_poll_once_claims_one_at_a_time(monkeypatch):
    """A crash mid-batch must strand at most the in-flight job, not ≤10."""
    runner = JobRunner(bus=None)
    runner._running = True
    order: list[str] = []
    queue = [uuid.uuid4(), uuid.uuid4()]

    async def _tenants():
        return [uuid.uuid4()]

    async def _claim(tenant_id, limit=10):
        order.append(f"claim:{limit}")
        return [queue.pop(0)] if queue else []

    async def _execute(tenant_id, job_id):
        order.append("execute")
        return True

    monkeypatch.setattr(runner, "_active_tenant_ids", _tenants)
    monkeypatch.setattr(runner, "_claim_phase", _claim)
    monkeypatch.setattr(runner, "_execute_phase", _execute)
    assert await runner.poll_once() == 2
    assert order == ["claim:1", "execute", "claim:1", "execute", "claim:1"]


# ------------------------------------------------------- HIGH-2 timeouts --


class _RecorderBus:
    def __init__(self) -> None:
        self.acked: list[str] = []
        self.dlq: list = []
        self.heartbeats: list[str] = []

    async def ack(self, stream, group, event) -> None:
        self.acked.append(event.id)

    async def send_to_dlq(self, stream, event, reason) -> None:
        self.dlq.append((event.id, reason))

    async def heartbeat(self, name) -> None:
        self.heartbeats.append(name)


class _SlowWorker(StreamWorker):
    stream = "message.events"
    group = "test-group"
    name = "test-pool"
    handler_timeout_seconds = 0.05

    async def handle(self, event: Event) -> None:
        await asyncio.sleep(30)


async def test_hung_stream_handler_times_out_into_retry(monkeypatch):
    async def _claim(self, dedupe_id):
        return "claimed", None, None

    async def _close(self, session, tx, dedupe_id, *, marker):
        return None

    monkeypatch.setattr(StreamWorker, "_claim_inbox", _claim)
    monkeypatch.setattr(StreamWorker, "_close_inbox", _close)
    republished = []

    async def _republish(self, event, meta, delay):
        republished.append((event.id, delay))

    monkeypatch.setattr(StreamWorker, "_republish_after", _republish)
    bus = _RecorderBus()
    event = Event(id=str(uuid.uuid4()), stream="message.events", payload={}, meta={})
    await asyncio.wait_for(_SlowWorker(bus)._process_event(event), timeout=5)
    assert republished and republished[0][0] == event.id, "timeout did not stage a retry"
    assert bus.acked == [event.id]
    assert bus.dlq == []


async def test_worker_heartbeat_is_written_and_throttled():
    bus = _RecorderBus()
    worker = _SlowWorker(bus)
    await worker._heartbeat()
    await worker._heartbeat()
    assert bus.heartbeats == ["test-pool"]


async def test_health_workers_subsystem_reports_stale_pools(monkeypatch):
    from app.core import metrics
    from app.modules.platform.routers import health

    class _FakeRedis:
        async def mget(self, keys):
            now = datetime.now(UTC).timestamp()
            return [str(now) if i == 0 else None for i, _ in enumerate(keys)]

    monkeypatch.setattr(health, "get_redis", lambda: _FakeRedis())
    row = await health._workers_subsystem()
    assert row["status"] == "degraded"
    assert str(len(metrics.WORKER_POOL_NAMES) - 1) in row["detail"]


def test_worker_pool_names_registry_matches_pools():
    from app.core.metrics import WORKER_POOL_NAMES
    from app.workers.run import POOLS

    assert set(WORKER_POOL_NAMES) == {cls.name for cls in POOLS.values()}


# ------------------------------------------------------------- MED-1 DLQ --


def test_health_dlq_streams_cover_every_pool_stream():
    from app.core.metrics import POOL_DLQ_STREAMS, POOL_STREAMS
    from app.modules.platform.routers.health import DLQ_STREAMS
    from app.workers.run import POOLS

    pool_streams = {cls.stream for cls in POOLS.values()}
    assert pool_streams <= set(POOL_STREAMS), pool_streams - set(POOL_STREAMS)
    assert set(DLQ_STREAMS) == set(POOL_DLQ_STREAMS)
    for stream in ("campaign_run.events", "pos_session.events", "settings.events"):
        assert f"{stream}.dlq" in DLQ_STREAMS


# --------------------------------------------------- MED-2 consumer group --


class _FakeStreamClient:
    def __init__(self) -> None:
        self.created: list[tuple] = []

    async def xgroup_create(self, stream, group, id="0", mkstream=False):  # noqa: A002
        self.created.append((stream, group, id, mkstream))


async def test_consumer_group_created_at_tail_not_history():
    client = _FakeStreamClient()
    bus = RedisStreamsBus(client)  # type: ignore[arg-type]
    await bus._ensure_group("notification.events", "new-group")
    assert client.created == [("notification.events", "new-group", "$", True)]


async def test_consumer_group_replay_is_explicit_opt_in():
    client = _FakeStreamClient()
    bus = RedisStreamsBus(client)  # type: ignore[arg-type]
    await bus._ensure_group("notification.events", "replay-group", replay=True)
    assert client.created[0][2] == "0"


# --------------------------------------------------------- MED-3 providers --


class _FakeHTTPClient:
    def __init__(self, *, status_code=200, body=None):
        self.status_code = status_code
        self.body = body or {}
        self.requests: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, *, headers=None, json=None, data=None):
        import httpx

        self.requests.append({"url": url, "headers": headers or {}, "json": json})
        return httpx.Response(
            status_code=self.status_code,
            json=self.body,
            request=httpx.Request("POST", url),
        )


async def test_resend_send_carries_idempotency_key(monkeypatch):
    from app.core.config import get_settings
    from app.modules.notifications.providers import ResendEmailProvider

    monkeypatch.setenv("EMAIL_DELIVERY_ENABLED", "true")
    monkeypatch.setenv("RESEND_API_KEY", "test-key")
    monkeypatch.setenv("EMAIL_FROM", "shop@example.com")
    monkeypatch.setenv("FRONTEND_PUBLIC_URL", "https://example.com")
    get_settings.cache_clear()
    fake = _FakeHTTPClient()
    provider = ResendEmailProvider(client_factory=lambda **kw: fake)
    try:
        await provider.send(
            to="owner@example.com", subject="s", body="b", idempotency_key="notification-email:abc"
        )
    finally:
        get_settings.cache_clear()
    assert fake.requests[0]["headers"].get("Idempotency-Key") == "notification-email:abc"


async def test_unconfigured_providers_do_not_log_recipient_or_token(caplog, monkeypatch):
    from app.core.config import get_settings
    from app.modules.notifications.providers import FCMPushProvider, ResendEmailProvider

    for var in ("EMAIL_DELIVERY_ENABLED", "RESEND_API_KEY", "FCM_PROJECT_ID"):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.DEBUG):
            await ResendEmailProvider().send(to="owner@example.com", subject="s", body="b")
            await FCMPushProvider().send(token="secret-device-token", title="t", body="b")
    finally:
        get_settings.cache_clear()
    assert "owner@example.com" not in caplog.text
    assert "secret-device-token" not in caplog.text


async def test_fcm_unregistered_is_permanent_invalid_token(monkeypatch):
    from app.core.config import get_settings
    from app.modules.notifications.providers import FCMPushProvider, PushTokenInvalidError

    monkeypatch.setenv("FCM_PROJECT_ID", "test-project")
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_JSON", '{"client_email": "x@y"}')
    get_settings.cache_clear()
    fake = _FakeHTTPClient(
        status_code=404,
        body={"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}},
    )

    async def _token():
        return "access"

    provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)
    try:
        with pytest.raises(PushTokenInvalidError):
            await provider.send(token="dead", title="t", body="b")
    finally:
        get_settings.cache_clear()


async def test_fcm_server_error_stays_retryable(monkeypatch):
    from app.core.config import get_settings
    from app.modules.notifications.providers import (
        FCMPushProvider,
        PushTokenInvalidError,
    )

    monkeypatch.setenv("FCM_PROJECT_ID", "test-project")
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_JSON", '{"client_email": "x@y"}')
    get_settings.cache_clear()
    fake = _FakeHTTPClient(status_code=503, body={"error": {"status": "UNAVAILABLE"}})

    async def _token():
        return "access"

    provider = FCMPushProvider(client_factory=lambda **kw: fake, token_factory=_token)
    try:
        with pytest.raises(RuntimeError) as excinfo:
            await provider.send(token="live", title="t", body="b")
        assert not isinstance(excinfo.value, PushTokenInvalidError)
    finally:
        get_settings.cache_clear()


async def test_push_delivery_prunes_dead_token_and_sends_to_rest():
    from app.modules.notifications.providers import PushTokenInvalidError
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    sent: list[str] = []
    pruned: list[str] = []

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            if token == "dead":
                raise PushTokenInvalidError("unregistered")
            sent.append(token)

    async def _enabled(tenant_id, key):
        return True

    async def _tokens(tenant_id, user_id):
        return ["dead", "live-1", "live-2"]

    async def _prune(tenant_id, token):
        pruned.append(token)

    worker = NotificationDeliveryWorker(
        bus=None,
        push_provider=_Push(),
        settings_checker=_enabled,
        token_resolver=_tokens,
        token_pruner=_prune,
    )
    envelope = _envelope("notification.push", {"user_id": str(uuid.uuid4()), "title": "t"})
    await worker._handle_push(envelope)  # must not raise for the dead token
    assert sent == ["live-1", "live-2"]
    assert pruned == ["dead"]


async def test_push_delivery_attempts_every_token_before_raising():
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    sent: list[str] = []

    class _Push:
        async def send(self, *, token, title, body, sound=None):
            if token == "flaky":
                raise RuntimeError("fcm 503")
            sent.append(token)

    async def _enabled(tenant_id, key):
        return True

    async def _tokens(tenant_id, user_id):
        return ["flaky", "live"]

    worker = NotificationDeliveryWorker(
        bus=None, push_provider=_Push(), settings_checker=_enabled, token_resolver=_tokens
    )
    envelope = _envelope("notification.push", {"user_id": str(uuid.uuid4()), "title": "t"})
    with pytest.raises(RuntimeError):
        await worker._handle_push(envelope)
    assert sent == ["live"], "first token failure aborted the remaining tokens"


def _envelope(type_: str, payload: dict):
    from app.core.events.schemas import EventEnvelope

    return EventEnvelope(
        type=type_,
        tenant_id=uuid.uuid4(),
        aggregate_type="notification",
        aggregate_id=uuid.uuid4(),
        payload=payload,
        meta={"outbox_id": "outbox-123"},
    )


async def test_email_delivery_passes_stable_idempotency_key():
    from app.workers.notification_delivery_worker import NotificationDeliveryWorker

    calls = []

    class _Email:
        async def send(self, *, to, subject, body, idempotency_key=None):
            calls.append(idempotency_key)

    async def _enabled(tenant_id, key):
        return True

    worker = NotificationDeliveryWorker(
        bus=None, email_provider=_Email(), settings_checker=_enabled
    )
    envelope = _envelope("notification.email", {"to": "o@example.com", "subject": "s", "body": "b"})
    await worker._handle_email(envelope)
    await worker._handle_email(envelope)
    assert calls == ["notification-email:outbox-123"] * 2


# ------------------------------------------------------- MED-4 daily day --


def test_daily_summary_window_is_the_tenant_local_day():
    from app.workers.scheduler_worker import daily_summary_window

    # 2026-12-08 01:30 UTC is 03:30 in Cairo (UTC+2): local day is Dec 8,
    # starting 2026-12-07 22:00 UTC — not the UTC calendar day.
    label, start, end = daily_summary_window(
        datetime(2026, 12, 8, 1, 30, tzinfo=UTC), "Africa/Cairo"
    )
    assert label == "2026-12-08"
    assert start == datetime(2026, 12, 7, 22, 0, tzinfo=UTC)
    assert end == datetime(2026, 12, 8, 22, 0, tzinfo=UTC)
    # 23:30 UTC is already Dec 9 in Cairo; UTC-day code labelled it Dec 8.
    label2, _, _ = daily_summary_window(datetime(2026, 12, 8, 23, 30, tzinfo=UTC), "Africa/Cairo")
    assert label2 == "2026-12-09"


# ------------------------------------------------------------ LOW-1 readyz --


async def test_readyz_check_is_bounded_by_timeout():
    from app.main import _readyz_check

    async def _hang():
        await asyncio.sleep(30)
        return "ok"

    result = await asyncio.wait_for(_readyz_check(_hang(), timeout=0.05), timeout=5)
    assert result.startswith("down:")
