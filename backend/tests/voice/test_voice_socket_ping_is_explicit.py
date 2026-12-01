"""The audio socket must notice a peer that is gone, and say how long it takes.

A tab that dies mid-call does not always send a FIN: a phone that changes network, a laptop that
sleeps, a NAT that forgets the mapping. The socket then sits half-open, the call keeps counting as
live, and nothing ever runs the teardown that announces ``media_lost``. The lease sweep closes the
session eventually, but the socket itself has to be the first to notice.

uvicorn answers this with a ping: it pings every ``ws_ping_interval`` and gives up
``ws_ping_timeout`` later. Both are defaults of the server, not of this app, so nothing in the code
said what the number was and an upgrade or a flag change could move it without a test turning red.
This guard pins the answer in the two places it can come from:

* the installed uvicorn's own defaults, which apply when the process is started without flags;
* the flags in ``infra/Dockerfile.backend``, which is what a container started from the image uses.

The value is deliberately the default 20s/20s: a dead peer is detected in at most 40s, which is
well inside the one-hour lease and short enough that a dropped call stops looking live quickly.
"""

from __future__ import annotations

import inspect
import pathlib

import uvicorn.config

#: The image's start command, relative to the backend package.
DOCKERFILE = pathlib.Path(__file__).resolve().parents[3] / "infra" / "Dockerfile.backend"

PING_INTERVAL = 20.0
PING_TIMEOUT = 20.0


def test_the_installed_server_defaults_still_detect_a_dead_peer() -> None:
    """A uvicorn upgrade that changes or disables the ping must fail here, not in production."""
    source = inspect.getsource(uvicorn.config.Config.__init__)
    assert f"ws_ping_interval: float | None = {PING_INTERVAL}" in source, (
        "uvicorn's default websocket ping interval moved; a half-open call would live longer than "
        "the value this review measured"
    )
    assert f"ws_ping_timeout: float | None = {PING_TIMEOUT}" in source, (
        "uvicorn's default websocket ping timeout moved"
    )


def test_the_image_passes_the_ping_flags_explicitly() -> None:
    """The container's start command names the value instead of inheriting it."""
    command = DOCKERFILE.read_text(encoding="utf-8")
    assert "--ws-ping-interval 20" in command, (
        "infra/Dockerfile.backend must pass --ws-ping-interval 20 so the detection window is "
        "explicit rather than inherited"
    )
    assert "--ws-ping-timeout 20" in command, (
        "infra/Dockerfile.backend must pass --ws-ping-timeout 20"
    )
    assert "--ws-ping-interval 0" not in command and "--ws-ping-timeout 0" not in command, (
        "zero disables the ping, which is exactly the half-open socket this guards against"
    )


def test_the_detection_window_is_shorter_than_the_lease() -> None:
    """Two clocks act on a dead call: the socket ping and the session lease.

    The socket must be the first to act, otherwise a call is closed as an expired lease before
    anything noticed its media was gone, and the reason recorded on the event is the wrong one.
    """
    from app.modules.voice.routers.sessions import LEASE_RENEW_EVERY

    detection_seconds = PING_INTERVAL + PING_TIMEOUT
    assert detection_seconds < LEASE_RENEW_EVERY.total_seconds(), (
        f"a dead socket is detected in {detection_seconds}s but the lease renews every "
        f"{LEASE_RENEW_EVERY.total_seconds()}s; the socket must notice first"
    )
