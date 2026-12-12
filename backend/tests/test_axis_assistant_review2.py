"""Axis-assistant re-review: cost gate, no regex/cheap memory, temperature."""

from types import SimpleNamespace


def test_memory_extraction_has_no_regex_gate_or_cheap_alias():
    import inspect

    from app.modules.ai import memory_extract

    src = inspect.getsource(memory_extract)
    assert "_SIGNAL" not in src
    assert 'alias="cheap"' not in src


def test_temperature_none_and_out_of_range_do_not_crash():
    from app.modules.ai.runtime import AgentRunner

    for raw, expected in ((None, 0.3), ("x", 0.3), (5, 0.3), (-1, 0.0)):
        agent = SimpleNamespace(temperature=raw, kind="sales_intelligence")
        assert AgentRunner._temperature(agent) == expected


def test_inventory_health_source_gates_stock_value():
    import inspect

    from app.modules.ai.agents.sales_intelligence import tools

    src = inspect.getsource(tools._si_inventory_health)
    assert "purchasing:read" in src
    assert "may_cost" in src
