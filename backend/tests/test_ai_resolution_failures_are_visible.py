"""A-05: a resolution failure must leave a line in the log, not vanish into a fallback.

`runtime.py` swallowed two failures with `except Exception: pass`:

* `_alias_for` — a registry failure became a silent "fast", so the shop paid for the cheap model
  and nobody could see why.
* the grounding lookup before the reply is checked — a registry hiccup silently switched OFF the
  check that every numeral in the reply traces to a tool fact.

Neither can fail closed (with no definition there is no flag to read, and a dead turn is worse than
a cheap one), so the fix is that they fail loudly. These tests make the registry raise and assert
the warning is what comes out.
"""

from __future__ import annotations

import logging

from app.modules.ai import runtime as rt
from app.modules.ai.core import registry as reg


class _Agent:
    id = "agent-1"
    kind = "sales_intelligence"
    model = "not-an-alias"


def test_a_failed_alias_lookup_is_logged_and_still_falls_back(caplog):
    original = reg.AgentRegistry.get_or_none

    def _boom(_kind):
        raise RuntimeError("registry unavailable")

    reg.AgentRegistry.get_or_none = staticmethod(_boom)
    try:
        with caplog.at_level(logging.WARNING, logger="app.modules.ai.runtime"):
            alias = rt.AgentRunner._alias_for(_Agent())
    finally:
        reg.AgentRegistry.get_or_none = original

    assert alias == "fast", "the fallback must still happen: a dead turn is worse than a cheap one"
    messages = [r.getMessage() for r in caplog.records]
    assert any("ai.alias_resolution_failed" in m for m in messages), messages
    assert any("sales_intelligence" in m for m in messages), messages
