"""Review-team-1 (workers/infra) regressions.

Each test pins a failure mode found by tracing crash/poison paths:

* a recurring sweep that exhausts its attempts died forever (status=failed,
  seeder only inserts-if-absent);
* recurring jobs were seeded only at worker boot, so a tenant created after
  boot got no sweeps until the next deploy/restart;
* one tenant raising outside the per-job savepoint aborted the whole
  scheduler poll for every remaining tenant;
* a Job claimed (processing, committed) whose worker then crashed stayed
  processing forever — no lease reclaim existed;
* a malformed (non-JSON) stream entry crashed the consume/reclaim loop and
  was never dead-lettered;
* DLQ requeue kept the exhausted attempts counter, so a manual replay got
  exactly one try before dead-lettering again;
* stale deploy config: railway.json (docs say deleted; production is
  Northflank), a Dockerfile HEALTHCHECK that probes HTTP on the workers
  image too, and a smoke script defaulting to the retired Railway URL.
"""

from __future__ import annotations

import json
import pathlib
from datetime import UTC, datetime, timedelta

import pytest
from fakeredis.aioredis import FakeRedis

from app.core.events.bus import RedisStreamsBus
from app.workers import scheduler_worker as sw
from app.workers.inspector import requeue

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


# --------------------------------------------------------------- scheduler --


def test_recurring_job_exhausting_attempts_rearms_instead_of_dying() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    outcome = sw.recurring_failure_outcome(
        "notifications.daily_sales_summary", attempts=5, max_attempts=5, now=now
    )
    assert outcome is not None
    assert outcome["status"] == "queued"
    assert outcome["attempts"] == 0
    assert outcome["run_at"] == now + timedelta(days=1)
    assert outcome["next_attempt_at"] is None


def test_recurring_job_with_budget_left_and_one_shot_are_not_rearmed() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    assert (
        sw.recurring_failure_outcome("retention.run", attempts=2, max_attempts=5, now=now) is None
    )
    assert (
        sw.recurring_failure_outcome("journey.resume", attempts=5, max_attempts=5, now=now) is None
    )


async def test_recurring_seed_repeats_so_new_tenants_get_sweeps(monkeypatch) -> None:
    worker = sw.SchedulerWorker(bus=object())  # type: ignore[arg-type]
    worker.poll_interval = 0
    worker.seed_interval_seconds = 0  # every poll is due: proves re-seeding
    calls = {"seed": 0, "polls": 0}

    async def _seed() -> None:
        calls["seed"] += 1

    async def _poll() -> int:
        calls["polls"] += 1
        if calls["polls"] >= 3:
            worker._running = False
        return 1

    monkeypatch.setattr(sw, "ensure_recurring_jobs", _seed)
    monkeypatch.setattr(worker, "_poll_once", _poll)
    await worker.run()
    assert calls["seed"] >= 3, "seeding once at boot leaves new tenants without sweeps"


async def test_one_tenant_failure_does_not_starve_the_rest(monkeypatch) -> None:
    worker = sw.SchedulerWorker(bus=object())  # type: ignore[arg-type]
    tenant_ids = ["t1", "t2", "t3"]

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return tenant_ids

    class _Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def begin(self):
            return _Tx()

        async def execute(self, *_a, **_k):
            return _Result()

    monkeypatch.setattr(sw, "SessionLocal", lambda: _Session())

    async def _bind(_session, _tenant_id):
        return None

    monkeypatch.setattr(sw, "bind_tenant", _bind)
    drained: list[str] = []

    async def _drain(_session, tenant_id):
        drained.append(tenant_id)
        if tenant_id == "t1":
            raise RuntimeError("poison tenant")
        return 1

    monkeypatch.setattr(worker, "_drain_tenant", _drain)
    processed = await worker._poll_once()
    assert drained == tenant_ids
    assert processed == 2


# -------------------------------------------------------------- job runner --


def test_stale_processing_job_outcome() -> None:
    from app.workers.job_runner import stale_processing_status

    assert stale_processing_status(attempts=1, max_attempts=3) == "retrying"
    assert stale_processing_status(attempts=3, max_attempts=3) == "failed"


async def test_reclaim_stale_processing_issues_conditional_updates() -> None:
    from app.workers.job_runner import reclaim_stale_processing

    statements: list[str] = []

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return ["job-1"]

    class _Session:
        async def execute(self, stmt, *_a, **_k):
            statements.append(str(stmt.compile(compile_kwargs={"literal_binds": True})))
            return _Result()

    import uuid

    reclaimed = await reclaim_stale_processing(
        _Session(),
        uuid.uuid4(),
        lease_seconds=1800,  # type: ignore[arg-type]
    )
    assert reclaimed == 2  # one retrying + one failed row from the fake
    joined = " ".join(statements).lower()
    assert "processing" in joined and "updated_at" in joined


# --------------------------------------------------------------------- bus --


async def test_poison_entry_is_dead_lettered_and_good_entry_still_flows() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client)
    # Groups start at the tail ("$") since Review-2: create it before adding
    # entries or consume() waits forever for entries before the group start.
    await bus.ensure_group("orders.events", "g1")
    await client.xadd(
        "orders.events",
        {"transport_id": "poison", "payload": "not-json{", "meta": "{}"},
    )
    await bus.publish("orders.events", {"ok": True}, {"tenant_id": "t"})
    events = []
    async for event in bus.consume("orders.events", "g1", "c1", block_ms=1):
        events.append(event)
        break
    assert [e.payload for e in events] == [{"ok": True}]
    dlq = await client.xrange("orders.events.dlq")
    assert len(dlq) == 1
    assert "malformed" in dlq[0][1]["meta"]
    pending = await client.xpending("orders.events", "g1")
    assert pending["pending"] == 1  # only the good entry, not yet acked


async def test_poison_entry_in_reclaim_does_not_block_batch() -> None:
    client = FakeRedis(decode_responses=True)
    bus = RedisStreamsBus(client)
    await bus.publish("orders.events", {"n": 1}, {})
    # Read without acking so both entries sit in the PEL, then add poison
    # via a second read.
    await client.xgroup_create("orders.events", "g1", id="0", mkstream=True)
    await client.xreadgroup("g1", "crashed", {"orders.events": ">"}, count=10)
    await client.xadd(
        "orders.events",
        {"transport_id": "poison", "payload": "][", "meta": "{}"},
    )
    await client.xreadgroup("g1", "crashed", {"orders.events": ">"}, count=10)
    events = await bus.reclaim_stale("orders.events", "g1", "c2", min_idle_ms=0)
    assert [e.payload for e in events] == [{"n": 1}]
    assert len(await client.xrange("orders.events.dlq")) == 1


# ---------------------------------------------------------------- inspector --


async def test_dlq_requeue_resets_attempts() -> None:
    client = FakeRedis(decode_responses=True)
    entry_id = await client.xadd(
        "orders.dlq",
        {
            "transport_id": "x",
            "payload": json.dumps({"a": 1}),
            "meta": json.dumps(
                {"attempts": 5, "dlq_reason": "max attempts exceeded", "source_stream": "orders"}
            ),
        },
    )
    assert await requeue(client, "orders.dlq", entry_id) is True
    entries = await client.xrange("orders")
    assert len(entries) == 1
    meta = json.loads(entries[0][1]["meta"])
    assert meta["attempts"] == 0
    assert "dlq_reason" not in meta


# ------------------------------------------------------------- deploy config --


def test_no_stale_railway_config_as_code() -> None:
    assert not (REPO_ROOT / "railway.json").exists(), (
        "railway.json is retired config-as-code for a platform production "
        "no longer runs on (Northflank); docs/RUNBOOK.md already says deleted"
    )


def test_workers_image_has_no_http_healthcheck() -> None:
    dockerfile = (REPO_ROOT / "infra" / "Dockerfile.backend").read_text()
    assert not any(line.startswith("HEALTHCHECK") for line in dockerfile.splitlines()), (
        "the same image runs the workers service, which has no HTTP server; "
        "an image HEALTHCHECK probing /healthz marks every worker unhealthy"
    )
    compose = (REPO_ROOT / "infra" / "docker-compose.yml").read_text()
    assert "healthcheck" in compose  # api service keeps its probe in compose


def test_smoke_script_does_not_default_to_retired_railway_url() -> None:
    smoke = (REPO_ROOT / "backend" / "scripts" / "smoke_production.py").read_text()
    assert "up.railway.app" not in smoke


@pytest.mark.parametrize("name", ["notifications.digest_send", "notifications.daily_sales_summary"])
def test_notification_sweeps_are_recurring(name: str) -> None:
    assert name in sw.RECURRING_JOBS


async def test_retry_of_non_envelope_dead_letters_instead_of_vanishing() -> None:
    """_republish_after used to log-and-return for a non-envelope event, and
    the caller acked anyway — the event vanished with no DLQ trace."""
    from app.core.events.bus import Event
    from app.workers.base import StreamWorker

    class _Bus:
        def __init__(self):
            self.dlq: list[tuple[str, str]] = []
            self.acked = 0

        async def send_to_dlq(self, stream, event, reason):
            self.dlq.append((stream, reason))

        async def ack(self, stream, group, event):
            self.acked += 1

    class _Worker(StreamWorker):
        stream = "orders.events"
        group = "g"
        name = "w"
        _skip_generic_idempotency = True

        async def handle(self, event):
            raise RuntimeError("transient boom")

    bus = _Bus()
    worker = _Worker(bus)  # type: ignore[arg-type]
    event = Event(id="e1", stream="orders.events", payload={"no": "envelope"}, meta={})
    await worker._process_event(event)
    assert bus.acked == 1
    assert len(bus.dlq) == 1 and "envelope" in bus.dlq[0][1]
