"""AI module API schemas — request bodies and the response contracts.

Why the response half exists (``tests/test_ai_contract.py``)
-----------------------------------------------------------
``router.py`` carries 24 routes and, before this file, 21 of its 23 body-returning
ones answered ``dict`` / ``list[dict]`` (only the two agent routes were typed, and
``AgentOut`` typed four columns of a nine-column surface). An open object is "any
key may appear, any key may be missing" — the same hole as a hand-built dict, only
documented, and it is where this module's governed state disappears on the wire:
§157's ``status``/``visibility``, §158's memory review timestamps, §135's
``payload_hash`` binding, §43's egress terms, §44's per-call evidence. Each model
below is the shape the corresponding builder actually produces —
``test_ai_contract`` compares the two sets in both directions, so a field added to
one side and not the other fails.

Money (§47/ADR-053)
-------------------
``ai_usage.cost``, ``agent_runs.cost`` and ``model_calls.cost`` are
``AI_COST = Numeric(18,8)``: eight places BELOW one cent are the column's whole
reason to exist. An AMOUNT therefore crosses JSON as a string — never a float
(a twelve-figure amount loses its sub-cent), and never ``Decimal`` either (OpenAPI
then says ``number | string``, which tells a client nothing). :data:`AmountString`
is that rule as a type, and :func:`decimal_amount` is the rendering:
``Decimal``'s own ``str`` spells a sub-cent figure ``2E-8``, which is exact but is
not the fixed-point decimal the field promises, so the value is formatted rather
than cast. Ratios and counts beside the money (``distance``, ``tokens_*``,
``latency_ms``, budget ``ratio``) stay numbers — see ``test_ai_money_wire``.

Timestamps are ``str`` because the builders emit ``datetime.isoformat()``: the
contract restates what the code already sends instead of re-parsing it.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

# ------------------------------------------------------------------------ money


def decimal_amount(value: object) -> object:
    """Render an amount as the plain fixed-point decimal string §47 promises.

    ``str(Decimal("0.00000002"))`` is ``"2E-8"`` — exact, but scientific spelling
    is not a decimal a client can paste into an integer-cents calculation.
    ``format(value, "f")`` keeps every place ``Numeric(18,8)`` holds (and adds no
    rounding: it never quantises, which would zero out sub-cent AI spend).
    Anything that is not a ``Decimal`` — a string a builder already rendered —
    passes through untouched.
    """
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


#: An AMOUNT as it appears in an AI response body: a decimal STRING (§47/ADR-053).
#: ``BeforeValidator`` rather than a ``str`` field because the trace service hands
#: the route ``Decimal`` values inside a bare dict; the boundary that publishes
#: bytes is where the rendering belongs.
AmountString = Annotated[str, BeforeValidator(decimal_amount)]

# ---------------------------------------------------------------- request bodies


class KnowledgeIngestRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1)
    source_type: str = "text"  # text | file | url | qa
    source_ref: str | None = None


class StorePolicyOut(BaseModel):
    """One of the store's basic policies, written or not."""

    key: str
    title: str
    content: str
    published: bool
    updated_at: str | None = None


class StorePolicyList(BaseModel):
    items: list[StorePolicyOut]
    max_chars: int


class StorePolicySaveRequest(BaseModel):
    # Blank is allowed on purpose: it removes the policy. The length limit is enforced by the
    # service (one number, one place) so the message names the real limit.
    model_config = ConfigDict(extra="forbid")

    content: str = Field(default="", max_length=20000)


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=50)


class AgentCapabilityOut(BaseModel):
    name: str
    description: str | None = None
    required: bool


class AgentKindOut(BaseModel):
    kind: str
    name: str
    description: str | None = None
    definition_version: int = 1
    default_model: str
    capabilities: list[AgentCapabilityOut] = Field(default_factory=list)
    default_tools: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    task_types: list[str] = Field(default_factory=list)
    guardrail_profile: str = "default"
    provisioning_policy: dict[str, Any] = Field(default_factory=dict)


class AgentCreateRequest(BaseModel):
    kind: str = Field(default="customer", max_length=63)
    name: str = Field(min_length=1, max_length=255)
    model: str | None = Field(default=None, max_length=127)
    system_prompt: str | None = None
    persona_prompt: str | None = None
    personality: dict[str, Any] | None = None
    voice_id: str | None = Field(default=None, max_length=64)
    voice_settings: dict[str, Any] | None = None
    autonomy: dict[str, Any] | None = None
    memory_auto_save: bool | None = None
    handoff_rules: str | None = None
    channels: list[str] | None = None
    description: str | None = None

    @field_validator("personality", mode="before")
    @classmethod
    def _validate_personality(cls, value):
        from app.modules.ai.personality import validate_personality

        return validate_personality(value)

    @field_validator("voice_settings", mode="before")
    @classmethod
    def _validate_voice_settings(cls, value):
        from app.modules.ai.personality import validate_voice_settings

        return validate_voice_settings(value)

    @field_validator("autonomy", mode="before")
    @classmethod
    def _validate_autonomy(cls, value):
        from app.modules.ai.personality import validate_autonomy

        return validate_autonomy(value)

    @field_validator("handoff_rules", mode="before")
    @classmethod
    def _validate_handoff_rules(cls, value):
        from app.modules.ai.personality import validate_handoff_rules

        return validate_handoff_rules(value)

    @field_validator("channels", mode="before")
    @classmethod
    def _validate_channels(cls, value):
        from app.modules.ai.personality import validate_channels

        return validate_channels(value)


class AgentUpdateRequest(BaseModel):
    """PATCH /ai/agents/{id} — the tenant edits ITS OWN agent (ADR-060).

    The prompt is the tenant's business secret and their lever on the agent's
    behavior: editing is settings:write gated, tenant-scoped by the same WHERE
    the read uses, versioned, and audited. Two prompt halves, two fields:
    ``system_prompt`` is the base (canonical instructions and prohibitions),
    ``persona_prompt`` is the store's voice (agent name, tone, store name) —
    the runtime composes base first, persona last."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    model: str | None = Field(default=None, max_length=127)
    system_prompt: str | None = Field(default=None, min_length=1)
    persona_prompt: str | None = Field(default=None, min_length=1)
    # Structured personality (JSONB), per-agent voice, voice behaviour, reply-agent
    # autonomy. ``voice_id`` is shape-checked here only: the GPT-Live catalog lives
    # in the voice module, and ai must not import voice (module-boundary ratchet).
    # The catalog check happens in ``routers/agents.py`` (function-scoped import)
    # at create/PATCH time; the session-open fallback in
    # ``voice/routers/sessions.py`` is only the defense in depth for rows
    # written before that check.
    personality: dict[str, Any] | None = None
    voice_id: str | None = Field(default=None, max_length=64)
    voice_settings: dict[str, Any] | None = None
    autonomy: dict[str, Any] | None = None
    # Agent Settings follow-ups: per-agent memory auto-save (None = inherit the
    # tenant toggle), handoff rules text, channels the agent replies on
    # (None/empty = all). Validated in personality.py.
    memory_auto_save: bool | None = None
    handoff_rules: str | None = None
    channels: list[str] | None = None
    description: str | None = None
    is_active: bool | None = None
    # NOTE: kind is intentionally excluded - immutable architectural property
    # set at creation. Mutating would bypass tool authorization (ADR-060).

    @field_validator("personality", mode="before")
    @classmethod
    def _validate_personality(cls, value):
        from app.modules.ai.personality import validate_personality

        return validate_personality(value)

    @field_validator("voice_settings", mode="before")
    @classmethod
    def _validate_voice_settings(cls, value):
        from app.modules.ai.personality import validate_voice_settings

        return validate_voice_settings(value)

    @field_validator("autonomy", mode="before")
    @classmethod
    def _validate_autonomy(cls, value):
        from app.modules.ai.personality import validate_autonomy

        return validate_autonomy(value)

    @field_validator("handoff_rules", mode="before")
    @classmethod
    def _validate_handoff_rules(cls, value):
        from app.modules.ai.personality import validate_handoff_rules

        return validate_handoff_rules(value)

    @field_validator("channels", mode="before")
    @classmethod
    def _validate_channels(cls, value):
        from app.modules.ai.personality import validate_channels

        return validate_channels(value)


class AgentDetailOut(BaseModel):
    """The settings:write view of one agent — the only contract that may carry
    the prompts (a business secret; AgentOut omits them on purpose because
    GET /ai/agents is tenant-readable by every member). ``version`` is the
    optimistic-concurrency token the PATCH round-trips."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    name: str
    description: str | None = None
    model: str | None = None
    system_prompt: str | None = None
    persona_prompt: str | None = None
    personality: dict[str, Any] = Field(default_factory=dict)
    voice_id: str | None = None
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    autonomy: dict[str, Any] = Field(default_factory=dict)
    memory_auto_save: bool | None = None
    handoff_rules: str | None = None
    channels: list[str] | None = None
    is_active: bool
    version: int


class AgentPublishRequest(BaseModel):
    """Optional body for POST /agents/{id}/publish. An omitted body publishes
    the current configuration with an empty tool policy."""

    tool_policy: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Optional veto policy: {allow: [tool names], deny: [tool names]}. "
            "deny wins; the policy can only narrow what the registry authorizes."
        ),
    )


class AgentVersionOut(BaseModel):
    """One immutable published snapshot. Echoes what the runtime will serve
    for this version — the run's reproducibility contract."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_id: UUID
    version: int
    status: str
    system_prompt: str | None = None
    persona_prompt: str | None = None
    personality: dict[str, Any] = Field(default_factory=dict)
    voice_id: str | None = None
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    autonomy: dict[str, Any] = Field(default_factory=dict)
    memory_auto_save: bool | None = None
    handoff_rules: str | None = None
    channels: list[str] | None = None
    model: str | None = None
    temperature: float | None = None
    max_output_tokens: int | None = None
    run_limits: dict[str, Any]
    tool_policy: dict[str, Any]
    published_at: datetime | None = None
    published_by: UUID | None = None


# --------------------------------------------------------------- knowledge (§157)


class KnowledgeIngested(BaseModel):
    """What an ingest actually decided about the row's governance state.

    ``visibility`` is not decoration: retrieval filters on it BEFORE a row may
    reach a model's context, so the write echo has to carry it or the reviewer
    cannot see what they just published.
    """

    id: UUID
    status: str = Field(description="pending | indexed | failed")
    visibility: str = Field(
        description="§157: customer_facing | staff_only | internal | admin_only"
    )


class KnowledgeItemOut(BaseModel):
    """One row of the review list — both governance columns included."""

    id: UUID
    title: str
    source_type: str
    source_ref: str | None
    status: str
    visibility: str
    created_at: str


class KnowledgeList(BaseModel):
    items: list[KnowledgeItemOut]
    next_cursor: str | None = Field(
        default=None,
        description="Opaque keyset position; pass it back as `cursor`.",
    )


class KnowledgeSearchHit(BaseModel):
    """One ranked hit. ``distance`` is a score, not an amount — it stays a number."""

    id: UUID
    title: str
    source_type: str
    content: str
    distance: float
    visibility: str


# --------------------------------------------------------------------- agents


class AgentOut(BaseModel):
    """One agent, as the tenant surface describes it.

    Two halves, both load-bearing. The guardrail block MUST be reachable:
    ``run_limits`` is the per-agent execution ceiling (§44/§135),
    ``temperature``/``max_output_tokens`` shape every call, ``is_active`` is the
    kill switch and ``version`` is the concurrency token — ``is_active`` alone is
    not "the governance state of this agent".

    The agent-config block MUST be reachable too: ``voice_id``,
    ``voice_settings``, ``personality``, ``autonomy``, ``memory_auto_save``,
    ``handoff_rules`` and ``channels`` are what the Agent Settings page reads
    and saves. Before they were here the list carried none of them, so the
    page's capability probe (``supportsAgentConfig``) concluded the server
    cannot save and disabled every save button — while the PATCH next door
    accepted the same fields and stored them. A list that drops what the
    editor writes is a save that can never be verified.

    ``system_prompt`` and ``persona_prompt`` MUST NOT be: ``GET /ai/agents``
    is gated on tenant authentication only, not on ``settings:write``, so
    anything in this model is readable by every member of the tenant. The
    prompts are a business secret, not governance state, so they stay on the
    row and off the contract — they ride only on the settings:read detail
    route (``GET /ai/agents/{agent_id}``).
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    name: str
    description: str | None
    model: str | None
    temperature: float
    max_output_tokens: int | None
    run_limits: dict[str, Any] = Field(
        description="Per-agent execution guardrails; omitted keys use runtime defaults."
    )
    is_active: bool
    version: int
    # Agent-config block (UX pass 2026-12-06, bug 3): the settings page reads
    # and saves these through this list. ``personality`` carries the owner's
    # own tone/instructions, not a secret — the same member already hears the
    # agent speak them in every chat turn.
    voice_id: str | None = None
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    personality: dict[str, Any] = Field(default_factory=dict)
    autonomy: dict[str, Any] = Field(default_factory=dict)
    memory_auto_save: bool | None = None
    handoff_rules: str | None = None
    channels: list[str] | None = None


class ToolCallOut(BaseModel):
    name: str
    status: str
    error: str | None = None


# ------------------------------------------------------------------ memories 158


class MemoryOut(BaseModel):
    """§158: the review surface IS a state machine, so the state is the contract.

    ``source`` is the provenance that separates "customer said X" from "system
    verified X"; the three timestamps are the audit trail of the review. A claim
    whose retirement stamp can quietly stop being sent is not reviewable, which
    is why every field here is declared and the builder in ``router.py`` is
    compared against it in both directions.
    """

    id: UUID
    kind: str = Field(description="summary | preference | fact")
    content: str
    source: str = Field(
        description="customer_stated | system_verified | agent_inferred | staff_entered"
    )
    status: str = Field(description="active | invalidated")
    confidence: float | None
    customer_id: UUID | None
    conversation_id: UUID | None
    actor_id: UUID | None = Field(description="§158: which staff member wrote the claim.")
    created_at: str | None
    verified_at: str | None
    invalidated_at: str | None
    expires_at: str | None


class MemoryList(BaseModel):
    items: list[MemoryOut]
    next_cursor: str | None = Field(default=None, description="Keyset position, or None.")


# ------------------------------------------------------------------ approvals 135


class ApprovalOut(BaseModel):
    """One row of the §135 queue, with the binding that makes it a decision.

    ``payload_hash`` is the SHA-256 of the arguments the human approved; without
    it on the wire a reviewer cannot tell an approval that covers
    ``create_order(quantity=1)`` from one that covers the action NAME (gate review
    G-02). ``approved_by_user_id``/``decided_at``/``consumed_at`` are who, when and
    whether the grant was actually spent.
    """

    id: UUID
    status: str = Field(description="PENDING | APPROVED | REJECTED | EXPIRED | CANCELLED")
    action: str
    risk_level: str = Field(description="LOW | MEDIUM | HIGH")
    entity_type: str
    entity_id: str
    conversation_id: UUID | None
    run_id: UUID | None
    payload: dict[str, Any]
    payload_hash: str | None = Field(
        default=None,
        description="§135 G-02: digest of the approved arguments. NULL means the "
        "approval is unbound and the gate will not match it.",
    )
    requested_by: str
    expires_at: str | None
    decided_at: str | None
    consumed_at: str | None
    approved_by_user_id: UUID | None
    rejection_reason: str | None
    created_at: str | None


class ApprovalList(BaseModel):
    """The queue, and whether it is longer than what it shows."""

    items: list[ApprovalOut]
    truncated: bool = Field(
        description="True when the page was cut: §135's queue must never present a "
        "bounded read as the complete set of decisions owed."
    )


class ApprovalDecisionOut(ApprovalOut):
    """The decide echo: the same approval, plus what the decision did to the run."""

    resumed: bool = Field(
        description="True when approving re-enqueued the conversation for the gated action."
    )


# ----------------------------------------------------------------- provider policy


class PolicyOut(BaseModel):
    """§43 egress governance for one provider — every term staff may declare."""

    id: UUID
    provider: str
    status: str = Field(description="allowed | denied")
    allowed_models: list[str]
    pii_redaction_required: bool
    data_classification: str
    data_residency: str | None = Field(description="§43 region the data may not leave.")
    retention_terms: str | None = Field(description="§43 documented provider retention terms.")
    notes: str | None
    updated_at: str | None


class PolicyList(BaseModel):
    items: list[PolicyOut]


# ------------------------------------------------------------------- evaluations


class EvaluationOut(BaseModel):
    """§169: one evaluation, including the rollout state that gates the canary."""

    id: UUID
    agent_id: UUID
    prompt_version: int
    dataset_ref: str | None
    status: str = Field(description="pending | running | passed | failed | approved | rolled_back")
    quality_metrics: dict[str, Any]
    rollout_status: str = Field(description="none | canary[_pct] | full | rolled_back")
    notes: str | None
    created_at: str | None
    updated_at: str | None


class EvaluationList(BaseModel):
    items: list[EvaluationOut]


# ------------------------------------------------------------------------- trace


class TraceModelCallOut(BaseModel):
    """One provider call: the §44 evidence, with its cost as money (§47)."""

    id: UUID
    alias: str | None
    provider: str | None
    model: str | None
    tokens_in: int
    tokens_out: int
    cost: AmountString
    latency_ms: int | None
    status: str


class TraceToolCallOut(BaseModel):
    id: UUID
    name: str
    status: str
    error: str | None
    duration_ms: int | None
    result: dict[str, Any] | None


class TraceRunSummaryOut(BaseModel):
    """The run-level fields — the list shape :meth:`AITraceService.by_correlation`
    returns, and the base of the admin view below."""

    run_id: UUID
    agent_id: UUID
    conversation_id: UUID | None
    status: str
    tokens_in: int
    tokens_out: int
    cost: AmountString
    error: str | None
    started_at: str | None
    finished_at: str | None
    created_at: str | None
    correlation_id: str | None = Field(
        description="Resolved from the run's input JSONB — agent_runs has no such column."
    )
    causation_id: str | None = Field(
        description="Resolved from the run's input JSONB — agent_runs has no such column."
    )
    agent_version: int | None = Field(
        description=(
            "Resolved from the run's input/output JSONB — agent_runs has no such column. "
            "It is the field that says WHICH version of the agent answered, so a trace "
            "that drops it cannot be attributed to a rollout."
        )
    )
    model: str | None = Field(
        description="Resolved from the run's input/output JSONB — agent_runs has no such column."
    )


class TraceRunOut(TraceRunSummaryOut):
    """One run with its model and tool children (§44's admin view).

    ``prompt_version``/``retries``/``policy_decisions``/``request_id`` are the
    §44 fields the schema records nowhere; the service reports them as None/[]
    rather than inventing a column, and they stay present so the shape is stable.
    """

    provider: str | None
    alias: str | None
    latency_ms: int | None
    model_latency_ms: int
    fallback: bool
    tools: list[str]
    errors: list[str]
    model_calls: list[TraceModelCallOut]
    tool_calls: list[TraceToolCallOut]
    prompt_version: int | None
    retries: int | None
    policy_decisions: list[dict[str, Any]]
    request_id: str | None


class TraceSummaryOut(BaseModel):
    """The rollup. ``total_cost`` is money; the counts beside it are counts."""

    days: int
    since: str
    runs: int
    failures: int
    fallback_count: int
    tokens_in: int
    tokens_out: int
    total_tokens: int
    total_cost: AmountString


class TraceCorrelationOut(BaseModel):
    """Every run that belongs to one customer interaction — how a handoff is followed."""

    correlation_id: str
    runs: list[TraceRunSummaryOut]


# -------------------------------------------------------------------- usage §47/55


class UsageDayOut(BaseModel):
    date: str
    tokens_in: int
    tokens_out: int
    cost: AmountString


class UsageTotalsOut(BaseModel):
    """The period total the ROUTE computes (§55 forbids the browser from doing it)."""

    cost: AmountString
    tokens_in: int
    tokens_out: int


class UsageSummaryOut(BaseModel):
    days: int
    summary: list[UsageDayOut]
    totals: UsageTotalsOut


# ------------------------------------------------------- budget policy + model gating (G8)
#
# The owner-facing cost surface: the monthly cap on ``ai_budget_policies``
# (which the §42 reserve/settle engine already enforces) and the per-model
# allow-list on ``ai_provider_policies`` (which the §43 gateway check already
# enforces). Money is AmountString (§47/ADR-053); ratios stay numbers.


class BudgetAgentSpendOut(BaseModel):
    """Month-to-date spend for one bucket — an agent, or the platform bucket."""

    agent_id: str | None
    name: str | None
    cost: AmountString


class BudgetPolicyOut(BaseModel):
    hard_cap: AmountString
    soft_cap: AmountString | None
    warning_threshold: int
    on_exceed: str
    fallback_alias: str | None
    # "tenant_policy" when the owner set the cap, "default" when the
    # deployment default governs — the UI labels a default as such.
    cap_source: str
    month_spend: AmountString
    day_spend: AmountString
    ratio_percent: float
    hard_stopped: bool
    agents: list[BudgetAgentSpendOut]


class BudgetPolicyUpdate(BaseModel):
    """Partial update: only the fields present are changed.

    ``soft_cap=None`` clears the soft tier. ``hard_cap=None`` is rejected by
    the service — a cap must be a number, and "no cap" is not a value the
    owner can store (the deployment default governs when no row exists).
    """

    hard_cap: Decimal | None = None
    soft_cap: Decimal | None = None
    warning_threshold: int | None = None
    on_exceed: str | None = None
    fallback_alias: str | None = None


class ModelAliasOut(BaseModel):
    alias: str
    # "cheap" (fast/cheap/embedding/fallback) or "expensive" (strong/omni).
    tier: str
    provider: str | None
    model: str | None
    configured: bool
    # None when the alias is unconfigured — there is no model to gate.
    allowed: bool | None
    # no_policy | any | listed | not_listed | provider_denied | unconfigured
    allowed_reason: str
    provider_status: str | None


class ProviderPolicySummaryOut(BaseModel):
    provider: str
    status: str
    allowed_models: list[str]
    # False when no known alias resolves to this provider — a row the
    # alias list cannot show, surfaced here so it is never hidden.
    managed: bool


class ModelGatingOut(BaseModel):
    gating_enabled: bool
    models: list[ModelAliasOut]
    providers: list[ProviderPolicySummaryOut]


class ModelGatingUpdate(BaseModel):
    """Enable gating, optionally with an explicit allow-list of aliases.

    With ``gating_enabled=True`` and no list, the service seeds the CHEAP
    aliases only — expensive models stay OFF until the owner opts in.
    """

    gating_enabled: bool
    allowed_aliases: list[str] | None = None


# ------------------------------------------------------------------ handovers §37/150

#: §150: the closed vocabulary a human records when closing a handover. A
#: fixed set is what makes "did the customer get answered?" computable; the
#: free-text half is `outcome_note`.
HANDOVER_OUTCOMES = ("answered", "no_action_needed", "customer_unreachable", "other")


class HandoverResolveRequest(BaseModel):
    outcome: str | None = Field(
        default=None,
        description=" | ".join(HANDOVER_OUTCOMES),
    )
    note: str | None = Field(default=None, max_length=2000)


class HandoverOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    run_id: UUID | None = None
    reason: str
    status: str
    claimed_by_user_id: UUID | None = None
    note: str | None = None
    created_at: str | None = None
    # §150 outcome half: who closed it, when, and with what result. NULL on
    # rows resolved before the outcome columns existed — that is the honest
    # "we do not know", never a backfilled guess.
    resolved_by_user_id: UUID | None = None
    resolved_at: str | None = None
    outcome: str | None = None
    outcome_note: str | None = None
    packet: dict = Field(default_factory=dict)
    # Assignee/SLA/escalation (I10): who owes the reply, when it is due,
    # and how many times the sweep has had to shout about it.
    assigned_to_user_id: UUID | None = None
    sla_deadline_at: str | None = None
    escalated_at: str | None = None
    escalation_level: int = 0


class HandoverList(BaseModel):
    items: list[HandoverOut]
    total: int


class FeedbackSnapshotOut(BaseModel):
    customer_message: str | None = None
    ai_reply: str | None = None
    channel: str | None = None
    conversation_id: str | None = None
    tools_tried: list[dict] = Field(default_factory=list)


class FeedbackOut(BaseModel):
    id: UUID
    conversation_id: UUID | None = None
    message_id: UUID | None = None
    run_id: UUID | None = None
    created_by_user_id: UUID
    rating: str
    reason: str | None = None
    note: str | None = None
    snapshot: FeedbackSnapshotOut = Field(default_factory=FeedbackSnapshotOut)
    status: str
    promoted_case_ref: str | None = None
    created_at: str | None = None


class FeedbackList(BaseModel):
    items: list[FeedbackOut]
    total: int


class EvalCaseExpectOut(BaseModel):
    min_reply_chars: int | None = None
    reply_must_not_contain: list[str] = Field(default_factory=list)
    handover: bool | None = None


class EvalCaseTurnOut(BaseModel):
    customer: str
    expect: EvalCaseExpectOut


class EvalCaseOut(BaseModel):
    id: str
    category: str
    risk: str
    title: str
    channel: str
    source: str
    turns: list[EvalCaseTurnOut]
    rubric: list[str] = Field(default_factory=list)
    feedback_id: str
    judged_reply: str = ""
    tools_tried: list[dict] = Field(default_factory=list)


class FeedbackPromoteOut(BaseModel):
    feedback: FeedbackOut
    case: EvalCaseOut


class FeedbackExportOut(BaseModel):
    items: list[EvalCaseOut]
    total: int


class ProductionEvalOutcomeOut(BaseModel):
    agent_id: str
    outcome: str
    evaluation_id: str | None = None
    sample_runs: int
    finding_rate: float | None = None
    findings: dict[str, int] = Field(default_factory=dict)


class ProductionEvalOut(BaseModel):
    items: list[ProductionEvalOutcomeOut]
