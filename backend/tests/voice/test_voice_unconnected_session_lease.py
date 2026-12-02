"""جلسة اتفتحت وما اتوصلش بسوكت مش مكالمة شغالة: لازم تسيب سقف المكالمات.

القياس على الإنتاج (2026-12-02): `voice.call_cap_reached tenant=… live=3` بعد تلات محاولات فتح
مكالمة من غير صوت — الجلسة بتتفتح بـPOST /sessions وبتفضل CONFIGURING بقدرة صلاحية ساعة كاملة،
فالسقف بيتحسب على جلسات ميتة وكل محاولة جديدة بترجع 429 لمدة ساعة. يعني زر المكالمة بيقول
«مش شغال» ومفيش حاجة في الواجهة تقدر تفكّه.

الإصلاح: القدرة بتتفتح بليز دقيقتين لحد ما السوكت يوصل، وأول (re)connect بيمدها لساعة. السقف
بقى بيعد اللي ليزه ساري بس.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from app.modules.voice.application.session_manager import (
    CONFIGURING_LEASE,
    LIVE_LEASE,
    InMemorySessionStore,
    VoiceSessionManager,
)
from app.modules.voice.domain.personas import PrincipalType
from app.modules.voice.security.capabilities import ChannelType

TENANT = uuid.uuid4()
USER = uuid.uuid4()


class _Clock:
    """A clock the test moves by hand: the lease is a duration, not a sleep."""

    def __init__(self, now: dt.datetime) -> None:
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now

    def advance(self, delta: dt.timedelta) -> None:
        self.now = self.now + delta


def _manager(clock):
    return VoiceSessionManager(InMemorySessionStore(), clock=clock)


async def _open(manager):
    return await manager.start(
        principal_type=PrincipalType.MERCHANT_USER,
        principal_id=USER,
        tenant_id=TENANT,
        held_scopes=frozenset({"assistant:use", "analytics:read"}),
        channel=ChannelType.WEB_VOICE,
    )


async def test_a_session_that_never_connected_stops_counting_after_the_short_lease():
    clock = _Clock(dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.UTC))
    manager = _manager(clock)

    await _open(manager)
    assert await manager.live_count(TENANT) == 1, "الجلسة الجديدة بتتحسب وهي بتتجهز"

    clock.advance(CONFIGURING_LEASE + dt.timedelta(seconds=1))
    assert await manager.live_count(TENANT) == 0, (
        "جلسة ما اتوصلش بسوكت لازم تسيب السقف بعد ليز التجهيز، مش تفضل ساعة"
    )


async def test_three_abandoned_attempts_do_not_block_the_fourth_call():
    """الحالة اللي المستخدم شافها: تلات محاولات فاشلة = 429 على كل محاولة بعدهم."""
    clock = _Clock(dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.UTC))
    manager = _manager(clock)

    for _ in range(3):
        await _open(manager)
    assert await manager.live_count(TENANT) == 3

    # Same shop, two minutes later, nobody ever spoke.
    clock.advance(CONFIGURING_LEASE + dt.timedelta(seconds=1))
    assert await manager.live_count(TENANT) == 0


async def test_a_connected_call_keeps_its_full_lease():
    now = dt.datetime(2026, 12, 2, 18, 0, tzinfo=dt.UTC)
    clock = _Clock(now)
    manager = _manager(clock)

    opened = await _open(manager)
    await manager.renew(opened.session_id)

    record = await manager._store.get(opened.session_id)
    assert record is not None
    assert record.capability.expires_at is not None
    assert record.capability.expires_at >= now + LIVE_LEASE - dt.timedelta(seconds=5), (
        "المكالمة اللي وصلت صوت لازم تاخد الليز الكامل مش ليز التجهيز"
    )
    clock.advance(dt.timedelta(minutes=30))
    assert await manager.live_count(TENANT) == 1, "المكالمة الشغالة لسه شغالة بعد نص ساعة"


@pytest.mark.parametrize("minutes", [0.5, 1.5])
async def test_the_short_lease_is_longer_than_any_real_connect(minutes: float):
    """التذكرة بتعيش 60 ثانية، فالليز لازم يعديها وإلا مكالمة حقيقية هتقع."""
    assert CONFIGURING_LEASE > dt.timedelta(minutes=minutes)
