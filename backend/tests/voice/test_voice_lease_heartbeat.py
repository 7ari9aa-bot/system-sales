"""الإيجار لازم يفضل حي طول ما السوكت مفتوح، مش طول ما المايك بيبعت.

النسخة الأولى كانت بتجدّد الإيجار من مسار الصوت. ده بيربط «المكالمة حية» بـpipeline المايك في
المتصفح: تبويب في الخلفية، شاشة موبايل مقفولة، أو مسار مايك انتهى — كلهم بيوقفوا الإطارات،
والمتصل اللي بيسمع بس بيبان زي تبويب ميت. السوكت هو الدليل، فالنبض بقى مؤقت جانب السوكت.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import pytest

from app.modules.voice.routers import sessions as voice_sessions


@pytest.mark.asyncio
async def test_the_heartbeat_renews_on_the_clock_not_on_audio(monkeypatch) -> None:
    """صفر إطارات صوت + سوكت مفتوح = الإيجار بيتجدد."""
    renewed: list[uuid.UUID] = []
    session_id = uuid.uuid4()

    async def fake_renew(target):
        renewed.append(target)

    monkeypatch.setattr(voice_sessions, "_renew_lease", fake_renew)
    monkeypatch.setattr(voice_sessions, "LEASE_RENEW_EVERY", dt.timedelta(seconds=0.01))

    task = asyncio.create_task(voice_sessions._lease_heartbeat(session_id))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(renewed) >= 2, "the lease is extended repeatedly while the socket lives"
    assert set(renewed) == {session_id}


def test_the_audio_path_no_longer_owns_the_lease() -> None:
    """لو التجديد رجع لمسار الصوت، نداء بصوت ساكت هيتقفل وهو شغال."""
    import inspect

    source = inspect.getsource(voice_sessions.stream_audio)

    assert "create_task(_lease_heartbeat(" in source, "the heartbeat must start with the socket"
    assert "heartbeat.cancel()" in source, "and it must be cancelled when the socket ends"
    assert "last_renewed" not in source, "renewal must not be gated on incoming audio frames"
