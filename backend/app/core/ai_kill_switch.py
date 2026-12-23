"""The v1 AI kill switch (AI_KILL_SWITCH), readable from any module.

The switch is the operator emergency stop for every LIVE AI surface:
gateway chat/embed calls and live voice sessions alike. Its check lived
in ``ai.budget``, which made voice import the ai module to ask whether
it may open a call — a cross-module edge for one settings flag. The flag
itself is config, so the question belongs in core; ``ai.budget`` keeps
its budget-flavoured error subclass for callers that already handle
budget exhaustion gracefully.
"""

from __future__ import annotations

import logging

from app.core.errors import AIKillSwitchError

logger = logging.getLogger(__name__)


def ai_kill_switch_engaged(settings=None) -> bool:
    """Whether AI_KILL_SWITCH stops every live (v1) model surface.

    Distinct from AI_V2_KILL_SWITCH, which only forces the off-by-default
    v2 flags off and never touched the live customer/owner agents or
    voice — an operator flipping it during a live incident stopped
    nothing that was actually answering customers.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    return bool(getattr(settings, "ai_kill_switch", False))


def enforce_ai_kill_switch(surface: str, settings=None) -> None:
    """Refuse a live model surface while the kill switch is engaged."""
    if ai_kill_switch_engaged(settings):
        logger.warning("ai.kill_switch engaged: %s refused", surface)
        raise AIKillSwitchError(
            "AI service is stopped by the operator kill switch",
            details={"reason": "kill_switch", "surface": surface},
        )
