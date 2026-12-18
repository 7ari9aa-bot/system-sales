"""Worker pool entrypoint: `python -m app.workers.run [pools...]`.

Runs the outbox relay plus the selected worker pools in one process. POOLS here
is the single declaration of what this codebase ships — every concrete
StreamWorker in `app/workers/` must appear in it exactly once, or be dispatched
by a scheduler job handler instead (see
`tests/test_worker_deployment_declaration.py`).

Per-pool deployments are an option, not the current state: passing pool names
runs a subset (`python -m app.workers.run messages webhooks`), which is how a
busy tier gets its own process. Nothing deploys it that way yet — the compose
`worker` service starts this entrypoint with no arguments, i.e. every pool in
one process, so an AI campaign today can still occupy a messaging worker slot.
Production (Northflank `system-workers`) runs this entrypoint with no
arguments — every pool in one process, one instance. The Railway IaC declares
the same two-service topology as an alternate; it is not production.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

# The API process imports every router and therefore every model, so its
# Base.metadata is complete by accident of wiring. A worker imports only the
# pools it runs — without this, a mapper whose FK points at a table another
# module owns (pos_daily_sales.location_id -> locations) explodes at first
# use with NoReferencedTableError. The registry is the single complete-import.
import app.core.model_registry  # noqa: F401

# Registers the ``import.run`` job handler. Only the API router used to import this module, so the
# worker process had no handler for it and every merchant import sat queued forever.
import app.workers.import_runner  # noqa: F401
from app.core.events.bus import RedisStreamsBus
from app.core.events.outbox import OutboxRelay
from app.core.log_redaction import install_secret_redaction
from app.core.redis import close_redis, get_redis
from app.workers.automation_worker import AutomationWorker
from app.workers.base import StreamWorker
from app.workers.campaign_worker import CampaignWorker
from app.workers.correlation import install_log_correlation
from app.workers.job_runner import JobRunner
from app.workers.marketing_catalog_worker import MarketingCatalogWorker
from app.workers.message_worker import MessageWorker
from app.workers.notification_delivery_worker import NotificationDeliveryWorker
from app.workers.ocr.service import OcrConfig, OcrService, set_ocr_service
from app.workers.platform_workers import NotificationWorker, WebhookWorker
from app.workers.pos_worker import PosWorker
from app.workers.scheduler_worker import SchedulerWorker
from app.workers.settings_consumer import SettingsConsumer
from app.workers.settings_executor import register_settings_executor_worker

# Registers the assistant-task execution handlers ONLY when the Phase 8
# settings-executor gate is fully on (default off: registers nothing).
register_settings_executor_worker()

#: The worker process's log format. The `correlation_id=` field is the point
#: (O10): a worker line that names no message cannot be tied to the request
#: that caused it, which is what made the pools undebuggable in a fleet.
#: ``app.workers.correlation.install_log_correlation`` stamps the attribute on
#: every record, so this format never raises KeyError for it.
#: Pinned by tests/test_worker_correlation_logging.py — do not rename.
WORKER_LOG_FORMAT = (
    "%(asctime)s %(levelname)s %(name)s correlation_id=%(correlation_id)s %(message)s"
)

install_log_correlation()
logging.basicConfig(level=logging.INFO, format=WORKER_LOG_FORMAT)
install_secret_redaction()
logger = logging.getLogger(__name__)

POOLS: dict[str, type[StreamWorker]] = {
    "messages": MessageWorker,
    "notifications": NotificationWorker,
    "notification_delivery": NotificationDeliveryWorker,
    "webhooks": WebhookWorker,
    # §144: bulk/campaign tier gets its OWN pool — a 100k-audience campaign
    # churns through campaign workers and can never occupy the message or
    # webhook pools that carry interactive traffic.
    "campaigns": CampaignWorker,
    "scheduler": SchedulerWorker,
    "jobs": JobRunner,
    # §189: the till's async surface — the daily sales projection (the
    # event-fed consolidation) and queued receipt email — rides
    # pos_session.events. One pool because both jobs are cold-path and rare.
    "pos": PosWorker,
    # Settings cache invalidation + security audit consumer. Listens on
    # ``settings.events`` for ``settings.changed`` events: clears the
    # in-process settings cache for the changed (tenant, key) and, for
    # ``security.*`` keys, stages a ``security.setting_changed`` audit
    # event in the outbox.
    "settings": SettingsConsumer,
    # Business events fanned out by the relay to automation.events: active
    # workflows fire here. Without this pool execute_for_event had no caller
    # and automation never ran on an event.
    "automation": AutomationWorker,
    # Brand Marketing: catalog/pricing/inventory/offers events fanned out by
    # the relay to marketing.events, debounced/batched into one initiative
    # per window. Inert until marketing_catalog_events_enabled turns on.
    "marketing_catalog": MarketingCatalogWorker,
    # `RetentionWorker` is deliberately absent. It is not a pool: nothing can
    # wake it. Its `handle()` only acts on a payload whose event_type is
    # `retention.run`, and a stream name is derived from the aggregate type
    # (`core/events/writer.py:105` → `{aggregate_type}.events`), so no producer
    # can route such an event to the `platform.events` stream this class
    # subscribes to — `app/core/secrets.py:650` is the only publisher there and
    # it emits `platform.secret_rotated`. The live trigger is the durable
    # `retention.run` sweep the scheduler dispatches per active tenant
    # (`scheduler_worker.py`, `RECURRING_JOBS`), which re-uses
    # `RetentionWorker.run_once` — the agreed entry point. Leaving the pool in
    # would mean two declared triggers for one data-destroying sweep, with the
    # second one unable ever to fire.
}


#: Seconds a draining worker gets to finish its in-flight event before the
#: task is cancelled. At-least-once redelivery covers whatever an overrun
#: leaves behind, so this bounds deploy/scale-down stalls, not correctness.
DRAIN_GRACE_SECONDS = 15.0


def install_signal_handlers(stop: asyncio.Event) -> None:
    """SIGTERM (platform deploys) and SIGINT (Ctrl+C) request a drain.

    Windows dev loops raise NotImplementedError for add_signal_handler —
    there the default KeyboardInterrupt path applies and tests skip.
    """
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            logger.warning("signal handler unavailable for %s", sig.name)


async def _start_voice_unit(settings, *, service_factory=None):
    """Construct and start the Pipecat unit, or return None cleanly.

    Construction is inside the guard (a constructor failure must not
    take the pools down with it), and a failed start is stopped before
    being dropped — never an orphaned listen task running under a
    ``None`` the shutdown path believes is already down.
    """
    if service_factory is None:
        from app.workers.voice.service import PipecatVoiceService

        service_factory = PipecatVoiceService
    voice_service = None
    try:
        voice_service = service_factory(settings)
        await voice_service.start()
    except Exception:  # noqa: BLE001 - voice down, pools still run
        logger.exception("workers.voice_unit_start_failed")
        if voice_service is not None:
            try:
                await voice_service.stop()
            except Exception:  # noqa: BLE001 - already failing; pools run
                logger.exception("workers.voice_unit_stop_after_failed_start_failed")
        return None
    return voice_service


async def main(pools: list[str], *, stop: asyncio.Event | None = None) -> None:
    stop = stop or asyncio.Event()
    from app.modules.ai.core.registry import discover_agents, validate_registry

    discover_agents()
    validate_registry()
    # Multimodal readiness for the WORKER process: the voice transcription and
    # the customer-image gate run HERE, not in the API — a scanner/credential
    # that is off in this process fails closed invisibly unless the startup
    # log says exactly what is off and which env var turns it on.
    from app.core.config import get_settings
    from app.modules.ai.readiness import multimodal_readiness

    _, worker_warnings = multimodal_readiness(get_settings())
    for _warning in worker_warnings:
        logging.getLogger("ai.readiness").warning("multimodal_readiness %s", _warning)
    # Review-3 F13: validate pool names BEFORE any side effect (group
    # creation / relay start) — an unknown pool used to raise only after
    # the relay task was already running.
    unknown = [pool for pool in pools if pool not in POOLS]
    if unknown:
        raise SystemExit(f"unknown pool: {unknown[0]} (available: {', '.join(POOLS)})")
    # Review-3 F9: wire the configured stream cap (it existed, nothing read it).
    bus = RedisStreamsBus(get_redis(), maxlen=get_settings().stream_maxlen)
    # Review-2 MED-2: consumer groups are created at the tail ("$"), so they
    # must exist BEFORE the relay publishes — otherwise entries published
    # between relay start and a pool's first consume would fall before the
    # group's start id and never deliver. Only stream-consuming pools get a
    # group; scheduler/jobs override run() and never read their stream.
    for pool in pools:
        worker_cls = POOLS.get(pool)
        if worker_cls is not None and worker_cls.run is StreamWorker.run:
            try:
                await bus.ensure_group(worker_cls.stream, worker_cls.group)
            except Exception:  # noqa: BLE001 — consume loop retries group creation
                logger.exception(
                    "workers.ensure_group_failed pool=%s stream=%s", pool, worker_cls.stream
                )
    relay = OutboxRelay(bus)
    tasks = [asyncio.create_task(relay.run(), name="outbox-relay")]
    workers: list = []
    # PP-OCR logical unit (app/workers/ocr): NOT a pool — no stream, no DB
    # claim connection, no public endpoint. Behind pp_ocr_enabled (default
    # off = not started, onnxruntime never imported, zero behaviour change).
    # When on, one niceness-lowered ONNX subprocess at concurrency 1 with a
    # bounded queue; its dispatcher deliberately stays OUT of `tasks` so an
    # OCR failure can never crash-loop the message/webhook pools.
    ocr_service: OcrService | None = None
    if get_settings().pp_ocr_enabled:
        ocr_service = OcrService(OcrConfig.from_settings(get_settings()))
        await ocr_service.start()
        set_ocr_service(ocr_service)
    # Pipecat voice unit (app/workers/voice): NOT a pool — no stream, no
    # public ingress; the API relays browser PCM over Redis pub/sub.
    # Only constructed when VOICE_RUNTIME=pipecat, so with the default
    # "off" (or the reversible "gpt_live") Pipecat is never imported in
    # this process. Like OCR it stays OUT of `tasks`: a voice failure
    # must never crash-loop the message/webhook pools.
    voice_service = None
    from app.modules.voice.runtime.selector import VoiceRuntime, resolve_voice_runtime

    try:
        voice_runtime = resolve_voice_runtime(get_settings())
    except Exception as exc:  # noqa: BLE001 - voice refuses, pools run
        logger.warning("workers.voice_runtime_invalid reason=%s", exc)
        voice_runtime = None
    if voice_runtime is VoiceRuntime.PIPECAT:
        voice_service = await _start_voice_unit(get_settings())
    try:
        for pool in pools:
            worker_cls = POOLS[pool]
            worker = worker_cls(bus)
            workers.append(worker)
            tasks.append(asyncio.create_task(worker.run(), name=pool))
        logger.info("workers.running pools=%s", pools)
        install_signal_handlers(stop)
        stop_task = asyncio.create_task(stop.wait(), name="shutdown-signal")
        # A crashed pool task fires FIRST_COMPLETED too: its exception is
        # re-raised below — crash-only supervision, the platform restarts.
        await asyncio.wait([*tasks, stop_task], return_when=asyncio.FIRST_COMPLETED)
        if stop.is_set():
            logger.info("workers.draining pools=%s grace_seconds=%s", pools, DRAIN_GRACE_SECONDS)
            for worker in workers:
                worker.stop()
            relay.stop()
            stop_wait = asyncio.create_task(asyncio.sleep(DRAIN_GRACE_SECONDS))
            await asyncio.wait([*tasks, stop_wait], timeout=DRAIN_GRACE_SECONDS)
            stop_wait.cancel()
        for task in tasks:
            if task.done() and not task.cancelled() and task.exception() is not None:
                raise task.exception()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if voice_service is not None:
            await voice_service.stop()
        if ocr_service is not None:
            set_ocr_service(None)
            await ocr_service.stop()
        await close_redis()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run worker pools")
    parser.add_argument(
        "pools",
        nargs="*",
        default=list(POOLS),
        help=f"pools to run (default: all of {', '.join(POOLS)})",
    )

    # P0-4 schema-skew gate: the workers service has NO pre-deploy (the api
    # service owns `alembic upgrade head`, and two concurrent runs would race
    # for the migration lock). A workers deploy that lands before the api's
    # pre-deploy used to boot new code against an old schema and crash every
    # pool on the first missing relation. Refusing here turns that skew into a
    # crash-loop with an actionable message instead. Kept in the process
    # entrypoint — not main() — because main() is the unit-tested orchestrator
    # that tests drive without a database.
    import sys

    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import get_settings
    from app.core.schema_guard import SchemaSkewError, assert_schema_current

    async def _schema_gate() -> None:
        engine = create_async_engine(
            get_settings().database_url,
            pool_pre_ping=True,
            connect_args={"statement_cache_size": 0},
        )
        try:
            await assert_schema_current(engine)
        finally:
            await engine.dispose()

    try:
        asyncio.run(_schema_gate())
    except SchemaSkewError as exc:
        sys.exit(f"workers refusing to start: {exc}")

    args = parser.parse_args()
    asyncio.run(main(args.pools))
