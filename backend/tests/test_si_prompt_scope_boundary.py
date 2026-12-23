"""chat-24: the assistant is told where its job ends.

A prompt is the only place this can be guaranteed without a live model call: the assistant answers
what the shop's own figures, stock, customers, the till and the spending say, and anything else
(a social post, a letter, code, a transfer) is refused in one sentence with the closest shop
question offered instead. The row in the scenario matrix stays "documented procedure" until a live
session exercises it; this guard keeps the instruction from disappearing in the meantime.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    # The guard follows the LATEST prompt migration, not the first one: a prompt edit ships as its
    # own migration, so pinning the original here compared today's text with a text production
    # left behind (it went red the moment the Net paragraph shipped, and stayed red).
    / "fe2026121604_si_prompt_analytics_contrast.py"
)


def test_the_prompt_states_what_the_assistant_does_not_do() -> None:
    prompt = SI_SYSTEM_PROMPT
    assert "Scope:" in prompt
    assert "not something you do" in prompt
    for example in ("letter", "code", "bank transfer"):
        assert example in prompt, f"the refusal does not name {example}"
    assert "offer the closest shop question" in prompt
    assert "Never pretend to do it" in prompt


def test_the_boundary_reaches_shops_that_already_have_the_agent() -> None:
    """The migration that carried this text to existing rows stays in step
    with the constant; the runtime now also composes the canonical base
    from the definition, so future edits reach shops without a migration."""
    spec = importlib.util.spec_from_file_location("si_scope_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "fe2026121604"
    assert module._NEW == SI_SYSTEM_PROMPT, "the migration text drifted from the constant"
    assert "Scope:" in module._OLD
    assert "main agent" in module._OLD
    assert "Scope:" in module._NEW
    assert "this shop only" in module._NEW
    assert module.down_revision == "fe2026121603"
