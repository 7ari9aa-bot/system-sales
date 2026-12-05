"""Count SQL statements per dashboard read (dev-only helper).

Builds its own echoing engine from DATABASE_URL_APP, binds the perf tenant,
and calls the same service functions the dashboard endpoints call, counting
every statement. Run with the local DB up:

    ENVIRONMENT=local /tmp/bevenv/bin/python scripts/dev/count_queries.py
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

# NOTE: /tmp/bevenv has an editable install of sales_backend pointing at
# ANOTHER worktree (the identity team's). The worktree backend dir MUST come
# first on sys.path or `import app` silently resolves to that other checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db import bind_tenant

COUNTS: dict[str, int] = {}
TIMES: dict[str, list[float]] = {}


def _install_counter(engine) -> None:
    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001, ANN202
        context._perf_start = time.perf_counter()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001, ANN202
        key = statement.strip().split("\n")[0][:60]
        COUNTS[key] = COUNTS.get(key, 0) + 1
        TIMES.setdefault("all", []).append((time.perf_counter() - context._perf_start) * 1000)


async def main() -> int:
    settings = get_settings()
    engine = create_async_engine(settings.database_url_app, echo=False)
    _install_counter(engine)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    from app.modules.analytics import service as analytics_service
    from app.modules.marketing import analytics as marketing_analytics

    async with factory() as session:
        tenant_id = (
            await session.execute(sa.text("SELECT id FROM tenants WHERE slug = 'perf-store'"))
        ).scalar_one()
        await bind_tenant(session, tenant_id)
        now = datetime.now(UTC)
        since = now - timedelta(days=30)

        async def timed(label: str, coro):
            COUNTS.clear()
            TIMES.clear()
            start = time.perf_counter()
            result = await coro
            elapsed = (time.perf_counter() - start) * 1000
            total = sum(COUNTS.values())
            sql_ms = sum(TIMES.get("all", []))
            print(f"{label}: {total} statements, {elapsed:.0f}ms wall, {sql_ms:.0f}ms in SQL")
            for stmt, n in sorted(COUNTS.items(), key=lambda kv: -kv[1])[:12]:
                print(f"    x{n}  {stmt}")
            return result

        await marketing_analytics.dashboard_summary(session, tenant_id)  # warmup
        await timed(
            "dashboard_summary",
            marketing_analytics.dashboard_summary(session, tenant_id),
        )
        await timed(
            "revenue_summary",
            analytics_service.revenue_summary(session, tenant_id, since=since, until=now),
        )
        await timed(
            "daily_revenue_series",
            analytics_service.daily_revenue_series(session, tenant_id, since=since, until=now),
        )
        await timed(
            "stock_health",
            analytics_service.stock_health(session, tenant_id),
        )
    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
