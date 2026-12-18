"""PP-OCR service: the logical OCR unit inside the ``system-workers`` process.

Topology (HAMED's constraint: no third service, no plan upgrade): the
workers process hosts this service; inference runs in ONE child subprocess
(``app.workers.ocr.engine``, ONNX Runtime only — never the full Paddle
stack) inside the same 0.2 vCPU / 512 MB container. Messages and webhooks
outrank OCR by construction:

- **Concurrency 1, threads 1.** One dispatcher task, one engine child,
  ``intra_op_num_threads=1`` in the child. OCR can never fan out.
- **Lower priority.** The child ``nice``\\ s itself (+10) so the scheduler
  prefers the pools' work whenever both want the 0.2 vCPU.
- **Bounded queue + backpressure.** ``submit`` never waits for room: a full
  queue raises :class:`OcrQueueFull` immediately. OCR work is droppable;
  message/webhook work is not.
- **Memory headroom gate.** Before spawning the child the service reads the
  cgroup memory counters; if free headroom is under the configured floor it
  refuses with :class:`OcrUnavailable` instead of risking an OOM kill that
  would take the message pools down with it. The child additionally caps
  its own address space (``RLIMIT_AS``) and exits after an idle window so
  its ~150 MB returns to the container between bursts.
- **Deadline per job.** Queue wait + inference share one deadline; expiry
  kills and recycles the child (a wedged inference cannot hold the unit).
- **Fingerprint cache.** SHA-256 of the image bytes (+ options) → evidence,
  bounded LRU with TTL; identical images (the same label forwarded twice)
  never re-run inference. Concurrent duplicates share one job.
- **Flag off by default.** ``pp_ocr_enabled`` false = the service is not
  started, no child exists, ``submit`` raises :class:`OcrDisabled`, and
  onnxruntime is never imported by the parent process.
- **No secrets in the child.** The engine gets an allowlisted environment
  (no database/Redis/provider credentials) — it only reads image bytes on
  stdin and writes evidence JSON on stdout. There is no public endpoint;
  the only caller surface is :meth:`OcrService.submit` in-process.

The event loop never blocks on inference: all child I/O is asyncio streams,
so pool handlers and the outbox relay keep running while OCR thinks.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import struct
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from app.workers.ocr.contracts import (
    OcrDisabled,
    OcrError,
    OcrEvidence,
    OcrInvalidImage,
    OcrLine,
    OcrQueueFull,
    OcrTimeout,
    OcrUnavailable,
)
from app.workers.ocr.manifest import ARTIFACTS, DEFAULT_MODEL_DIR, MODEL_NAME

logger = logging.getLogger(__name__)

_HEADER = struct.Struct(">I")  # 4-byte big-endian frame length
_MAX_FRAME_BYTES = 4 * 1024 * 1024  # evidence JSON is small; anything bigger is a bug


@dataclass(frozen=True)
class OcrConfig:
    """Bounds for the unit. Defaults are sized for 0.2 vCPU / 512 MB shared
    with the message/webhook pools (workers peak ~259 MB without OCR)."""

    enabled: bool = False
    model_dir: str = DEFAULT_MODEL_DIR
    #: Jobs allowed to WAIT (plus the one running). Small on purpose:
    #: backpressure beats a long tail of stale OCR.
    queue_max: int = 4
    #: One deadline covering queue wait + inference.
    timeout_seconds: float = 60.0
    cache_entries: int = 32
    cache_ttl_seconds: float = 3600.0
    max_image_bytes: int = 8 * 1024 * 1024
    #: Child address-space cap (RLIMIT_AS). Virtual, not RSS: ONNX Runtime
    #: maps libraries/models, so this sits well above the child's RSS while
    #: still bounding a runaway allocation. 0 disables (tests only).
    child_memory_limit_mb: int = 512
    #: Refuse to spawn unless the cgroup has at least this much free.
    min_free_memory_mb: int = 192
    #: Child exits after this long idle, returning its memory.
    idle_exit_seconds: float = 60.0
    #: Detector long-side cap. The model's inference.yml says 960, but at
    #: 960 a 20-line page peaked child RSS ~256 MB; 736 measured ~187 MB
    #: with the same lines read (docs/PP_OCR_WORKERS.md). 512 MB is shared.
    det_long_side: int = 736
    #: Recycle the child after a job if its RSS exceeds this, returning the
    #: memory to the container instead of holding a peak. 0 disables.
    child_rss_recycle_mb: int = 224
    #: Lines below this CTC confidence are dropped as noise.
    min_confidence: float = 0.3
    #: Scheduling priority given up by the child (higher = nicer).
    nice: int = 10

    def __post_init__(self) -> None:
        bounds = [
            ("queue_max", self.queue_max, 1, 64),
            ("timeout_seconds", self.timeout_seconds, 1.0, 600.0),
            ("cache_entries", self.cache_entries, 0, 512),
            ("max_image_bytes", self.max_image_bytes, 1024, 32 * 1024 * 1024),
            ("child_memory_limit_mb", self.child_memory_limit_mb, 0, 4096),
            ("min_free_memory_mb", self.min_free_memory_mb, 0, 4096),
            ("idle_exit_seconds", self.idle_exit_seconds, 1.0, 3600.0),
            ("det_long_side", self.det_long_side, 320, 1280),
            ("child_rss_recycle_mb", self.child_rss_recycle_mb, 0, 4096),
            ("min_confidence", self.min_confidence, 0.0, 1.0),
            ("nice", self.nice, 0, 19),
        ]
        for name, value, low, high in bounds:
            if not low <= value <= high:
                raise ValueError(f"pp_ocr {name}={value} outside [{low}, {high}]")

    @classmethod
    def from_settings(cls, settings: Any) -> OcrConfig:
        return cls(
            enabled=bool(settings.pp_ocr_enabled),
            model_dir=str(settings.pp_ocr_model_dir),
            queue_max=int(settings.pp_ocr_queue_max),
            timeout_seconds=float(settings.pp_ocr_timeout_seconds),
            cache_entries=int(settings.pp_ocr_cache_entries),
            max_image_bytes=int(settings.pp_ocr_max_image_bytes),
            child_memory_limit_mb=int(settings.pp_ocr_child_memory_limit_mb),
            min_free_memory_mb=int(settings.pp_ocr_min_free_memory_mb),
            idle_exit_seconds=float(settings.pp_ocr_idle_exit_seconds),
            det_long_side=int(settings.pp_ocr_det_long_side),
        )


@dataclass
class _Job:
    fingerprint: str
    image_bytes: bytes
    deadline: float  # monotonic
    future: asyncio.Future[OcrEvidence]


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@dataclass(frozen=True)
class CgroupMemory:
    """One cgroup memory reading, in MiB.

    ``free_mb`` is measured against the *working set*
    (``current - inactive_file``), the same definition Kubernetes /
    cAdvisor use for container memory usage. ``memory.current`` alone
    counts reclaimable page cache as used: importing a large native
    stack (Pipecat + onnxruntime) fills the cache with library and
    model pages the kernel drops under pressure, so ``limit - current``
    collapses toward zero on a box whose anonymous memory is nowhere
    near the limit — and a gate reading it refuses work that fits
    (2026-12-18: a voice call passed the 192 MB pre-build floor, then
    "lost" over 128 MB during the cold build and was refused
    post-build while the platform reported ~52% memory use).
    Inactive file cache is the part the kernel reclaims first, so it
    is headroom, not usage. Active file pages stay counted — the
    conservative side.
    """

    limit_mb: float
    current_mb: float
    inactive_file_mb: float
    working_set_mb: float
    free_mb: float
    process_rss_mb: float | None

    def describe(self) -> str:
        rss = f"{self.process_rss_mb:.0f}" if self.process_rss_mb is not None else "unknown"
        return (
            f"limit_mb={self.limit_mb:.0f} current_mb={self.current_mb:.0f} "
            f"inactive_file_mb={self.inactive_file_mb:.0f} "
            f"working_set_mb={self.working_set_mb:.0f} free_mb={self.free_mb:.0f} "
            f"process_rss_mb={rss}"
        )


def _process_rss_mb(status_path: Path = Path("/proc/self/status")) -> float | None:
    try:
        for line in status_path.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _stat_value_mb(stat_path: Path, key: str) -> float:
    """One ``memory.stat`` counter in MiB; 0 when unreadable.

    A missing stat file must not invent headroom: inactive cache is
    then counted as usage, exactly the pre-fix reading.
    """
    try:
        for line in stat_path.read_text().splitlines():
            name, _, value = line.partition(" ")
            if name == key:
                return int(value) / (1024 * 1024)
    except (OSError, ValueError):
        return 0.0
    return 0.0


def cgroup_memory_snapshot(
    root: Path = Path("/sys/fs/cgroup"),
    *,
    status_path: Path = Path("/proc/self/status"),
) -> CgroupMemory | None:
    """The cgroup memory reading, or None when unbounded/unknown.

    Reads cgroup v2 (``memory.max``/``memory.current``/``memory.stat``)
    with a v1 fallback (``memory.limit_in_bytes`` /
    ``memory.usage_in_bytes`` / ``total_inactive_file``).
    """
    layouts = (
        (root / "memory.max", root / "memory.current", root / "memory.stat", "inactive_file"),
        (
            root / "memory" / "memory.limit_in_bytes",
            root / "memory" / "memory.usage_in_bytes",
            root / "memory" / "memory.stat",
            "total_inactive_file",
        ),
    )
    for max_path, cur_path, stat_path, inactive_key in layouts:
        try:
            raw_max = max_path.read_text().strip()
            if raw_max == "max":
                return None
            limit = int(raw_max)
            if limit >= 1 << 60:  # v1 "unlimited" sentinel territory
                return None
            current = int(cur_path.read_text().strip())
        except (OSError, ValueError):
            continue
        limit_mb = limit / (1024 * 1024)
        current_mb = current / (1024 * 1024)
        inactive_mb = min(_stat_value_mb(stat_path, inactive_key), current_mb)
        working_set_mb = max(0.0, current_mb - inactive_mb)
        return CgroupMemory(
            limit_mb=limit_mb,
            current_mb=current_mb,
            inactive_file_mb=inactive_mb,
            working_set_mb=working_set_mb,
            free_mb=max(0.0, limit_mb - working_set_mb),
            process_rss_mb=_process_rss_mb(status_path),
        )
    return None


def cgroup_free_memory_mb() -> float | None:
    """Free working-set memory under the cgroup limit.

    None when unbounded/unknown. For OCR that means "do not gate" —
    the child's own rlimit still applies; the voice unit treats
    unknown as a refusal of its own.
    """
    snapshot = cgroup_memory_snapshot()
    return snapshot.free_mb if snapshot is not None else None


class OcrService:
    """Async front door to the OCR engine subprocess. One per workers process."""

    def __init__(
        self,
        config: OcrConfig,
        *,
        engine_command: list[str] | None = None,
        free_memory_mb: Any = cgroup_free_memory_mb,
    ) -> None:
        self._config = config
        # Tests inject a fake engine speaking the same frame protocol.
        self._engine_command = engine_command
        self._free_memory_mb = free_memory_mb
        self._queue: asyncio.Queue[_Job] = asyncio.Queue(maxsize=config.queue_max)
        self._cache: OrderedDict[str, tuple[float, OcrEvidence]] = OrderedDict()
        self._inflight: dict[str, asyncio.Future[OcrEvidence]] = {}
        self._dispatcher: asyncio.Task[None] | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._models_present = False
        self._stopping = False
        self._stats = {
            "submitted": 0,
            "completed": 0,
            "cache_hits": 0,
            "queue_full": 0,
            "timeouts": 0,
            "memory_rejected": 0,
            "engine_spawns": 0,
            "engine_failures": 0,
            "engine_recycles": 0,
        }

    # -- lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        """Start the dispatcher. Never raises for missing models: OCR is the
        lowest-priority unit and must not take the workers process down —
        it logs loudly and ``submit`` refuses until models appear."""
        if not self._config.enabled:
            logger.info("pp_ocr.disabled flag=pp_ocr_enabled")
            return
        self._models_present = self._check_models()
        if not self._models_present:
            logger.error(
                "pp_ocr.models_missing dir=%s — OCR unavailable until the image "
                "build fetches them (scripts/fetch_pp_ocr_models.py)",
                self._config.model_dir,
            )
        self._dispatcher = asyncio.create_task(self._dispatch_loop(), name="pp-ocr-dispatcher")
        logger.info(
            "pp_ocr.started queue_max=%s timeout=%ss det_long_side=%s models_present=%s",
            self._config.queue_max,
            self._config.timeout_seconds,
            self._config.det_long_side,
            self._models_present,
        )

    async def stop(self) -> None:
        self._stopping = True
        if self._dispatcher is not None:
            self._dispatcher.cancel()
            try:
                await self._dispatcher
            except asyncio.CancelledError:
                pass
            self._dispatcher = None
        while not self._queue.empty():
            job = self._queue.get_nowait()
            if not job.future.done():
                job.future.set_exception(OcrUnavailable("ocr service stopping"))
        await self._kill_engine()

    def _check_models(self) -> bool:
        if self._engine_command is not None:
            return True  # injected engine (tests) brings its own models
        base = Path(self._config.model_dir)
        return all((base / artifact.relative_path).is_file() for artifact in ARTIFACTS)

    # -- caller surface ------------------------------------------------------

    async def submit(self, image_bytes: bytes) -> OcrEvidence:
        """Read one image. Raises OcrDisabled/OcrQueueFull/OcrTimeout/
        OcrUnavailable/OcrInvalidImage — callers degrade, never block."""
        if not self._config.enabled:
            raise OcrDisabled("pp_ocr_enabled is off")
        if self._dispatcher is None:
            raise OcrUnavailable("ocr service not started")
        if not image_bytes:
            raise OcrInvalidImage("empty image")
        if len(image_bytes) > self._config.max_image_bytes:
            raise OcrInvalidImage(
                f"image {len(image_bytes)} bytes exceeds cap {self._config.max_image_bytes}"
            )
        fingerprint = hashlib.sha256(image_bytes).hexdigest()
        cached = self._cache_get(fingerprint)
        if cached is not None:
            self._stats["cache_hits"] += 1
            return replace(cached, cached=True)
        shared = self._inflight.get(fingerprint)
        if shared is not None:
            self._stats["cache_hits"] += 1
            return await asyncio.shield(shared)
        loop = asyncio.get_running_loop()
        job = _Job(
            fingerprint=fingerprint,
            image_bytes=image_bytes,
            deadline=loop.time() + self._config.timeout_seconds,
            future=loop.create_future(),
        )
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            self._stats["queue_full"] += 1
            raise OcrQueueFull(
                f"ocr queue full ({self._config.queue_max} waiting); "
                "messages/webhooks keep priority — retry later or drop"
            ) from None
        self._stats["submitted"] += 1
        self._inflight[fingerprint] = job.future
        try:
            # Shielded: a caller cancelling must not cancel the shared job
            # other duplicate submitters are waiting on; the dispatcher's
            # deadline is what bounds the work.
            return await asyncio.shield(job.future)
        finally:
            if self._inflight.get(fingerprint) is job.future:
                del self._inflight[fingerprint]

    def stats(self) -> dict[str, Any]:
        return {
            **self._stats,
            "enabled": self._config.enabled,
            "models_present": self._models_present,
            "queue_depth": self._queue.qsize(),
            "cache_size": len(self._cache),
            "engine_running": self._proc is not None
            and self._proc.returncode is None
            and _pid_exists(self._proc.pid),
        }

    # -- dispatcher ----------------------------------------------------------

    async def _dispatch_loop(self) -> None:
        while not self._stopping:
            job = await self._queue.get()
            try:
                await self._run_job(job)
            except Exception:  # noqa: BLE001 — dispatcher must survive any job
                logger.exception("pp_ocr.dispatcher_job_crashed")
                if not job.future.done():
                    job.future.set_exception(OcrUnavailable("ocr dispatcher error"))
            finally:
                self._queue.task_done()

    async def _run_job(self, job: _Job) -> None:
        if job.future.done():
            return
        cached = self._cache_get(job.fingerprint)
        if cached is not None:
            self._stats["cache_hits"] += 1
            job.future.set_result(replace(cached, cached=True))
            return
        remaining = job.deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            self._stats["timeouts"] += 1
            job.future.set_exception(OcrTimeout("ocr deadline expired while queued"))
            return
        if not self._models_present:
            # Re-check: an operator may have fetched models after start.
            self._models_present = self._check_models()
            if not self._models_present:
                job.future.set_exception(
                    OcrUnavailable(f"pp-ocr models missing under {self._config.model_dir}")
                )
                return
        try:
            evidence = await asyncio.wait_for(self._infer(job), timeout=remaining)
        except TimeoutError:
            self._stats["timeouts"] += 1
            await self._kill_engine()  # wedged inference: recycle the child
            if not job.future.done():
                job.future.set_exception(
                    OcrTimeout(f"ocr exceeded {self._config.timeout_seconds}s deadline")
                )
            return
        except OcrError as exc:
            if not job.future.done():
                job.future.set_exception(exc)
            return
        self._stats["completed"] += 1
        self._cache_put(job.fingerprint, evidence)
        if not job.future.done():
            job.future.set_result(evidence)
        await self._recycle_engine_if_bloated()

    async def _recycle_engine_if_bloated(self) -> None:
        """Return a peak-RSS child's memory to the container. The next job
        respawns (model load ~0.5 CPU-s) — cheaper than holding ~200 MB
        beside the message pools between bursts."""
        limit = self._config.child_rss_recycle_mb
        if limit <= 0 or self._proc is None or self._proc.returncode is not None:
            return
        try:
            status = Path(f"/proc/{self._proc.pid}/status").read_text()
        except OSError:
            return
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                rss_mb = int(line.split()[1]) / 1024
                if rss_mb > limit:
                    logger.info("pp_ocr.engine_recycle rss_mb=%.0f limit_mb=%s", rss_mb, limit)
                    self._stats["engine_recycles"] += 1
                    await self._kill_engine()
                return

    async def _infer(self, job: _Job) -> OcrEvidence:
        proc = await self._ensure_engine()
        header = json.dumps(
            {
                "id": job.fingerprint,
                "image_len": len(job.image_bytes),
                "det_long_side": self._config.det_long_side,
                "min_confidence": self._config.min_confidence,
            }
        ).encode()
        assert proc.stdin is not None and proc.stdout is not None
        try:
            proc.stdin.write(_HEADER.pack(len(header)) + header + job.image_bytes)
            await proc.stdin.drain()
            raw_len = await proc.stdout.readexactly(_HEADER.size)
            (frame_len,) = _HEADER.unpack(raw_len)
            if frame_len > _MAX_FRAME_BYTES:
                raise OcrUnavailable(f"ocr engine frame too large: {frame_len}")
            payload = json.loads(await proc.stdout.readexactly(frame_len))
        except (ConnectionError, asyncio.IncompleteReadError, json.JSONDecodeError) as exc:
            self._stats["engine_failures"] += 1
            await self._kill_engine()
            raise OcrUnavailable(f"ocr engine died mid-job: {exc}") from exc
        if not payload.get("ok"):
            error_type = payload.get("error_type", "engine_error")
            message = str(payload.get("message", "ocr engine error"))[:500]
            if error_type == "invalid_image":
                raise OcrInvalidImage(message)
            self._stats["engine_failures"] += 1
            raise OcrUnavailable(message)
        lines = tuple(
            OcrLine(
                text=str(line["text"]),
                confidence=float(line["confidence"]),
                box=tuple((float(x), float(y)) for x, y in line["box"]),  # type: ignore[arg-type]
                box_score=float(line["box_score"]),
            )
            for line in payload["lines"]
        )
        return OcrEvidence(
            lines=lines,
            image_sha256=job.fingerprint,
            model_name=str(payload.get("model_name", MODEL_NAME)),
            elapsed_ms=float(payload.get("elapsed_ms", 0.0)),
        )

    # -- engine subprocess ---------------------------------------------------

    async def _ensure_engine(self) -> asyncio.subprocess.Process:
        if self._proc is not None and await self._engine_alive(self._proc):
            return self._proc
        self._proc = None  # idle-exited or died: respawn below, never write to a corpse
        free_mb = self._free_memory_mb()
        if free_mb is not None and free_mb < self._config.min_free_memory_mb:
            self._stats["memory_rejected"] += 1
            raise OcrUnavailable(
                f"insufficient memory headroom for ocr engine: {free_mb:.0f} MB free "
                f"< {self._config.min_free_memory_mb} MB floor; "
                "message/webhook pools keep the container"
            )
        command = self._engine_command or [
            sys.executable,
            "-m",
            "app.workers.ocr.engine",
            "--model-dir",
            self._config.model_dir,
            "--memory-limit-mb",
            str(self._config.child_memory_limit_mb),
            "--nice",
            str(self._config.nice),
            "--idle-exit-seconds",
            str(self._config.idle_exit_seconds),
        ]
        # Allowlisted environment: the child parses untrusted images, so it
        # gets no database/Redis/provider secrets to leak or abuse.
        backend_root = str(Path(__file__).resolve().parents[3])
        env = {
            key: os.environ[key]
            for key in ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT")
            if key in os.environ
        }
        # PYTHONPATH is operator-controlled, not a secret; preserving it
        # lets dev/test installs (ocr extra outside site-packages) work.
        inherited_pythonpath = os.environ.get("PYTHONPATH", "")
        env.update(
            {
                "PYTHONPATH": os.pathsep.join(
                    part for part in (backend_root, inherited_pythonpath) if part
                ),
                "PYTHONUNBUFFERED": "1",
                "OMP_THREAD_LIMIT": "1",
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
                "NUMEXPR_NUM_THREADS": "1",
            }
        )
        self._proc = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            cwd=backend_root,
        )
        self._stats["engine_spawns"] += 1
        self._stderr_task = asyncio.create_task(self._drain_stderr(self._proc))
        logger.info("pp_ocr.engine_spawned pid=%s", self._proc.pid)
        return self._proc

    @staticmethod
    async def _engine_alive(proc: asyncio.subprocess.Process) -> bool:
        """``returncode`` alone goes stale: nothing polls the child between
        jobs, so an idle-exited engine still looks alive until a write hits
        the closed pipe. A zero-timeout wait forces the transport to reap."""
        if proc.returncode is not None:
            return False
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=0)
        except TimeoutError:
            return True
        return False

    async def _drain_stderr(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        try:
            async for raw in proc.stderr:
                logger.info("pp_ocr.engine %s", raw.decode(errors="replace").rstrip()[:500])
        except Exception:  # noqa: BLE001 — logging must never break the unit
            pass

    async def _kill_engine(self) -> None:
        proc, self._proc = self._proc, None
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            self._stderr_task = None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except (ProcessLookupError, TimeoutError):
            pass

    # -- cache -----------------------------------------------------------------

    def _cache_get(self, fingerprint: str) -> OcrEvidence | None:
        if self._config.cache_entries == 0:
            return None
        entry = self._cache.get(fingerprint)
        if entry is None:
            return None
        stored_at, evidence = entry
        if time.monotonic() - stored_at > self._config.cache_ttl_seconds:
            del self._cache[fingerprint]
            return None
        self._cache.move_to_end(fingerprint)
        return evidence

    def _cache_put(self, fingerprint: str, evidence: OcrEvidence) -> None:
        if self._config.cache_entries == 0:
            return
        self._cache[fingerprint] = (time.monotonic(), evidence)
        self._cache.move_to_end(fingerprint)
        while len(self._cache) > self._config.cache_entries:
            self._cache.popitem(last=False)


# One service per workers process, registered by app.workers.run when the
# flag is on. Future in-process callers (assistant/marketing workers) fetch
# it here; with the flag off this stays None and OCR does not exist.
_service: OcrService | None = None


def set_ocr_service(service: OcrService | None) -> None:
    global _service
    _service = service


def get_ocr_service() -> OcrService | None:
    return _service
