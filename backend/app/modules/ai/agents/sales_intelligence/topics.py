"""Topic-scoped tool sets + specialist least-privilege sets (Batch N).

The owner assistant used to offer all 21 ``si_*`` tools on every turn
(ledger I13) and every v2 specialist could read through every tool
(I15). This module is the single declaration of the narrower sets:

* ``TOPIC_TOOL_SETS`` — at most ten topics, each a small action set.
  Routing is by EXPLICIT caller context only (the page the owner is
  standing on, a scheduled report's declared topic) — never by keyword
  matching the question, which HAMED ruled out for this assistant
  (2026-12-09: the model decides what to read). With no topic the full
  permission-filtered surface is offered, exactly as before; a topic
  only ever narrows, and every topic keeps the core sales reads so a
  question asked from the "wrong" page still answers.
* ``SPECIALIST_TOOL_SETS`` — what each v2 specialist may read through:
  its own tools plus the few cross-reads its work genuinely needs,
  named one by one. The orchestrator (the one brain that talks to the
  owner) keeps the full set; ``ToolSpec.readable_by`` is derived from
  these sets, so the kernel's allowed-skills check enforces them.
"""

from __future__ import annotations

# The reads every topic keeps: the headline sales figures, the deeper
# comparison, what is recorded at all, and the asker's own memory. A
# topic that dropped these would strand the commonest questions.
CORE_TOOLS: tuple[str, ...] = (
    "si_sales_metrics",
    "si_analytics",
    "si_data_status",
    "si_memory",
)

TOPIC_TOOL_SETS: dict[str, tuple[str, ...]] = {
    "sales": (
        *CORE_TOOLS,
        "si_sales_analysis",
        "si_audience",
        "si_best_sellers",
        "si_cashier",
        "si_order_lookup",
    ),
    "inventory": (
        *CORE_TOOLS,
        "si_inventory",
        "si_product_lookup",
        "si_best_sellers",
        "si_purchasing",
    ),
    "products": (
        *CORE_TOOLS,
        "si_product_lookup",
        "si_inventory",
        "si_best_sellers",
    ),
    "customers": (
        *CORE_TOOLS,
        "si_customer_lookup",
        "si_audience",
        "si_order_lookup",
        "si_conversations",
        "si_conversation",
    ),
    "orders": (
        *CORE_TOOLS,
        "si_order_lookup",
        "si_customer_lookup",
        "si_cashier",
        "si_shop_money",
    ),
    "finance": (
        *CORE_TOOLS,
        "si_expenses_profit",
        "si_shop_money",
        "si_cashier",
        "si_purchasing",
        "si_sales_analysis",
    ),
    "purchasing": (
        *CORE_TOOLS,
        "si_purchasing",
        "si_inventory",
        "si_product_lookup",
        "si_expenses_profit",
    ),
    "inbox": (
        *CORE_TOOLS,
        "si_conversations",
        "si_conversation",
        "si_customer_lookup",
        "si_reply_agent",
    ),
    "marketing": (
        *CORE_TOOLS,
        "si_marketing",
        "si_marketing_control",
        "si_audience",
        "si_best_sellers",
    ),
    "settings": (
        *CORE_TOOLS,
        "si_shop_admin",
        "si_reply_agent",
    ),
}

# Page path prefix -> topic. The owner standing on a page is explicit
# caller context (``current_path``), not an inference from their words.
_PATH_TOPICS: tuple[tuple[str, str], ...] = (
    ("/inventory", "inventory"),
    ("/products", "products"),
    ("/customers", "customers"),
    ("/orders", "orders"),
    ("/finance", "finance"),
    ("/expenses", "finance"),
    ("/purchases", "purchasing"),
    ("/suppliers", "purchasing"),
    ("/inbox", "inbox"),
    ("/marketing", "marketing"),
    ("/settings", "settings"),
    ("/reports", "sales"),
    ("/dashboard", "sales"),
)


def tools_for_topics(topics: object) -> frozenset[str] | None:
    """The tool names the given topics allow, or None for "no narrowing".

    Unknown/empty input narrows nothing: a routing hint must never
    strand a turn with no tools because a caller passed a typo.
    """
    if not isinstance(topics, (list, tuple, set, frozenset)):
        return None
    allowed: set[str] = set()
    for topic in topics:
        allowed.update(TOPIC_TOOL_SETS.get(str(topic), ()))
    return frozenset(allowed) if allowed else None


def topic_for_path(current_path: str | None) -> str | None:
    """The topic for the page the owner is on, or None when unknown."""
    if not current_path or not isinstance(current_path, str):
        return None
    path = current_path.strip().lower()
    if not path.startswith("/"):
        path = f"/{path}"
    for prefix, topic in _PATH_TOPICS:
        if path == prefix or path.startswith(f"{prefix}/"):
            return topic
    return None


# Least-privilege read sets per v2 specialist: owned tools plus named
# cross-reads. Anything not listed is not readable by that specialist;
# the orchestrator is deliberately absent here because it reads all.
SPECIALIST_TOOL_SETS: dict[str, tuple[str, ...]] = {
    "analytics": (
        "si_sales_metrics",
        "si_analytics",
        "si_sales_analysis",
        "si_audience",
        "si_best_sellers",
        "si_expenses_profit",
        # Cross-reads: sell-through needs stock, audience needs the
        # customer record behind a spender.
        "si_inventory",
        "si_customer_lookup",
        "si_data_status",
    ),
    "product": (
        "si_product_lookup",
        # Cross-reads: a product answer states its stock and whether it
        # sells; purchasing names its supplier.
        "si_inventory",
        "si_best_sellers",
        "si_purchasing",
    ),
    "operations": (
        "si_inventory",
        "si_order_lookup",
        "si_customer_lookup",
        "si_cashier",
        "si_shop_money",
        "si_conversations",
        "si_conversation",
        "si_purchasing",
        # Cross-read: what is recorded at all, before claiming absence.
        "si_data_status",
    ),
    "system_admin": (
        "si_data_status",
        "si_reply_agent",
        "si_shop_admin",
    ),
    "marketing": (
        "si_marketing",
        "si_marketing_control",
        # Cross-reads: who to reach and what to promote.
        "si_audience",
        "si_best_sellers",
        "si_product_lookup",
    ),
}


def readable_by_for(tool_name: str, owner: str) -> tuple[str, ...]:
    """Specialists that may read through ``tool_name`` (orchestrator first)."""
    readers = ["orchestrator"]
    for specialist, tools in SPECIALIST_TOOL_SETS.items():
        if tool_name in tools or specialist == owner:
            readers.append(specialist)
    return tuple(readers)
