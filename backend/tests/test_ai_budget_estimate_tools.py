"""The budget reservation must count the tool schemas, not only the messages.

Measured on the real assistant tools: the three schemas serialize to 6644 characters
(~1661 tokens) and ride in every call of a turn, while a real turn's messages are ~950
tokens. The reservation counted messages alone, so each call held about a third of what it
was about to spend and a shop could pass its hard cap by that factor before the gate saw it.
"""

from __future__ import annotations

from app.modules.ai import gateway as gw


def test_the_estimate_counts_the_tool_schemas():
    messages = [{"role": "user", "content": "كام بعت الشهر ده؟"}]
    tools = [
        {"type": "function", "function": {"name": "si_sales_metrics", "description": "x" * 4000}}
    ]

    without = gw._estimate_input_tokens(messages)
    with_tools = gw._estimate_input_tokens(messages, tools)

    # 4000 characters of schema is ~1000 tokens the model is billed for.
    assert with_tools - without >= 900


def test_the_reservation_holds_what_the_call_will_spend():
    """The number handed to reserve_budget covers messages AND tools."""
    import asyncio

    messages = [{"role": "user", "content": "كام بعت الشهر ده؟"}]
    tools = [
        {"type": "function", "function": {"name": "si_sales_metrics", "description": "x" * 4000}}
    ]
    captured: dict = {}

    class _Boom(RuntimeError):
        pass

    async def _capture(_session, _tenant_id, *, agent_id=None, estimated_cost=0):
        captured["cost"] = estimated_cost
        raise _Boom  # stop the call here: the reservation is what this test measures

    original = gw.reserve_budget
    gw.reserve_budget = _capture
    try:

        async def _run():
            await gw.AIGateway().chat(
                None,  # type: ignore[arg-type]
                __import__("uuid").uuid4(),
                alias="fast",
                messages=messages,
                tools=tools,
            )

        try:
            asyncio.run(_run())
        except _Boom:
            pass
    finally:
        gw.reserve_budget = original

    assert "cost" in captured
    # Quantization is at 8 decimals (budget._CENT), so a ~1000-token difference is visible and
    # the assertion can be exact rather than directional.
    messages_only = gw.estimate_cost(tokens_in=gw._estimate_input_tokens(messages), tokens_out=1024)
    expected = gw.estimate_cost(
        tokens_in=gw._estimate_input_tokens(messages, tools), tokens_out=1024
    )
    assert captured["cost"] > messages_only, (
        f"reservation {captured['cost']} counted only the messages ({messages_only})"
    )
    assert captured["cost"] == expected
