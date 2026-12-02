"""The provider key's rate-limit window is learned, not discovered per call.

Production fact this pins: the Vercel AI gateway refuses a rate-limited key with 409 and
``x-ratelimit-reset``, while one assistant answer costs 1-3 calls. A shop asking three questions
inside a minute lost the third answer AFTER its tools had run. Waiting only inside the failing
call is not enough — the next call walks into the same closed window — so the reset is remembered
per key and the calls behind it wait instead of collecting another 409. A call that is not rate
limited must never wait, which is what the first test guards.
"""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from app.modules.ai import providers


@pytest.fixture(autouse=True)
def _clean_windows():
    providers.forget_key_windows()
    yield
    providers.forget_key_windows()


def test_a_healthy_key_never_waits():
    async def scenario():
        started = time.monotonic()
        assert await providers._wait_for_open_window("key-a", "model-x") is True
        return time.monotonic() - started

    assert asyncio.run(scenario()) < 0.1


def test_the_calls_behind_a_learned_window_wait_instead_of_asking_again():
    async def scenario():
        providers._remember_window("key-a", "model-x", 0.5)
        started = time.monotonic()
        allowed = await providers._wait_for_open_window("key-a", "model-x")
        return allowed, time.monotonic() - started

    allowed, waited = asyncio.run(scenario())
    assert allowed is True
    assert waited >= 0.4


def test_a_window_longer_than_a_reply_can_wait_is_refused():
    async def scenario():
        providers._remember_window("key-a", "model-x", providers._KEY_WINDOW_MAX_WAIT_SECONDS + 30)
        return await providers._wait_for_open_window("key-a", "model-x")

    assert asyncio.run(scenario()) is False


def test_keys_are_tracked_independently():
    async def scenario():
        providers._remember_window("key-a", "model-x", 30)
        return await providers._wait_for_open_window("key-b", "model-x")

    assert asyncio.run(scenario()) is True


def test_the_longest_window_wins():
    async def scenario():
        providers._remember_window("key-a", "model-x", 5)
        providers._remember_window("key-a", "model-x", 20)
        providers._remember_window("key-a", "model-x", 1)
        loop = asyncio.get_running_loop()
        return providers._KEY_WINDOW[("key-a", "model-x")] - loop.time()

    assert asyncio.run(scenario()) > 18


def test_the_reset_header_is_honoured_up_to_a_minute_and_refused_beyond():
    short = httpx.Response(409, headers={"x-ratelimit-reset": "42"})
    long = httpx.Response(409, headers={"x-ratelimit-reset": "120"})
    assert providers._rate_limit_wait(short) == 42.0
    assert providers._rate_limit_wait(long) is None


def test_a_reset_stated_with_its_unit_is_still_read():
    """The gateway really answers ``Retry-After: 60`` and ``X-Ratelimit-Reset-Requests: 60s``.

    The bare-number parser refused the suffixed form, fell back to its 2-second default, and the
    answer failed three attempts later — the production 409. Both spellings must mean 60.
    """
    suffixed = httpx.Response(429, headers={"x-ratelimit-reset": "60s"})
    spaced = httpx.Response(429, headers={"retry-after": " 30 "})
    assert providers._rate_limit_wait(suffixed) == 60.0
    assert providers._rate_limit_wait(spaced) == 30.0
