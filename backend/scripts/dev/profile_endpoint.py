"""Profile one dashboard HTTP call in-process (dev-only helper).

Mints a real access token via AuthService.login, then calls
GET /api/v1/analytics/dashboard through the ASGI app with cProfile on,
so the time outside the service functions (middleware, auth deps, rate
limiter, serialization) is visible. Run with the local DB + fake Redis up:

    ENVIRONMENT=local /tmp/bevenv/bin/python scripts/dev/profile_endpoint.py
"""

from __future__ import annotations

import asyncio
import cProfile
import io
import os
import pstats
import sys
import time
from pathlib import Path

# NOTE: /tmp/bevenv has an editable install of sales_backend pointing at
# ANOTHER worktree (the identity team's). The worktree backend dir MUST come
# first on sys.path or `import app` silently resolves to that other checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from app.core.config import get_settings
from app.core.db import get_sessionmaker

# Dev-only seed password, read from the environment — never commit a literal:
# the repo is public and this account exists only on the local perf DB.
SEED_PASSWORD = os.environ.get("PERF_SEED_PASSWORD")
if not SEED_PASSWORD:
    raise SystemExit("PERF_SEED_PASSWORD is not set")


async def _mint_token() -> str:
    from app.modules.identity.service import AuthService

    session_factory = get_sessionmaker()
    async with session_factory() as session:
        pair, _user, _tenant = await AuthService.login(
            session,
            email="perf@salesos-demo.com",
            password=SEED_PASSWORD,
            user_agent="perf-profile",
            ip="127.0.0.1",
        )
        return pair.access_token


async def main() -> int:
    _ = get_settings()
    token = await _mint_token()
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", trust_env=False
    ) as client:
        headers = {"Authorization": f"Bearer {token}"}
        warm = await client.get("/api/v1/analytics/dashboard", headers=headers)
        print(f"warmup: {warm.status_code} {len(warm.content)} bytes")
        for _ in range(3):
            start = time.perf_counter()
            resp = await client.get("/api/v1/analytics/dashboard", headers=headers)
            elapsed = (time.perf_counter() - start) * 1000
            print(f"in-process dashboard: {elapsed:.0f}ms {resp.status_code}")
        pr = cProfile.Profile()
        pr.enable()
        for _ in range(5):
            await client.get("/api/v1/analytics/dashboard", headers=headers)
        pr.disable()
        out = io.StringIO()
        ps = pstats.Stats(pr, stream=out).sort_stats("cumulative")
        ps.print_stats(28)
        print(out.getvalue())
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
