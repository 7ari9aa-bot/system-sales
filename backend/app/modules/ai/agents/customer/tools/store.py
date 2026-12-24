"""Store information tools: get_store_info and search_knowledge."""

from __future__ import annotations

import logging
import uuid
from typing import Literal

from pydantic import Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    CircuitOpenError,
    DomainError,
    ExternalProviderError,
    ValidationError,
)
from app.modules.ai.agents.customer.tools._shared import _money, _StrictArgs
from app.modules.ai.budget import AIBudgetExhaustedError

logger = logging.getLogger(__name__)

# Kept in step with ``policies.POLICY_TITLES``: a topic the shop can write but the
# agent cannot name is a policy the customer cannot ask about by name. "deposit" has
# no stored policy yet (it reads the deposit-policy settings), the rest do.
_StoreInfoTopic = Literal[
    "all",
    "exchange",
    "return",
    "shipping",
    "hours",
    "ordering",
    "cancellation",
    "warranty",
    "deposit",
]


class GetStoreInfoArgs(_StrictArgs):
    """Published facts, optionally narrowed to an exact policy topic.

    `question` only ranks the `all` topic. Specific topics are deterministic
    and never need semantic retrieval, even when a question is supplied.
    """

    topic: _StoreInfoTopic = Field(
        default="all", description="Exact policy topic, or all store info"
    )
    question: str | None = Field(default=None, min_length=1, max_length=1000)


async def _return_exchange_policy(session: AsyncSession, tenant_id: uuid.UUID) -> dict:
    """The till-enforced return/exchange windows as structured facts.

    The merchant's written policy is free text and may say a different number
    (or nothing); the cashier path enforces these settings
    (``pos.return_max_days`` / ``pos.exchange_max_days``), so the agent quotes
    the window from here and the prose only for conditions. Semantics mirror
    ``PosService._ensure_within_window`` exactly: exchange 0/null means "same
    as returns", a null return window means no fixed limit, and 0 return days
    means same-day only (elapsed days must not exceed the window).
    ``is_default`` says the shop never set the key — the default is still what
    the till enforces. A branch override can narrow the window per branch,
    which this conversation cannot see, so its existence is stated instead of
    promising the shop-wide number everywhere.
    """
    # Read-only bound SQL, like the deposit rule below: importing the
    # settings service here would grow the ai -> settings import ratchet,
    # and the tenant-scope row plus the registry defaults (30 / 0 / the
    # reason list, settings/registry.py) are the whole resolution at shop
    # scope — these keys have no workspace inheritance.
    rows = (
        await session.execute(
            text(
                "SELECT key, value->'v' AS v, scope FROM tenant_settings "
                "WHERE tenant_id = :tenant_id AND scope IN ('tenant', 'branch') "
                "AND key IN ('pos.return_max_days', 'pos.exchange_max_days', "
                "'pos.return_reasons')"
            ),
            {"tenant_id": tenant_id},
        )
    ).all()
    tenant_values = {r.key: r.v for r in rows if r.scope == "tenant"}
    branch_override = any(
        r.scope == "branch" and r.key in ("pos.return_max_days", "pos.exchange_max_days")
        for r in rows
    )

    def _days(key: str, default: int) -> int | None:
        if key not in tenant_values:
            return default
        value = tenant_values[key]
        return None if value is None else int(value)

    return_days = _days("pos.return_max_days", 30)
    exchange_days = _days("pos.exchange_max_days", 0)
    if not exchange_days:  # 0 or null: same window as returns
        exchange_days = return_days
    reasons = tenant_values.get("pos.return_reasons")
    if not isinstance(reasons, list):
        reasons = ["size", "defect", "changed_mind", "wrong_item"]
    return {
        "return_max_days": return_days,
        "exchange_max_days": exchange_days,
        "return_window_is_default": "pos.return_max_days" not in tenant_values,
        "exchange_window_is_default": "pos.exchange_max_days" not in tenant_values,
        "branch_windows_may_differ": branch_override,
        "return_reasons": [str(r) for r in reasons][:20],
    }


async def _get_store_info(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    topic: _StoreInfoTopic = "all",
    question: str | None = None,
) -> dict:
    """Read published tenant facts, never calculate a deposit or mutate commerce.

    Exact policies bypass ranking. The all-topic pull can optionally rank its
    customer-facing knowledge; both paths share the same bounded item contract.
    """
    from app.modules.ai.models import KnowledgeItem

    _LIMIT = 30
    ranking: str | None = None
    ranked_ids: list[uuid.UUID] = []
    if topic == "all" and question:
        # Relevance ordering is a bonus on top of a pull that never needs the
        # embedding model. When retrieval is down the items still come back
        # (hours and returns must not depend on a vendor call), but the
        # failure is SAID, not swallowed: a broken RAG setup has to stay
        # visible rather than read as "nothing matched".
        from app.modules.ai import knowledge

        try:
            hits = await knowledge.search_knowledge(
                session, tenant_id, question, limit=_LIMIT, visibility="customer_facing"
            )
            ranked_ids = [item.id for item, _distance in hits]
            ranking = "by_relevance"
        except (
            ValidationError,
            ExternalProviderError,
            CircuitOpenError,
            AIBudgetExhaustedError,
        ) as exc:
            # Provider errors degrade the same way not-configured does
            # (team2 customer P3-17): ranking is a bonus, the published
            # facts are not — a vendor 503 must not fail the tool and
            # leave the customer with no hours/returns answer at all.
            # Said, not swallowed: ranking="unavailable" reaches the model
            # and the log line reaches ops.
            ranking = "unavailable"
            logger.warning(
                "ai.store_info_ranking_unavailable tenant=%s error=%s",
                tenant_id,
                exc,
            )

    columns = (
        KnowledgeItem.id,
        KnowledgeItem.title,
        KnowledgeItem.content,
        KnowledgeItem.updated_at,
    )
    visible = (
        KnowledgeItem.tenant_id == tenant_id,
        KnowledgeItem.visibility == "customer_facing",
    )
    if topic != "all":
        visible += (
            KnowledgeItem.source_type == "policy",
            KnowledgeItem.source_ref == topic,
            func.btrim(KnowledgeItem.content, " \t\n\r") != "",
        )
    # Ranking must happen BEFORE the cut: fetching the first N by age and then
    # sorting them would never surface a relevant item that sits past N.
    ranked_rows: list = []
    if ranked_ids:
        fetched = (
            await session.execute(
                select(*columns).where(*visible, KnowledgeItem.id.in_(ranked_ids))
            )
        ).all()
        by_id = {r[0]: r for r in fetched}
        ranked_rows = [by_id[i] for i in ranked_ids if i in by_id]
    remaining = (
        await session.execute(
            select(*columns)
            .where(*visible, KnowledgeItem.id.notin_([r[0] for r in ranked_rows]))
            .order_by(KnowledgeItem.created_at.asc(), KnowledgeItem.id.asc())
            # Enough to fill what the ranked items left of the cap, plus one,
            # so "there was more" is known rather than guessed.
            .limit(max(_LIMIT - len(ranked_rows), 0) + 1)
        )
    ).all()
    rows = [*ranked_rows, *remaining]
    # Token ceiling: content is merchant-authored Text with no upper bound,
    # so the pull stops at the budget instead of flooding the model's context
    # (a tool response cap, per the tool-design guidance).
    _BUDGET = 6000
    items: list[dict] = []
    spent = 0
    truncated = len(rows) > _LIMIT
    for _item_id, title, content, updated_at in rows[:_LIMIT]:
        cost = len(title) + len(content)
        if spent + cost > _BUDGET and items:
            truncated = True
            break
        if cost > _BUDGET:
            # Even a single oversized legacy knowledge row must fit the ceiling.
            content = content[: max(_BUDGET - len(title), 0)]
            cost = len(title) + len(content)
            truncated = True
        items.append(
            {
                "title": title,
                "content": content,
                # ISO on purpose: the fact ledger skips `*_at` keys, so the
                # model can judge how old an answer is without the timestamp
                # becoming a numeral it may quote.
                "updated_at": updated_at.isoformat() if updated_at else None,
            }
        )
        spent += cost
    # `truncated` tells the model the list is NOT the whole store: silence
    # about a missing policy must not read as "the store has none".
    result: dict = {"items": items, "truncated": truncated}
    if topic in {"all", "deposit"}:
        # Read-only bound SQL avoids the prohibited ai -> orders import cycle.
        rule = (
            (
                await session.execute(
                    text(
                        "SELECT deposit_type, deposit_value, currency, calculation_base, "
                        "minimum_deposit, maximum_deposit FROM deposit_policies "
                        "WHERE tenant_id = :tenant_id AND is_active IS TRUE "
                        "ORDER BY version DESC, id ASC LIMIT 1"
                    ),
                    {"tenant_id": tenant_id},
                )
            )
            .mappings()
            .one_or_none()
        )
        result["deposit_policy"] = (
            {
                "deposit_type": rule["deposit_type"],
                "deposit_value": _money(rule["deposit_value"]),
                "currency": rule["currency"],
                "calculation_base": rule["calculation_base"],
                "minimum_deposit": _money(rule["minimum_deposit"]),
                "maximum_deposit": _money(rule["maximum_deposit"]),
            }
            if rule is not None
            else None
        )
    # Topic-only, not "all": an all-topic pull with no knowledge must stay
    # fact-free, or grounding turns strict on every general question and a
    # customer's own echoed number gets withheld. The prompt routes return
    # and exchange questions to their exact topics.
    if topic in {"return", "exchange"}:
        result["return_exchange_policy"] = await _return_exchange_policy(session, tenant_id)
    if (
        not items
        and result.get("deposit_policy") is None
        and result.get("return_exchange_policy") is None
    ):
        result["note"] = (
            "لا توجد معلومات منشورة مطابقة لهذا الطلب — متخترعش سياسة، قول إنها مش متاحة."
        )
    if ranking is not None:
        result["ranking"] = ranking
    return result


class SearchKnowledgeArgs(_StrictArgs):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=3, ge=1, le=10)


async def _search_knowledge(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    query: str,
    limit: int = 3,
) -> dict:
    from app.modules.ai import knowledge

    try:
        hits = await knowledge.search_knowledge(
            session, tenant_id, query, limit=limit, visibility="customer_facing"
        )
    except ValidationError as exc:
        raise DomainError(f"knowledge search unavailable: {exc}") from exc
    # Compat until the sunset date (specs.py): the results are unchanged,
    # the deprecation rides beside them so any caller still on this tool
    # can see the replacement in the payload it already reads.
    return {
        "deprecated": True,
        "replacement": "get_store_info",
        "sunset_date": "2027-06-30",
        "results": [
            {
                "title": item.title,
                "content": item.content,
                "source_type": item.source_type,
            }
            for item, _distance in hits
        ],
    }
