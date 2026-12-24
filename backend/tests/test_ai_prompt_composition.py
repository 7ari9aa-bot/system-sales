"""Two-prompt composition (pure, no DB) — the base rules and the store voice.

The runtime composes base FIRST, persona LAST, and either half may be
empty — the composition is the only place they meet. These cases use a
non-canonical kind, whose stored ``system_prompt`` IS its base; a canonical
kind's base comes from the current definition instead (tenant suffix
preserved), pinned in ``test_agentic_batch_a_fixes.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.modules.ai.runtime import AgentRunner


def _agent(**overrides) -> SimpleNamespace:
    fields = dict(
        kind="merchant",
        system_prompt="القواعد الأساسية: ممنوع البيع.",
        persona_prompt=None,
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_base_only_when_persona_is_absent():
    assert AgentRunner._compose_system_content(_agent()) == "القواعد الأساسية: ممنوع البيع."


def test_persona_composes_after_the_base():
    agent = _agent(persona_prompt="اسمك سارة، بتعمل في محل توت أطفال، كلامك خفيف.")
    composed = AgentRunner._compose_system_content(agent)
    assert composed.startswith("القواعد الأساسية: ممنوع البيع.")
    assert composed.endswith("اسمك سارة، بتعمل في محل توت أطفال، كلامك خفيف.")
    assert "\n\n" in composed


def test_whitespace_persona_is_treated_as_absent():
    agent = _agent(persona_prompt="   \n  ")
    assert AgentRunner._compose_system_content(agent) == "القواعد الأساسية: ممنوع البيع."


def test_base_and_persona_are_both_stripped():
    agent = _agent(system_prompt="  قواعد  ", persona_prompt="  شخصية  ")
    assert AgentRunner._compose_system_content(agent) == "قواعد\n\nشخصية"


# ---- the style directive: a fixed line from the server, after the base and the persona ----------


def test_no_directive_leaves_the_composition_byte_for_byte_as_it_was():
    # every agent that never passes one (the customer agent, all of them today) is unchanged
    for persona in (None, "", "   ", "شخصية"):
        agent = _agent(persona_prompt=persona)
        assert AgentRunner._compose_system_content(
            agent, None, style_directive=None
        ) == AgentRunner._compose_system_content(agent)
        assert AgentRunner._compose_system_content(
            agent, None, style_directive="  "
        ) == AgentRunner._compose_system_content(agent)


def test_the_directive_rides_last_after_base_and_persona():
    agent = _agent(persona_prompt="اسمك سارة.")
    composed = AgentRunner._compose_system_content(agent, None, style_directive="رد بالمصري.")
    assert composed == "القواعد الأساسية: ممنوع البيع.\n\nاسمك سارة.\n\nرد بالمصري."
    assert composed.index("القواعد") < composed.index("سارة") < composed.index("بالمصري")


def test_the_directive_works_with_no_persona():
    composed = AgentRunner._compose_system_content(_agent(), None, style_directive="رد بالمصري.")
    assert composed == "القواعد الأساسية: ممنوع البيع.\n\nرد بالمصري."


def test_the_directive_is_stripped_and_does_not_replace_an_override():
    composed = AgentRunner._compose_system_content(
        _agent(persona_prompt="شخصية"), "قواعد بديلة", style_directive="  أسلوب  "
    )
    assert composed == "قواعد بديلة\n\nشخصية\n\nأسلوب"
