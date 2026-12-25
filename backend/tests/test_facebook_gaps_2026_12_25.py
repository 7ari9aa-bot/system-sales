"""Facebook gaps (2026-12-25): silent subscriptions, activity kinds, gateway paths."""

from __future__ import annotations

import pytest

from app.modules.conversations.gateway.facebook_pages import FacebookPagesClient
from app.modules.conversations.page_activity_service import KINDS, PageActivityService
from app.modules.customers.meta_oauth import _FACEBOOK_SUBSCRIBED_FIELDS

CREDS = {"page_access_token": "tok", "page_id": "111"}


def test_facebook_subscription_asks_for_ratings_live_and_videos():
    fields = set(_FACEBOOK_SUBSCRIBED_FIELDS.split(","))
    assert {"feed", "mention", "ratings", "live_videos", "videos"} <= fields


def test_activity_kinds_cover_rating_and_live():
    assert "rating" in KINDS and "live_video" in KINDS and "video" in KINDS


@pytest.mark.asyncio
async def test_record_changes_writes_rating_live_video(monkeypatch):
    written = []

    async def fake_record(session, tenant_id, **kw):
        written.append(kw)

    monkeypatch.setattr(PageActivityService, "record", staticmethod(fake_record))
    changes = [
        {"field": "ratings", "value": {"rating_id": "r1"}},
        {"field": "live_videos", "value": {"live_video_id": "lv1"}},
        {"field": "videos", "value": {"video_id": "v1"}},
    ]
    await PageActivityService.record_changes(None, None, channel="facebook", changes=changes)
    assert [w["kind"] for w in written] == ["rating", "live_video", "video"]
    assert [w["object_id"] for w in written] == ["r1", "lv1", "v1"]


class FakeGraph:
    def __init__(self):
        self.calls = []

    async def __call__(self, method, path, credentials, *, data=None, params=None, _client=None):
        self.calls.append((method, path, data or {}, params or {}))
        return {"id": "x1", "data": [{"id": "a1"}]}


@pytest.mark.asyncio
async def test_gateway_new_paths(monkeypatch):
    client = FacebookPagesClient()
    fake = FakeGraph()
    monkeypatch.setattr(client, "_graph", fake)
    await client.edit_comment(CREDS, "c1", "edited")
    await client.comment(CREDS, "p1", "", attachment_url="https://example.com/a.jpg")
    await client.set_blocked(CREDS, "123", True)
    await client.set_blocked(CREDS, "123", False)
    assert await client.create_album(CREDS, name="Winter") == "x1"
    await client.add_album_photo(CREDS, "alb1", photo_url="https://example.com/a.jpg")
    await client.create_live_video(CREDS, title="Live")
    await client.end_live_video(CREDS, "lv1")
    await client.set_profile_picture(CREDS, photo_url="https://example.com/a.jpg")
    await client.set_cover_photo(CREDS, photo_url="https://example.com/a.jpg")
    paths = [c[1] for c in fake.calls]
    assert "111/blocked" in paths and "111/albums" in paths and "111/live_videos" in paths
    assert "111/picture" in paths
    comment_call = fake.calls[1]
    assert comment_call[2]["attachment_url"] == "https://example.com/a.jpg"


@pytest.mark.asyncio
async def test_publish_backdated_and_targeting(monkeypatch):
    client = FacebookPagesClient()
    fake = FakeGraph()
    monkeypatch.setattr(client, "_graph", fake)
    await client.publish_post(
        CREDS,
        message="old",
        backdated_at=1700000000,
        targeting={"geo_locations": {"countries": ["EG"]}},
    )
    data = fake.calls[0][2]
    assert data["backdated_time"] == "1700000000"
    assert "EG" in data["targeting"]
    with pytest.raises(ValueError):
        await client.publish_post(CREDS, message="x", backdated_at=9999999999)
