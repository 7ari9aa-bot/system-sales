"""The risk engine (V12 §16) — an LLM-free classifier that decides how much
governance an action must pass through.

Two rules make this a security boundary rather than a label:

1. The registry is CLOSED and code-reviewed. An action not in it classifies
   HIGH with an "unknown action" reason — availability over strictness, and
   always toward caution (V12's failure rule: when uncertain, fail closed).
2. Escalation is one-way. Amount thresholds, data sensitivity and a tenant's
   own policy floor can RAISE a level, never lower it.

ADR-060 decided the enforcement mapping (``requires_durable_approval``): the
Decision → Capability → Authority chain covers human actors too, risk-tiered —
a LOW/MEDIUM human action mints server-side inside the transaction (no extra
click), while HIGH/CRITICAL for humans and MEDIUM+ for AI agents and
automation take the durable §135 approval before anything executes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class RiskLevel(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    def __ge__(self, other: RiskLevel) -> bool:
        return self.value >= other.value

    def __gt__(self, other: RiskLevel) -> bool:
        return self.value > other.value


class ActorType(str, Enum):  # noqa: UP042 — str+Enum keeps .value comparisons string-safe
    """§133's actor vocabulary — the AI is a governed actor, not a human."""

    HUMAN = "human"
    AI_AGENT = "ai_agent"
    AUTOMATION = "automation"
    SYSTEM = "system"
    INTEGRATION = "integration"


#: Amount above which a money-moving action escalates one level. Deliberately
#: a small, stated number: it exists to catch "approved a sample order, spent
#: a warehouse" escalation, not to be a per-tenant pricing rule (§144's
#: budgets and the tenant's own policy floor own that).
MONEY_ESCALATION_THRESHOLD = Decimal("5000")


@dataclass(frozen=True)
class RiskContext:
    actor_type: ActorType = ActorType.HUMAN
    amount: Decimal | None = None
    data_sensitivity: bool = False
    #: A tenant's governance floor — raises, never lowers (V12 §40: any policy
    #: can block an action even when everything else allows it).
    tenant_policy_floor: RiskLevel | None = None


@dataclass(frozen=True)
class RiskAssessment:
    level: RiskLevel
    base_level: RiskLevel
    escalations: tuple[str, ...] = field(default=())
    unknown_action: bool = False

    def requires_durable_approval(self, actor_type: ActorType) -> bool:
        """ADR-060: who waits for a §135 approval before the effect runs.

        Humans: only HIGH/CRITICAL (LOW/MEDIUM mint server-side, invisible).
        AI agents and automation: MEDIUM and above — a governed actor never
        takes the fast path on a mutating action. SYSTEM keeps the human tier:
        internal bookkeeping must not acquire an approval dependency.
        """
        if actor_type in (ActorType.AI_AGENT, ActorType.AUTOMATION, ActorType.INTEGRATION):
            return self.level >= RiskLevel.MEDIUM
        return self.level >= RiskLevel.HIGH


#: The closed registry. V12 §16's examples first, then this system's real
#: actions — the AI tool registry (app/modules/ai/tools.py) names are the
#: authority for the tool side, and tests/test_risk_engine.py proves the two
#: registries agree.
_REGISTRY: dict[str, RiskLevel] = {
    # V12 §16 examples
    "search_catalog": RiskLevel.LOW,
    # Customer Agent vision tools (§12): read-only, ids never URLs
    "find_product_by_image": RiskLevel.LOW,
    "get_product_photos": RiskLevel.LOW,
    # Sales Intelligence tools (read-only analytics; §14 read-only agent).
    # The seventeen domain tools the owner assistant is offered today.
    # Read-only by contract: tests/test_si_tools_are_read_only.py scans
    # every si_* tool for a write.
    "si_sales_metrics": RiskLevel.LOW,
    "si_sales_analysis": RiskLevel.LOW,
    "si_audience": RiskLevel.LOW,
    "si_data_status": RiskLevel.LOW,
    "si_analytics": RiskLevel.LOW,
    "si_best_sellers": RiskLevel.LOW,
    "si_inventory": RiskLevel.LOW,
    "si_order_lookup": RiskLevel.LOW,
    "si_customer_lookup": RiskLevel.LOW,
    "si_product_lookup": RiskLevel.LOW,
    "si_cashier": RiskLevel.LOW,
    "si_shop_money": RiskLevel.LOW,
    "si_conversations": RiskLevel.LOW,
    "si_conversation": RiskLevel.LOW,
    "si_reply_agent": RiskLevel.LOW,
    "si_shop_admin": RiskLevel.LOW,
    "si_expenses_profit": RiskLevel.LOW,
    "si_purchasing": RiskLevel.LOW,
    # The one si_* WRITE: the asking owner's own memory notes
    # (remember/forget_all/pause/resume, asker-bound server-side, no money,
    # no external effect; forget_all is irreversible for those notes).
    # MEDIUM, not LOW: labelling a write a read would be a lie, and HIGH
    # would park an owner-initiated note in durable approval -- a behaviour
    # change. MEDIUM keeps today's inline path exactly. In v2 kernel terms
    # this is L3_INTERNAL_WRITE: when the write kernel lands (flag-gated),
    # it goes through Plan prepare + L3 grouped approval like any L3, and
    # until then it stays on the old path, never in the L1 read registry.
    "si_memory": RiskLevel.MEDIUM,
    # Brand-marketing Control surface: si_marketing reads (LOW);
    # si_marketing_control writes only through the Marketing Control API
    # (hash-bound confirmation, audit-logged, never approve/publish,
    # takedown/resume prepare-only) -- MEDIUM like si_memory, never an
    # L1 read in v2 kernel terms.
    "si_marketing": RiskLevel.LOW,
    "si_marketing_control": RiskLevel.MEDIUM,
    # V2 prepare tools (flag-gated, default off): each writes a plan/draft
    # row and executes nothing itself — MEDIUM like si_memory, never LOW.
    "si_prepare_product_update": RiskLevel.MEDIUM,
    "si_prepare_product_variant_add": RiskLevel.MEDIUM,
    "si_prepare_purchase_draft": RiskLevel.MEDIUM,
    "si_prepare_stock_adjustment": RiskLevel.MEDIUM,
    "si_prepare_setting_change": RiskLevel.MEDIUM,
    # Retired owner-assistant tool names, kept so historical tool-call rows
    # still classify: the reads they named live in the tools above.
    "si_why": RiskLevel.LOW,
    "si_activity": RiskLevel.LOW,
    "si_top_products": RiskLevel.LOW,
    "si_stock_status": RiskLevel.LOW,
    "si_purchasing_summary": RiskLevel.LOW,
    "si_cashier_summary": RiskLevel.LOW,
    "si_find_order": RiskLevel.LOW,
    "si_find_customer": RiskLevel.LOW,
    "add_to_cart": RiskLevel.MEDIUM,
    "create_order": RiskLevel.HIGH,
    "send_campaign": RiskLevel.HIGH,
    "capture_payment": RiskLevel.CRITICAL,
    "refund": RiskLevel.CRITICAL,
    "delete_identity": RiskLevel.CRITICAL,
    "merge_identity": RiskLevel.CRITICAL,
    # This system's AI tools (the language-only customer surface + SI reads;
    # the AI tool registry is the authority, this module mirrors its levels)
    "search_knowledge": RiskLevel.LOW,
    "get_store_info": RiskLevel.LOW,
    "find_support_playbook": RiskLevel.LOW,
    "get_product_details": RiskLevel.LOW,
    "get_my_orders": RiskLevel.LOW,  # read-only, bound to the conversation's customer
    "handover_to_human": RiskLevel.MEDIUM,
    # Platform actions the chain will govern in later waves
    "send_message": RiskLevel.MEDIUM,
    "cancel_order": RiskLevel.HIGH,
    "rotate_secret": RiskLevel.CRITICAL,
    "delete_data": RiskLevel.CRITICAL,
}

_KNOWN_ACTIONS = frozenset(_REGISTRY)


def known_actions() -> frozenset[str]:
    """The closed registry — coverage tests read this, call sites must not."""
    return _KNOWN_ACTIONS


def classify(action: str, context: RiskContext | None = None) -> RiskAssessment:
    """Classify one action for one actor. Pure, deterministic, no I/O."""
    ctx = context or RiskContext()
    unknown = action not in _REGISTRY
    base = _REGISTRY.get(action, RiskLevel.HIGH)
    level = base
    escalations: list[str] = []

    if unknown:
        escalations.append("unknown action — failed toward caution (HIGH)")

    if ctx.amount is not None:
        if not isinstance(ctx.amount, Decimal):
            raise TypeError(f"amount must be Decimal (§47), got {type(ctx.amount).__name__}")
        if ctx.amount > MONEY_ESCALATION_THRESHOLD and level < RiskLevel.CRITICAL:
            level = RiskLevel(min(level.value + 1, RiskLevel.CRITICAL.value))
            escalations.append(f"amount {ctx.amount} > {MONEY_ESCALATION_THRESHOLD}")

    if ctx.data_sensitivity and level < RiskLevel.CRITICAL:
        level = RiskLevel(min(level.value + 1, RiskLevel.CRITICAL.value))
        escalations.append("sensitive data")

    if ctx.tenant_policy_floor is not None and ctx.tenant_policy_floor > level:
        level = ctx.tenant_policy_floor
        escalations.append("tenant policy floor")

    return RiskAssessment(
        level=level, base_level=base, escalations=tuple(escalations), unknown_action=unknown
    )
