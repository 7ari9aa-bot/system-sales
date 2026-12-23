"""Bounded tenant snapshot, prefetched while the owner is still speaking.

Why this exists (voice latency root, 2026-12-11): tools measured
150-466ms, but the model round that DECIDES to call them measured
5-10s, and a spoken turn paid it before any useful word. The design
big voice platforms ship (Sierra predictive prefetch, Intercom Fin
retrieval-before-generation) is to prepare a bounded, permission-scoped
picture of the tenant in parallel with speech/session start and let
the SAME strong brain answer from it when it suffices — removing a
whole model round instead of accelerating it.

Guardrails that keep this architecture, not a patch:
- generic for the tenant/session, never selected by question keywords;
- built from the same governed reads the tools run, same permissions;
- bounded headline state only, stamped ``as_of`` with period labels;
- tools stay offered: anything outside/stale/drill-down still reads
  live through them, and the model decides;
- no prewritten answers — facts only, the brain words every reply.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

#: Hard bound on what rides to the model: a snapshot that grows into a
#: database dump slows prefill and invites invented totals.
MAX_SNAPSHOT_CHARS = 6000


def _numbers_from(value: Any, out: set[str]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out.add(str(value))
        if isinstance(value, float) and value.is_integer():
            out.add(str(int(value)))
    elif isinstance(value, dict):
        for item in value.values():
            _numbers_from(item, out)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _numbers_from(item, out)


async def _filtered_data_status(si_tools, session, tenant_id):
    return si_tools._filter_data_status_sources(await si_tools._si_data_status(session, tenant_id))


async def build_snapshot(
    session,
    tenant_id: uuid.UUID,
    *,
    actor_permissions=None,
    user_id=None,
) -> tuple[str, tuple[str, ...]] | None:
    """(context text, measured numbers) or None when nothing may be read.

    Each read is permission-gated exactly as its tool is; a read the
    asker may not see is absent, never approximated. A failing read is
    dropped alone — preparation must never cost the turn.
    """
    from app.modules.ai.agents.sales_intelligence import tools as si_tools
    from app.modules.ai.agents.sales_intelligence.permissions import asking_with

    held = set(actor_permissions or ())
    reads: dict[str, Any] = {}

    # Read factories, not coroutines: each read must be able to run on
    # its own tenant-bound sibling session (an async session is not
    # concurrency-safe), exactly as the parallel tool round does.
    factories: list[tuple[str, Any]] = []
    # Money metrics need finance:read (the tool dispatcher's guard);
    # orders_count is a count, readable with analytics alone. With
    # neither permission the sales block is simply absent.
    if "finance:read" in held:
        factories.append(
            (
                "sales_today",
                lambda s: si_tools._several_metrics(
                    s,
                    tenant_id,
                    ["net_sales", "orders_count"],
                    mode="value",
                    days=1,
                    dimension="channel",
                    channel=None,
                ),
            )
        )
        factories.append(
            (
                "sales_last_30_days",
                lambda s: si_tools._several_metrics(
                    s,
                    tenant_id,
                    ["net_sales", "orders_count"],
                    mode="value",
                    days=30,
                    dimension="channel",
                    channel=None,
                ),
            )
        )
    if "inventory:read" in held:
        factories.append(("stock", lambda s: si_tools._si_stock_status(s, tenant_id, limit=10)))
    if "orders:read" in held:
        factories.append(
            (
                "top_products_last_30_days",
                lambda s: si_tools._si_top_products(s, tenant_id, days=30, limit=5),
            )
        )
    # Same per-source permission filter as the tool: the snapshot rides to
    # the model, so an unreadable source's existence/count/dates stay out.
    factories.append(
        (
            "data_status",
            lambda s: _filtered_data_status(si_tools, s, tenant_id),
        )
    )

    async def _guarded(name: str, coro) -> None:
        try:
            reads[name] = await coro
        except Exception:  # noqa: BLE001 - one read never costs the snapshot
            logger.debug("si.snapshot_read_failed read=%s", name, exc_info=True)

    with asking_with(actor_permissions, user_id=user_id):
        # Parallel on sibling sessions when the caller session is
        # engine-bound: serially the five reads were the warm's whole
        # wall time, and a delegation landing mid-warm heard the tail.
        # A connection-bound session (tests) stays serial.
        from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

        if isinstance(getattr(session, "bind", None), AsyncEngine) and len(factories) > 1:
            import asyncio

            from app.core.db import bind_tenant

            factory = async_sessionmaker(bind=session.bind, expire_on_commit=False)

            async def _one(name: str, make) -> None:
                async with factory() as sibling:
                    await bind_tenant(sibling, tenant_id)
                    await _guarded(name, make(sibling))

            await asyncio.gather(*(_one(name, make) for name, make in factories))
        else:
            for name, make in factories:
                await _guarded(name, make(session))

    if not reads:
        return None
    bounded: dict[str, Any] = {}
    for name, payload in reads.items():
        if not isinstance(payload, dict):
            continue
        block = {
            key: payload[key]
            for key in ("summary", "facts", "limitations", "warnings")
            if payload.get(key)
        }
        if name == "stock" and isinstance(block.get("summary"), dict):
            # Headline only: the full stock summary carries item/stagnant/
            # untracked lists that bloat the snapshot past its bound, and
            # the trim below then dropped the WHOLE stock block — low
            # stock, the headline the owner asks about, with it. Counts,
            # totals and the complete low list are the headline; the rest
            # is drill-down the tool still serves live.
            block["summary"] = {
                key: value
                for key, value in block["summary"].items()
                if key in ("counts", "total_units", "low_stock_by_product")
                or isinstance(value, (int, float, str))
            }
        bounded[name] = block
    if not bounded:
        return None
    snapshot = {
        "as_of": datetime.now(UTC).isoformat(),
        "note": (
            "Measured shop state prepared seconds ago from the same reads "
            "your tools run. Answer from it directly when it proves the "
            "question; call a tool for anything it does not cover, for "
            "drill-down, or when freshness matters. State the period each "
            "figure belongs to."
        ),
        **bounded,
    }
    text = json.dumps(snapshot, ensure_ascii=False, default=str)
    if len(text) > MAX_SNAPSHOT_CHARS:
        # Trim the bulkiest optional blocks first, never the sales head.
        for name in ("data_status", "top_products_last_30_days", "stock"):
            snapshot.pop(name, None)
            text = json.dumps(snapshot, ensure_ascii=False, default=str)
            if len(text) <= MAX_SNAPSHOT_CHARS:
                break
    if len(text) > MAX_SNAPSHOT_CHARS:
        # Still over: no snapshot beats a sliced one. Cutting the JSON
        # mid-structure handed the model malformed facts, and the number
        # allowlist below was built from the UNSLICED snapshot — figures
        # the model never saw were pre-approved for its answer.
        return None
    numbers: set[str] = set()
    _numbers_from(snapshot, numbers)
    return text, tuple(sorted(numbers))
