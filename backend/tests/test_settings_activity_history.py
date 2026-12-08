"""Activity log (سجل النشاط) reads the trail the redesign actually writes.

Regression: the redesign pages write tenant-scope keys through
POST /settings/bulk (-> tenant_settings_history), but the activity page
read GET /settings/workspace/history (workspace_settings_history — only
four workspace keys, never written by the redesign UI), so the log said
"no activity yet" after a whole session of real changes. The write side
always recorded; there was simply no route exposing the tenant trail.

GET /settings/history merges both trails and names the actor.
"""

from __future__ import annotations

import pytest

from tests.test_settings_phase3 import _client

pytestmark = pytest.mark.asyncio


async def test_bulk_settings_change_appears_in_activity_history(db, tenant_ctx) -> None:
    client = await _client(db, tenant_ctx, "owner")
    async with client:
        bulk = await client.post(
            "/api/v1/settings/bulk",
            json={"scope": "tenant", "settings": {"print.barcode_format": "ean13"}},
        )
        assert bulk.status_code == 200, bulk.text

        history = await client.get("/api/v1/settings/history", params={"limit": 50})
        assert history.status_code == 200, history.text
        rows = [r for r in history.json() if r["key"] == "print.barcode_format"]
        assert len(rows) == 1
        row = rows[0]
        assert row["new_value"] == "ean13"
        assert row["scope"] == "tenant"
        assert row["changed_by"] == str(tenant_ctx.user.id)
        # The actor is named, not a bare UUID.
        assert row["changed_by_name"]
        assert row["created_at"]


async def test_workspace_change_still_appears_in_activity_history(db, tenant_ctx) -> None:
    client = await _client(db, tenant_ctx, "owner")
    async with client:
        put = await client.put(
            "/api/v1/settings/workspace/business.vertical",
            json={"value": "apparel"},
        )
        assert put.status_code == 200, put.text
        history = await client.get("/api/v1/settings/history", params={"key": "business.vertical"})
        assert history.status_code == 200, history.text
        rows = history.json()
        assert len(rows) == 1
        assert rows[0]["scope"] == "workspace"
        assert rows[0]["new_value"] == "apparel"
