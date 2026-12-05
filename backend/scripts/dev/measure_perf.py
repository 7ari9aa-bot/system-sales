"""Measure hot endpoints against the local API (dev-only helper).

Logs in as the perf tenant owner, then times each endpoint N times and
reports median/p95 ms + response bytes. Run while the local uvicorn server
is up on :8000:

    ENVIRONMENT=local /tmp/bevenv/bin/python scripts/dev/measure_perf.py

Output is printed, not stored — copy the numbers into the perf report.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

BASE = "http://127.0.0.1:8000"
EMAIL = "perf@salesos-demo.com"
# Dev-only seed password, read from the environment — never commit a literal:
# the repo is public and the seed account exists only on the local perf DB.
PASSWORD = os.environ.get("PERF_SEED_PASSWORD")
if not PASSWORD:
    raise SystemExit("PERF_SEED_PASSWORD is not set")

ENDPOINTS = [
    ("dashboard", "/api/v1/analytics/dashboard"),
    ("overview-30d", "/api/v1/analytics/overview?days=30&timezone=Africa/Cairo"),
    (
        "overview-prev30d",
        "/api/v1/analytics/overview?days=30&timezone=Africa/Cairo"
        "&since=2026-10-06T00:00:00Z&until=2026-11-05T00:00:00Z",
    ),
    ("usage-summary", "/api/v1/ai/usage/summary"),
    ("approvals-pending", "/api/v1/ai/approvals?status=PENDING"),
    ("ai-agents", "/api/v1/ai/agents"),
    ("analytics-summary", "/api/v1/analytics/summary"),
    ("notifications-list", "/api/v1/notifications?limit=50"),
    ("notifications-unread", "/api/v1/notifications/unread-count"),
    ("notifications-summary", "/api/v1/notifications/summary"),
    ("inbox", "/api/v1/conversations/inbox?limit=20"),
    ("conversations", "/api/v1/conversations?limit=20"),
    ("orders", "/api/v1/orders?limit=20"),
    ("products", "/api/v1/products?limit=20"),
    ("customers", "/api/v1/customers?limit=20"),
    ("expenses", "/api/v1/expenses?limit=20"),
]

ROUNDS = 5


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=60.0, trust_env=False) as client:
        login = await client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
        print(f"login: {login.status_code}")
        if login.status_code != 200:
            print(login.text[:300])
            return 1
        # Sequential waterfall exactly as the dashboard does it today:
        # dashboard -> overview (needs dash timezone) -> previous window.
        t0 = time.perf_counter()
        await client.get("/api/v1/analytics/dashboard")
        t1 = time.perf_counter()
        await client.get("/api/v1/analytics/overview?days=30&timezone=Africa/Cairo")
        t2 = time.perf_counter()
        await client.get(ENDPOINTS[2][1])
        t3 = time.perf_counter()
        print(
            f"dashboard waterfall (sequential, 1st call): "
            f"dashboard={(t1 - t0) * 1000:.0f}ms overview={(t2 - t1) * 1000:.0f}ms "
            f"prev={(t3 - t2) * 1000:.0f}ms total={(t3 - t0) * 1000:.0f}ms"
        )
        # Parallel: the same three calls at once.
        t0 = time.perf_counter()
        await asyncio.gather(
            client.get("/api/v1/analytics/dashboard"),
            client.get("/api/v1/analytics/overview?days=30&timezone=Africa/Cairo"),
            client.get(ENDPOINTS[2][1]),
        )
        print(f"dashboard waterfall (parallel, warm): {(time.perf_counter() - t0) * 1000:.0f}ms")

        print(f"\n{'endpoint':<24} {'median':>8} {'p95':>8} {'bytes':>8} {'status':>6}")
        for label, path in ENDPOINTS:
            samples: list[float] = []
            size = 0
            status = 0
            for _ in range(ROUNDS):
                start = time.perf_counter()
                resp = await client.get(path)
                samples.append((time.perf_counter() - start) * 1000.0)
                size = len(resp.content)
                status = resp.status_code
            med = statistics.median(samples)
            p95 = sorted(samples)[min(len(samples) - 1, int(0.95 * len(samples)))]
            print(f"{label:<24} {med:8.0f} {p95:8.0f} {size:8d} {status:6d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
