"""Typed metric tool definitions for the assistant (phase 2 prep).

NOT wired into the assistant tool surface — the parallel
fix/assistant-tools-split branch owns that. This module is the plug:
tool definitions as data (JSON-schema shaped, no tenant parameter
anywhere — tenant is injected server-side from the session) plus async
dispatch functions over ``metric_service``, and the numeric grounding
checker that verifies every number in a draft answer came from a tool
result.

Grounding contract: the model may only state numbers present in tool
output (within stated rounding). ``check_grounding`` extracts numeric
claims from draft text — Western and Arabic-Indic digits — and returns
the ones no tool value supports. It is deterministic code, not a
second model, and it never rewrites the answer: the caller regenerates
or abstains.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics import metric_service, registry

_DAYS = {
    "type": "integer",
    "minimum": 1,
    "maximum": 366,
    "default": 30,
    "description": "Window length in days ending now; translate the owner's words "
    "(الشهر ده، آخر أسبوع) into days and state the period in the answer.",
}
_METRIC_IDS = sorted(registry.REGISTRY)

TOOL_DEFINITIONS: list[dict] = [
    {
        "name": "list_metrics",
        "description": "List every governed metric with its Arabic name, plain-Arabic "
        "definition, dimensions and minimum-data rule. Call first when "
        "unsure which metric answers the question.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_metric",
        "description": "Compute one governed metric for a period. Returns value + n + "
        "coverage + period + definition + freshness, or an explicit "
        "insufficient_data/unavailable status — relay that honestly, "
        "never invent a number.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"metric_id": {"type": "string", "enum": _METRIC_IDS}, "days": _DAYS},
            "required": ["metric_id"],
        },
    },
    {
        "name": "compare_periods",
        "description": "Net sales this period vs the previous equal period: delta, pct "
        "(suppressed on small base), and order counts for both.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
    {
        "name": "top_products",
        "description": "Two separate lists: best sellers (units) and most profitable "
        "(gross profit, cost-coverage stated). Never merge them.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days": _DAYS,
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
        },
    },
    {
        "name": "variant_performance",
        "description": "Sell-through by variant/size/colour with the size curve: which "
        "sizes sold, which sit, which ran out. Optional product_id.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS, "product_id": {"type": "string", "format": "uuid"}},
        },
    },
    {
        "name": "dead_stock",
        "description": "Stock with no sale in N days (default 60), valued at cost — "
        "the cash sitting on the shelf.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days_without_sale": {
                    "type": "integer",
                    "minimum": 7,
                    "maximum": 365,
                    "default": 60,
                }
            },
        },
    },
    {
        "name": "return_analysis",
        "description": "Return rate by variant and recorded reason. COD refusal is NOT "
        "included and is not yet captured — say so if asked.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
    {
        "name": "channel_funnel",
        "description": "Sales by channel plus conversation->order funnel with link "
        "coverage (unlinked legacy orders are stated, not guessed).",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"days": _DAYS},
        },
    },
]


def _window(days: int) -> tuple[datetime, datetime]:
    days = max(1, min(int(days or 30), 366))
    until = datetime.now(UTC)
    return until - timedelta(days=days), until


async def dispatch(
    session: AsyncSession, tenant_id: uuid.UUID, tool_name: str, arguments: dict | None = None
) -> dict:
    """Run one metric tool. ``tenant_id`` is the session's, never an argument."""
    args = dict(arguments or {})
    if "tenant_id" in args or "tenant" in args:
        raise ValueError("tenant is injected server-side and is not a tool argument")
    since, until = _window(args.get("days", 30))
    if tool_name == "list_metrics":
        return {"registry_version": registry.REGISTRY_VERSION, "metrics": registry.catalog()}
    if tool_name == "get_metric":
        return await metric_service.get_metric(
            session, tenant_id, str(args["metric_id"]), since=since, until=until
        )
    if tool_name == "compare_periods":
        return await metric_service.period_over_period(session, tenant_id, since=since, until=until)
    if tool_name == "top_products":
        return await metric_service.top_products(
            session, tenant_id, since=since, until=until, limit=int(args.get("limit", 10))
        )
    if tool_name == "variant_performance":
        product_id = uuid.UUID(args["product_id"]) if args.get("product_id") else None
        return await metric_service.variant_performance(
            session, tenant_id, since=since, until=until, product_id=product_id
        )
    if tool_name == "dead_stock":
        return await metric_service.dead_stock(
            session, tenant_id, days=int(args.get("days_without_sale", 60))
        )
    if tool_name == "return_analysis":
        return await metric_service.return_analysis(session, tenant_id, since=since, until=until)
    if tool_name == "channel_funnel":
        return {
            "channel_sales": await metric_service.channel_sales(
                session, tenant_id, since=since, until=until
            ),
            "chat_funnel": await metric_service.chat_funnel(
                session, tenant_id, since=since, until=until
            ),
        }
    raise KeyError(f"unknown metric tool: {tool_name}")


# --- Numeric grounding checker -------------------------------------------

_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_NUMBER_RE = re.compile(r"-?\d[\d,٬]*(?:\.\d+)?")


def _tool_numbers(payload: Any, out: set[Decimal]) -> None:
    if isinstance(payload, dict):
        for value in payload.values():
            _tool_numbers(value, out)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _tool_numbers(value, out)
    elif isinstance(payload, bool):
        return
    elif isinstance(payload, (int, float, Decimal)):
        out.add(Decimal(str(payload)))
    elif isinstance(payload, str):
        try:
            out.add(Decimal(payload.replace(",", "")))
        except InvalidOperation:
            pass


def check_grounding(answer_text: str, tool_payloads: list[Any]) -> dict:
    """Every number in the draft must exist in a tool result (rounding-tolerant).

    A claim matches when it equals a tool value, or equals that value
    rounded to the claim's own precision (e.g. tool 1234.56, claim 1235
    or 1234.6). Period lengths the model was told (days) should be part
    of the payload the caller passes. Returns ungrounded claims verbatim.
    """
    supported: set[Decimal] = set()
    for payload in tool_payloads:
        _tool_numbers(payload, supported)
    text = answer_text.translate(_ARABIC_INDIC)
    ungrounded: list[str] = []
    claims: list[str] = []
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0).replace(",", "").replace("٬", "")
        try:
            claim = Decimal(raw)
        except InvalidOperation:
            continue
        claims.append(match.group(0))
        places = -claim.as_tuple().exponent if claim.as_tuple().exponent < 0 else 0
        quantum = Decimal(1).scaleb(-places)
        if any(claim == value or claim == value.quantize(quantum) for value in supported):
            continue
        ungrounded.append(match.group(0))
    return {"ok": not ungrounded, "claims": claims, "ungrounded": ungrounded}
