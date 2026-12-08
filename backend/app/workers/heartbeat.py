"""Worker heartbeat files — the dead-man's switch for hung pools (F12).

A worker process that is alive but wedged (a handler that never returns, a
poll loop stuck on a lock) looks identical to a healthy one from the
platform's point of view: the process exists. Each pool therefore touches a
small file on every loop iteration; an external checker (platform health
probe, cron, operator) reads the file's age and alerts when it goes stale —
the same pattern Sidekiq/Healthchecks-style monitors use, because the
absence of a ping is the signal.

Writes are best-effort and atomic (tmp + rename): a heartbeat failure must
never take a pool down, and a reader must never see a half-written file.
Directory: ``WORKER_HEARTBEAT_DIR`` or ``/tmp/fihrist-workers``.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_DEFAULT_DIR = "/tmp/fihrist-workers"


def heartbeat_dir() -> Path:
    return Path(os.environ.get("WORKER_HEARTBEAT_DIR") or _DEFAULT_DIR)


def _path(name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    return heartbeat_dir() / f"{safe}.heartbeat"


def write_heartbeat(name: str) -> None:
    """Record "pool ``name`` completed a loop iteration just now"."""
    try:
        directory = heartbeat_dir()
        directory.mkdir(parents=True, exist_ok=True)
        target = _path(name)
        tmp = target.with_suffix(f".tmp{os.getpid()}")
        tmp.write_text(f"{time.time():.3f} pid={os.getpid()}\n", encoding="utf-8")
        tmp.replace(target)
    except Exception:  # noqa: BLE001 — observability must never break work
        logger.debug("worker.heartbeat_write_failed name=%s", name, exc_info=True)


def heartbeat_age_seconds(name: str) -> float | None:
    """Seconds since pool ``name`` last beat, or None if it never has."""
    try:
        mtime = _path(name).stat().st_mtime
    except OSError:
        return None
    return max(0.0, time.time() - mtime)
