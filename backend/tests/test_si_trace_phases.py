"""The stretches between the model and the tools are MEASURED, not lumped into «other».

A live answer on fihrist.world measured 5,147 ms with 416 ms named and 2,875 ms unattributed,
so the next cut had nothing to aim at. Each boundary now writes its own number.
"""

from __future__ import annotations

import inspect
import time

from app.modules.ai.agents.sales_intelligence import agent as si_agent
from app.modules.ai.chat import trace as chat_trace

# The boundaries that cost real time on the critical path of one answer.
BOUNDARIES = ("analysis_started", "runner_wall", "evidence_pack", "number_gate")


def test_a_span_is_noted_and_a_fresh_mark_comes_back(monkeypatch):
    noted: list[tuple[str, float]] = []
    monkeypatch.setattr(chat_trace, "note_ms", lambda key, ms: noted.append((key, ms)))

    mark = time.perf_counter() - 0.05
    fresh = si_agent._note_span(mark, "runner_wall")

    assert [key for key, _ in noted] == ["runner_wall"]
    # ~50 ms was waited, so the note is a real measurement and never a zero placeholder
    assert noted[0][1] >= 40
    # a FRESH mark: the next stretch starts where this one ended, not where it began
    assert fresh > mark


def test_every_boundary_is_instrumented():
    """Removing a mark is the mutation: the stretch silently returns to «other»."""
    source = inspect.getsource(si_agent.run_sales_analysis)
    for key in BOUNDARIES:
        assert f'"{key}"' in source, f"{key} is no longer measured"
