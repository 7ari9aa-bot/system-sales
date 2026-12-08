"""The bus stream field rename (fix #6) — fakeredis, no Postgres.

The field used to be called "id" and held a fresh uuid4 per XADD, which made
every audit re-find the C4 dedupe bug (dedupe keys on a per-publish random id).
It is now "transport_id"; the stable dedupe key is meta["outbox_id"], so this
rename must not change dedupe behaviour — only the field name. Readers keep a
fallback for entries written by a pre-rename relay mid-deploy.
"""

from __future__ import annotations

import json

import pytest
from fakeredis.aioredis import FakeRedis

from app.core.events.bus import RedisStreamsBus
from app.workers.inspector import _describe_entry


@pytest.fixture
def bus():
    return RedisStreamsBus(FakeRedis(decode_responses=True))


async def test_publish_writes_transport_id_not_id(bus):
    await bus.publish("test.events", {"a": 1}, {"tenant_id": "t"})
    entries = await bus._client.xrange("test.events")
    assert len(entries) == 1
    [(_entry_id, fields)] = entries
    assert "transport_id" in fields
    assert "id" not in fields
    assert fields["payload"] == json.dumps({"a": 1})


async def test_consume_maps_transport_id_to_event_id(bus):
    # Review-2 MED-2: groups are created at the tail ("$"), so the group
    # must exist before publishing (the worker entrypoint ensures groups
    # before starting the relay for exactly this reason).
    await bus.ensure_group("test.events", "g1")
    await bus.publish("test.events", {"a": 1}, {"tenant_id": "t"})
    events = []
    async for event in bus.consume("test.events", "g1", "c1", block_ms=1):
        events.append(event)
        break
    assert len(events) == 1
    entries = await bus._client.xrange("test.events")
    assert events[0].id == entries[0][1]["transport_id"]


async def test_consume_still_reads_a_pre_rename_entry(bus):
    await bus.ensure_group("legacy.events", "g1")
    await bus._client.xadd(
        "legacy.events",
        {"id": "legacy-uuid", "payload": "{}", "meta": "{}"},
    )
    events = []
    async for event in bus.consume("legacy.events", "g1", "c1", block_ms=1):
        events.append(event)
        break
    assert len(events) == 1
    assert events[0].id == "legacy-uuid"


def test_inspector_prefers_transport_id_and_falls_back_to_id():
    new = _describe_entry(
        "1-0",
        {"transport_id": "new-uuid", "payload": "{}", "meta": "{}"},
    )
    assert new["id"] == "new-uuid"
    old = _describe_entry("1-0", {"id": "old-uuid", "payload": "{}", "meta": "{}"})
    assert old["id"] == "old-uuid"
