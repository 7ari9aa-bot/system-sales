"""Every domain tool says WHEN to use it, and look-alike ones say which to use instead.

The model picks a tool from its description alone. The seventeen domain tools split from
the three mega-tools each carry 80-180 words with examples and when-not boundaries, so
"how many orders today" cannot land on the cashier or the order lookup as easily as on
the metrics tool. These checks need no model: they pin what the descriptions must contain.
"""

from __future__ import annotations

import pytest

from app.modules.ai.agents.sales_intelligence import tools as T
from app.modules.ai.tools import get_tool

T.register_si_tools()


def _d(name: str) -> str:
    spec = get_tool(name)
    assert spec is not None, name
    return spec.description


def hint_chars() -> int:
    """Every character the model is billed for: the descriptions plus the argument schemas."""
    import json

    return sum(
        len(_d(n))
        + len(json.dumps(get_tool(n).args_schema.model_json_schema(), ensure_ascii=False))
        for n in T.SI_TOOLS
    )


def read_count() -> int:
    """How many distinct reads the tools expose, so the budget can be measured per read."""
    from typing import get_args

    total = 0
    for tool in T.SI_TOOLS:
        fields = get_tool(tool).args_schema.model_fields
        parameter = next((k for k in ("mode", "focus", "view") if k in fields), None)
        if parameter is None:
            total += 1  # a single-read tool
        else:
            field = fields[parameter]
            total += len([v for v in get_args(field.annotation) if isinstance(v, str)])
    return total


@pytest.mark.parametrize("name", T.SI_TOOLS)
def test_every_tool_says_when_to_use_it(name: str) -> None:
    text = _d(name).lower()
    assert any(
        k in text
        for k in (
            "use for",
            "use it for",
            "use it to",
            "use to",
            "use only",
            "call it when",
            "use product",
        )
    ), f"{name} only says what it returns, so the model cannot tell when to pick it"


@pytest.mark.parametrize("name", T.SI_TOOLS)
def test_a_description_only_points_at_tools_that_exist(name: str) -> None:
    import re

    for ref in set(re.findall(r"\bsi_[a-z_]+\b", _d(name))):
        assert ref in T.SI_TOOLS, f"{name} sends the model to {ref}, which is not a tool"


def test_the_lookup_tools_say_ONE_record_and_send_totals_to_the_metric_tool():
    assert "One invoice or order in full" in _d("si_order_lookup")
    assert "si_sales_metrics" in _d("si_order_lookup"), "it must say where totals live"
    assert "One person in full" in _d("si_customer_lookup")
    assert "One conversation in full" in _d("si_conversation")


def test_the_cashier_read_is_for_in_shop_sales():
    text = _d("si_cashier")
    assert "point-of-sale" in text and "In-shop" in text
    assert "si_sales_metrics" in text, "online totals must be sent to the metrics tool"


def test_each_read_a_tool_can_run_is_named_in_its_description() -> None:
    """A read the description never mentions cannot be chosen by the model."""
    from typing import get_args

    for tool in T.SI_TOOLS:
        spec = get_tool(tool)
        fields = spec.args_schema.model_fields
        parameter = next((k for k in ("mode", "focus", "view") if k in fields), None)
        if parameter is None:
            continue
        for value in get_args(fields[parameter].annotation):
            assert f"{parameter}={value}" in spec.description, (
                f"{tool} never explains {parameter}={value}"
            )


def test_the_hints_stay_short_per_read_because_every_tool_is_paid_for_on_every_message() -> None:
    """Descriptions are 80-180 words per tool by design; the total stays bounded per read.

    The split deliberately spends more schema than the three mega-tools did (measured:
    ~2.4k tokens for three compressed descriptions against ~5.9k for seventeen documented
    ones, prompt-cached and permission-hidden per asker) because per-read examples and
    boundaries are what make tool choice reliable. The guard is therefore per-read: 53
    leaf reads (45 domain + 8 governed metric views) at under 700 characters
    each, and no single description past 180 words.
    """
    reads = read_count()
    assert (
        reads == 53
    )  # + memory/marketing/control leaf reads, f"the leaf reads changed count: {reads}"
    chars = hint_chars()
    per_read = chars / reads
    assert per_read < 700, (
        f"{chars} characters over {reads} reads is {per_read:.0f} each: the hints grew per read"
    )
    for name in T.SI_TOOLS:
        words = len(_d(name).split())
        assert 80 <= words <= 180, f"{name} description is {words} words"


def test_the_shop_tool_never_invites_a_guessed_lookup():
    """Seen live: after a customer list the model searched orders for "أ" and "01" (a 70 s answer).
    The order and customer reads need a query the owner gave or a result showed; ranking customers
    is another tool's job, and the description says so."""
    T.register_si_tools()
    for tool in ("si_order_lookup", "si_customer_lookup"):
        text = get_tool(tool).description
        assert "never guess one" in text, tool
        assert "never probe with letters or digits" in text or "never try letters" in text, tool
    assert "an earlier result" in get_tool("si_order_lookup").description
    # "best customer" goes to the read that ranks by spend, and the audience description
    # says messaging is not buying, so the two are never mixed up
    audience = get_tool("si_audience").description
    assert "top_customers" in audience
    assert "messaging is not buying" in audience
