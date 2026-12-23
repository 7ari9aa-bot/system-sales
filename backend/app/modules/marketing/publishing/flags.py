"""Publish Gate flag: ``MARKETING_PUBLISH_GATE``, OFF by default.

Same contract as the v2 flags (``app.core.v2_flags``): ``off`` is zero
behaviour change and the kill switch, ``shadow`` schedules and runs
the fact re-check but never calls a platform adapter, ``on`` publishes
through the gate. An unrecognised value raises — a typo must never
silently mean off while an operator believes publishing is live, nor
silently mean on. The v2 global kill switch also forces this gate
off, so one env var stops every governed-execution surface.
"""

from __future__ import annotations

import logging
from enum import StrEnum

logger = logging.getLogger(__name__)


class PublishGateMode(StrEnum):
    OFF = "off"
    SHADOW = "shadow"
    ON = "on"


def publish_gate_mode(
    raw: str | None = None, *, kill_switch: bool | None = None
) -> PublishGateMode:
    """Resolve the flag. ``raw`` given (tests) wins for the flag value;
    else settings. The kill switch is consulted either way — an
    explicit ``raw`` must not bypass it (only an explicit
    ``kill_switch=`` states the switch outright)."""
    if kill_switch is None:
        from app.core.v2_flags import kill_switch_engaged

        kill_switch = kill_switch_engaged()
    if kill_switch:
        logger.warning("marketing.publish_gate kill switch engaged: forced off")
        return PublishGateMode.OFF
    if raw is None:
        from app.core.config import get_settings

        raw = get_settings().marketing_publish_gate
    mode = str(raw).strip().lower()
    try:
        return PublishGateMode(mode)
    except ValueError:
        raise ValueError(f"MARKETING_PUBLISH_GATE={raw!r} is not one of off|shadow|on") from None
