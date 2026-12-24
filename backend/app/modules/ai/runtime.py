"""Agent runtime — the model loop that turns a user message into an answer.

Flow: load agent + its tools -> create agent_runs row -> build messages ->
loop (chat via gateway; execute requested tools through the registry and
policy) -> finalize the run. Exceptions mark the run failed and re-raise.

The model NEVER touches SQL: every business action goes through
app.modules.ai.tools, gated by the agent's tool policy.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import get_settings
from app.core.errors import DomainError, ExternalProviderError, NotFoundError
from app.modules.ai.constants import (
    VOICE_ECHO_SENTINEL,
    VOICE_NO_TRANSCRIPT_MARKER_PREFIX,
    VOICE_TURN_MARKER_PREFIX,
)
from app.modules.ai.gateway import (
    ALIASES,
    AIBudgetFallbackRequested,
    AIGateway,
    estimate_cost,
)
from app.modules.ai.guardrails import analytics_guardrail, default_guardrail, screen_inbound
from app.modules.ai.models import Agent, AgentRun, AgentTool, ToolCall
from app.modules.ai.multimodal import (
    _assistant_tool_call,
    _customer_user_content,
    _omni_audio_content_part,
)
from app.modules.ai.prompts import AWAITING_APPROVAL_MESSAGE, DEFAULT_SYSTEM_PROMPT
from app.modules.ai.providers import ToolCallRequest
from app.modules.ai.tools import tool_to_openai_schema  # noqa: E402
from app.modules.ai.usage import record_usage  # noqa: E402
from app.modules.conversations import models as _conversations_models  # noqa: E402,F401
from app.modules.conversations.voice import omni_audio_format  # noqa: E402

# Importing the conversations models registers their tables in the shared
# metadata so agent_runs' FK to conversations.id resolves even when the AI
# runtime is used in a process that never touched the conversations module.

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 5
_FINAL_STEP_INSTRUCTION = (
    "دي آخر خطوة: مفيش أدوات تاني. اكتب دلوقتي ردك بناءً على اللي لقيته "
    "والمعلومات اللي عندك بس. لو بحثت ومفيش نتيجة، قول بصراحة إن اللي "
    "اتسأل عنه مش موجود دلوقتي. متخترعش رقم ومتسكتش."
)
HISTORY_MESSAGES = 10

# Outbound rows whose send did not land: "failed" is terminal and "unknown" is
# a result that went missing mid-flight (conversations/models.py:172). Neither
# is a turn the customer read.
_UNDELIVERED_OUTBOUND_STATUSES = frozenset({"failed", "unknown"})
DEFAULT_RUN_LIMITS = {
    "max_steps": MAX_ITERATIONS,
    "max_tool_calls": 10,
    "max_wall_time_seconds": 120,
}
RUN_LIMITS_CEILINGS = {
    "max_steps": 25,
    "max_tool_calls": 100,
    "max_wall_time_seconds": 900,
}


def _run_limits(agent: Agent) -> dict[str, int]:
    """Return bounded per-agent limits while preserving old agent rows."""
    configured = agent.run_limits if isinstance(agent.run_limits, dict) else {}
    limits: dict[str, int] = {}
    for name, default in DEFAULT_RUN_LIMITS.items():
        try:
            value = int(configured.get(name, default))
        except (TypeError, ValueError):
            value = default
        limits[name] = max(1, min(value, RUN_LIMITS_CEILINGS[name]))
    return limits


#: Sentence terminators that prove a spoken clause is complete. A
#: terminator must be followed by whitespace: ``3.5`` is a figure,
#: not a full stop.
_SENTENCE_TERMINATORS = ".!؟?؛…"


class _ToolRoundDeltaGate:
    """Hold a tool round's content until it is provably the answer.

    A spoken turn caps tool rounds at one, so a direct answer is
    written in the TOOL round itself — and that round never streamed:
    ``on_delta`` rode only the final (tools-off) round a direct
    answer never reaches. Measured 2026-12-19: brain 7,169 ms,
    model 3,381 ms, first audio 7,403 ms, one streamed sentence at
    turn end. The content must stream, but a preamble before a tool
    call must never be spoken as the answer.

    The gate buffers deltas and releases them only when a complete
    sentence (or a long clause at an Arabic comma) exists AND no
    tool call has started. ``tool_call_started`` — fired by the
    provider on the first tool-call fragment, not the completed
    call — drops the buffer unspoken and mutes the rest of the
    round. Once released, later deltas pass through; if a tool call
    still follows, its results drive the final round and the
    carrier dedupes the spoken prefix against the final text.
    """

    def __init__(self, on_delta: Callable[[str], Awaitable[None]]) -> None:
        self._on_delta = on_delta
        self._buffer: list[str] = []
        self.released = False
        self.tool_started = False

    def reset(self) -> None:
        """A retry/fallback attempt writes a fresh round."""
        self._buffer.clear()
        self.released = False
        self.tool_started = False

    async def tool_call_started(self) -> None:
        self.tool_started = True
        self._buffer.clear()

    @staticmethod
    def _provably_answer(text: str) -> bool:
        for index, char in enumerate(text[:-1]):
            if char in _SENTENCE_TERMINATORS and text[index + 1].isspace():
                return True
            if char == "\n" and text[:index].strip():
                return True
        # A long clause at an Arabic comma is answer prose, not a
        # preamble, and TTS can start on it while the model writes
        # the rest — waiting for the full stop was most of the wait
        # on a two-sentence spoken answer.
        comma = text.rfind("،")
        if comma >= 24 and len(text) >= 40:
            return True
        return len(text) >= 120

    async def delta(self, text: str) -> None:
        if not text or self.tool_started:
            return
        if self.released:
            await self._on_delta(text)
            return
        self._buffer.append(text)
        joined = "".join(self._buffer)
        if self._provably_answer(joined):
            self.released = True
            self._buffer.clear()
            await self._on_delta(joined)


def _canary_chosen(
    canary_percent: int,
    conversation_id: uuid.UUID | None,
    inbound_message_id: uuid.UUID | str | None,
    agent_id: uuid.UUID,
) -> bool:
    """Deterministic canary bucket for one run.

    Conversations bucket by their own id (the same conversation must not flip
    between stable and candidate across retries). Conversation-less agents —
    the analyst today, future job/API agents — bucket by the inbound event id
    when the caller carries one. With NEITHER id there is nothing stable to
    bucket by: seeding on the agent id put every run of that agent in the
    SAME bucket, so its canary was all-or-nothing and §169's metric
    comparison never had a split. A run-scoped bucket (fresh uuid per run)
    splits statistically and is the correct unit for one-shot reports — a
    retried report is a new run, and its idempotency is the caller's concern,
    not the version router's.
    """
    if canary_percent <= 0:
        return False
    if conversation_id is not None:
        seed: bytes = conversation_id.bytes
    elif inbound_message_id is not None:
        seed = str(inbound_message_id).encode()
    else:
        seed = uuid.uuid4().bytes
    return int(hashlib.md5(seed).hexdigest(), 16) % 100 < canary_percent


def _tool_for(agent_tool: AgentTool):
    """The registered ToolSpec for an agent tool row, or None if unknown."""
    from app.modules.ai.tools import get_tool

    return get_tool(agent_tool.name)


def _tools_the_asker_may_use(agent_tools: list[AgentTool], permissions) -> list[AgentTool]:
    """Keep the agent-tool rows whose registered spec the asker is allowed to see.

    An unregistered name has no spec to read a requirement from, so it is kept: it is already
    answered as "unknown tool" at execution, and hiding it here would only change the message.
    """
    from app.modules.ai.tools import tools_visible_to

    specs = {t.name: _tool_for(t) for t in agent_tools}
    known = [spec for spec in specs.values() if spec is not None]
    allowed = {spec.name for spec in tools_visible_to(known, permissions)}
    return [t for t in agent_tools if specs[t.name] is None or t.name in allowed]


@dataclass(slots=True)
class AgentRunResult:
    content: str | None
    run_id: uuid.UUID | None = None
    tool_calls_made: list[dict] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    # §41: the output-guardrail verdict, always populated. `content` is None
    # whenever this is not "allow", so a caller cannot accidentally send
    # unguarded text even if it forgets to check.
    guardrail_decision: str = "allow"
    guardrail_reason: str | None = None
    # §13: media the runner collected SERVER-SIDE from resolve_product_media
    # calls — [{image_id, image_url, alt}] with URLs minted here (capped at
    # four), never shown to the model. hooks delivers these after the text.
    media: list[dict] = field(default_factory=list)
    # Products this run showed or referenced — referent context for the
    # customer agent's state layer ("التاني" needs to know what was shown).
    shown_product_ids: list[str] = field(default_factory=list)
    agent_version: int = 1
    model: str | None = None
    # The concrete model behind the alias — provenance, not a label: "fast"
    # means nothing to a reader three months from now, the resolved name does.
    model_name: str | None = None
    provider: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


class _PreStageOutcome(NamedTuple):
    """What the pre-loop per-kind hook stage produced.

    ``failure_reason`` is a short stable token (``hook_not_resolved``,
    ``context_builder_failed``, ``pre_run_hook_failed``) for the guardrail
    verdict and run.error; None means the stage passed.
    """

    context_lines: str | None
    failure_reason: str | None = None
    failure_detail: str | None = None


def _memory_line(memory) -> str:
    """One annotated memory line (§158 / ADR-036).

    "Customer said X" and "the AI guessed X" must not read the same to the
    model: every line carries its source, confidence, and whether a system
    event or staff review verified it. Unverified claims are shouted — an
    agent that repeats an unverified inference as fact is exactly the failure
    §158 exists to prevent.
    """
    confidence = float(memory.confidence) if memory.confidence is not None else 0.5
    verified = memory.verified_at is not None or memory.source == "system_verified"
    stamp = "VERIFIED" if verified else "UNVERIFIED"
    return f"- ({memory.source}, confidence={confidence:.2f}, {stamp}) {memory.content}"


#: A side effect already performed, in the sense `tool_calls.idempotency_key`
#: means one: the handler ran, whatever it wrote is in the database.
_EXECUTED_TOOL_STATUSES = frozenset({"ok", "error"})


def compute_tool_idempotency_key(
    *,
    risk_level: str,
    conversation_id: uuid.UUID | None,
    inbound_message_id: uuid.UUID | str | None,
    run_id: uuid.UUID,
    tool_call_id: str,
    tool_name: str,
    arguments: dict | None,
    status: str,
) -> str | None:
    """The key that makes `uq_tool_calls_tenant_idempotency` dedupe a call (§15-16).

    Read-only tools (LOW) key on the run and the provider's tool_call id, because
    repeating a read costs nothing and two `check_stock` calls in one turn are
    usually about different variants — keying them by tool name alone would hand
    the model the first answer for the second question.

    Side-effecting tools (HIGH/MEDIUM) key SEMANTICALLY on conversation + inbound
    message + tool + arguments, without the run id, so a retried message cannot
    double-order.

    An `awaiting_approval` row claims NO key. It records an intent to ask, not a
    side effect that happened — and the approval flow is *designed* to run this
    exact semantic call again after a human grants it. Keying the park meant the
    resume's own park row occupied the key, the real execution's audit insert lost
    the unique-constraint race to it, and the code returned that row's
    `awaiting_approval` outcome: the approved order was created, the customer was
    told it was still pending forever, and the governance record said nothing
    happened.
    """
    if status not in _EXECUTED_TOOL_STATUSES:
        return None
    if risk_level in ("HIGH", "MEDIUM") and conversation_id is not None:
        args_hash = hashlib.sha256(
            json.dumps(arguments or {}, sort_keys=True).encode()
        ).hexdigest()[:16]
        msg_key = str(inbound_message_id) if inbound_message_id else str(run_id)
        return f"se:{conversation_id}:{msg_key}:{tool_name}:{args_hash}"
    return f"{run_id}:{tool_call_id}"


class AgentRunner:
    def __init__(self, gateway: AIGateway | None = None) -> None:
        self.gateway = gateway or AIGateway()

    # ------------------------------------------------------------ public ---

    async def run(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        agent_id: uuid.UUID,
        conversation_id: uuid.UUID | None = None,
        inbound_message_id: uuid.UUID | str | None = None,
        user_message: str,
        customer_id: uuid.UUID | None = None,
        system_prompt: str | None = None,
        # §132: untrusted context, separate from system prompt
        knowledge_context: str | None = None,
        # System-owned conversation facts (customer name, shown items, vision
        # results) — injected under their OWN label, never wearing the
        # knowledge one: a customer name is not a retrieved snippet, and a
        # knowledge-failure turn would otherwise look like it served one.
        context_lines: str | None = None,
        # SI chat: bounded prior turns, server-built from ai_chat_messages.
        # Narrative context only — never numeric authority; facts are
        # re-queried per turn by the deterministic tools.
        history: list[dict] | None = None,
        # The coordinator's server-side photo verdict for this turn: the
        # classified kind gates find_product_by_image (the model cannot
        # re-propose a kind the server already refused) and a precomputed
        # MatchResult is REUSED instead of re-running the paid pipeline.
        vision_state: dict | None = None,
        # WHO is asking, as the permission codes they hold. ``None`` = unknown asker: only the
        # tools with no ``requires`` are shown (fails closed, see ``tools_visible_to``). The
        # customer agent never sets it and so never sees a gated tool; the owner chat does.
        actor_permissions: set[str] | frozenset[str] | None = None,
        # A fixed style line chosen by the server from a closed list (never shop-typed text), added
        # after the persona. ``None`` (every caller but the owner assistant) changes nothing.
        style_directive: str | None = None,
        # Delivered the answer as it is written, for a turn whose reader is a live stream. Only
        # the round that writes (no tools offered) is streamed; ``None`` keeps every other caller
        # waiting for the whole completion exactly as before.
        on_delta: Callable[[str], Awaitable[None]] | None = None,
        # Each tool outcome the moment it finishes (completion order), for a
        # carrier that can use a finished part before the whole turn ends
        # (live voice). ``None`` keeps every other caller exactly as before.
        on_tool_result: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        # A spoken turn caps tool rounds below the kind's bound: voice
        # latency is heard, chat latency is seen. Same model, same tools,
        # parallel calls in the rounds that remain.
        max_tool_rounds_override: int | None = None,
        # A spoken answer is two short sentences; capping its output budget
        # caps generation time. Same model — only the length bound differs.
        max_output_tokens_override: int | None = None,
        # Which interface this turn arrived on ("chat" | "voice"). One
        # brain, one tool surface, one policy either way; the channel is
        # recorded by the v2 kernel shadow wiring, never branched on.
        channel: str = "chat",
        # Topic-scoped tool routing (Batch N): explicit caller context
        # (page/topic), never inferred from the question. ``None`` (every
        # caller that does not declare a topic) offers the full surface
        # exactly as before; a topic narrows only the si_* tools to that
        # topic's set (topics.py), so flag-gated prepare/marketing tools
        # keep their own gates.
        tool_topics: tuple[str, ...] | None = None,
    ) -> AgentRunResult:
        # An unrecognised AI_V2_RUNTIME_WIRING value is an operator typo:
        # fail loudly BEFORE the first paid model call rather than silently
        # meaning "off" (or, worse, believing the kernel is enforcing).
        from app.modules.ai.kernel.runtime_wiring import runtime_wiring_mode

        runtime_wiring_mode()
        agent = await self._load_agent(session, tenant_id, agent_id)
        # Fail BEFORE the first paid model call when the kind has no definition:
        # an unregistered kind used to be discovered only after the loop, so a
        # deployment typo spent money and then blocked the answer.
        from app.modules.ai.core.registry import AgentRegistry

        definition = AgentRegistry.get_or_none(agent.kind)
        if definition is None:
            # The block itself is free (nothing was paid), but the attempt must
            # stay AUDIT-VISIBLE: a run row with no trace is how a deployment
            # typo hides as "the agent is quiet". The full run-row metadata
            # (canary, version) needs the definition, so this row is minimal —
            # status vocabulary is the run table's own ("running | succeeded |
            # failed | ...").
            logger.error("ai.unknown_agent_kind agent=%s kind=%s", agent.id, agent.kind)
            blocked_run = AgentRun(
                tenant_id=tenant_id,
                agent_id=agent.id,
                conversation_id=conversation_id,
                status="failed",
                input={
                    "message": user_message,
                    "customer_id": str(customer_id) if customer_id else None,
                    "agent_version": getattr(agent, "version", 1),
                    "model": self._alias_for(agent),
                    "model_name": agent.model,
                },
                error="unknown_agent_kind",
                tokens_in=0,
                tokens_out=0,
                started_at=_now(),
                finished_at=_now(),
            )
            session.add(blocked_run)
            await session.flush()
            return AgentRunResult(
                content=None,
                run_id=blocked_run.id,
                guardrail_decision="block",
                guardrail_reason="unknown_agent_kind",
            )
        agent_tools = await self._load_agent_tools(
            session, tenant_id, agent_id, agent_kind=agent.kind
        )
        # FIHRIST v2 Phase 10: prepare tools are offered only while their
        # flag is shadow (chat and voice, this one surface). They are
        # transient rows, never persisted AgentTool rows: flag off (the
        # default) nothing is registered or appended and the surface is
        # exactly as before; shadow appends before the asker/version
        # filters below, so permission and policy narrowing apply to
        # them exactly as to every other tool. A flag typo raises here,
        # before the first paid model call.
        prepare_enabled = ()
        if agent.kind == "sales_intelligence":
            from app.modules.ai.prepare_tools import (
                enabled_prepare_tools,
                register_prepare_tools,
            )

            prepare_enabled = enabled_prepare_tools()
            # Brand Marketing Control API tool: same one surface for chat
            # and voice, offered only while its flag is shadow/on.
            from app.modules.ai.marketing_control_tool import (
                TOOL_NAME as _MKT_TOOL,
            )

            # Flag off: neither marketing tool is offered. si_marketing
            # rides the persisted default rows, so without this strip the
            # model was shown a surface whose handler can only refuse.
            from app.modules.ai.marketing_control_tool import (
                marketing_control_enabled,
                register_marketing_control_tool,
                strip_marketing_tools_when_off,
            )

            agent_tools = strip_marketing_tools_when_off(
                agent_tools, enabled=marketing_control_enabled()
            )
            if marketing_control_enabled():
                register_marketing_control_tool()
                if _MKT_TOOL not in {tool.name for tool in agent_tools}:
                    agent_tools = agent_tools + [
                        AgentTool(
                            tenant_id=tenant_id,
                            agent_id=agent.id,
                            name=_MKT_TOOL,
                            policy={},
                            is_active=True,
                        )
                    ]
            if prepare_enabled:
                register_prepare_tools()
                present = {tool.name for tool in agent_tools}
                agent_tools = agent_tools + [
                    AgentTool(
                        tenant_id=tenant_id,
                        agent_id=agent.id,
                        name=tool.name,
                        policy={},
                        is_active=True,
                    )
                    for tool in prepare_enabled
                    if tool.name not in present
                ]
        # Filtering the ROWS once covers both layers: the model is only shown what is left, and a
        # call to a removed tool lands in "tool not enabled for this agent" at execution.
        agent_tools = _tools_the_asker_may_use(agent_tools, actor_permissions)
        if tool_topics:
            from app.modules.ai.agents.sales_intelligence.topics import tools_for_topics

            topic_tools = tools_for_topics(tool_topics)
            if topic_tools is not None:
                agent_tools = [
                    tool
                    for tool in agent_tools
                    if not tool.name.startswith("si_") or tool.name in topic_tools
                ]

        # §169: canary deployment decision — deterministic per conversation so
        # the same conversation does not flip between stable and candidate
        # across retries. Without AgentVersion rows the version itself cannot
        # switch yet, but the decision is recorded and the gate is live.
        canary_percent = 0
        try:
            from app.modules.ai.evaluation import AIEvaluationService

            canary_percent = await AIEvaluationService.get_canary_traffic_percent(
                session, tenant_id, agent_id
            )
        except Exception:
            logger.warning("ai.canary_check_failed agent=%s", agent_id, exc_info=True)
        canary_chosen = _canary_chosen(
            canary_percent, conversation_id, inbound_message_id, agent.id
        )

        agent_version_id, version_source, version_tool_policy = await self._resolve_agent_version(
            session, tenant_id, agent, canary_chosen=canary_chosen
        )
        # The published version's policy narrows the registry-authorized set
        # for this run; it can never widen it (filter is veto-only).
        if version_tool_policy:
            before = len(agent_tools)
            from app.modules.ai.versions import filter_agent_tools_by_policy

            agent_tools = filter_agent_tools_by_policy(agent_tools, version_tool_policy)
            if len(agent_tools) != before:
                logger.info(
                    "ai.tool_policy_narrowed run_agent=%s from=%d to=%d",
                    agent.id,
                    before,
                    len(agent_tools),
                )

        run = AgentRun(
            tenant_id=tenant_id,
            agent_id=agent.id,
            agent_version_id=agent_version_id,
            conversation_id=conversation_id,
            status="running",
            input={
                "message": user_message,
                "customer_id": str(customer_id) if customer_id else None,
                "agent_version": getattr(agent, "version", 1),
                "definition_version": definition.definition_version,
                "agent_version_id": str(agent_version_id) if agent_version_id else None,
                "model": self._alias_for(agent),
                "model_name": agent.model,
                "system_prompt_version": getattr(agent, "version", 1),
                "canary_percent": canary_percent,
                "canary_chosen": canary_chosen,
                "version_source": version_source,
            },
            started_at=_now(),
        )
        session.add(run)
        await session.flush()

        # §126: acquire the conversation lease INSIDE the runtime, so any
        # caller (not just the message-worker hook) is serialized. Two
        # concurrent AI runs on the same conversation would produce
        # conflicting state — duplicate orders, interleaved tool calls,
        # lost writes. The advisory lock is transaction-scoped and
        # reentrant, so the hook's own lease is a no-op.
        lease_cm = None
        if conversation_id is not None:
            from app.core.lease import conversation_lease

            lease_cm = conversation_lease(session, conversation_id)
            await lease_cm.__aenter__()

        try:
            # Per-kind extensibility hooks (Part B): context_builder and
            # pre_run_hook run BEFORE the model loop; resolution of ALL
            # declared hooks (post_run_hook included) is fail-closed here, so
            # an unresolvable hook fails the run before any paid model call
            # instead of being silently skipped.
            run_ctx: dict[str, Any] = {
                "run_id": run.id,
                "conversation_id": conversation_id,
                "inbound_message_id": inbound_message_id,
                "customer_id": customer_id,
                "knowledge_context": knowledge_context,
                "context_lines": context_lines,
            }
            pre = await self._run_pre_stage(
                session,
                tenant_id,
                agent=agent,
                definition=definition,
                run=run,
                run_ctx=run_ctx,
                context_lines=context_lines,
            )
            if pre.failure_reason is not None:
                run.status = "failed"
                run.error = f"{pre.failure_reason}: {(pre.failure_detail or '')[:500]}"
                run.finished_at = _now()
                await session.flush()
                logger.warning(
                    "ai.%s run=%s kind=%s detail=%s",
                    pre.failure_reason,
                    run.id,
                    agent.kind,
                    (pre.failure_detail or "")[:500],
                )
                # Contained, like unknown_agent_kind: a broken kind hook must
                # never crash the worker loop.
                return AgentRunResult(
                    content=None,
                    run_id=run.id,
                    guardrail_decision="block",
                    guardrail_reason=pre.failure_reason,
                )
            context_lines = pre.context_lines
            # Phase 10: bind channel/run server-side for prepare handlers
            # (recorded, never branched on) -- only when a prepare flag
            # is shadow; flag off binds nothing.
            from contextlib import nullcontext

            if prepare_enabled:
                from app.modules.ai.prepare_tools import bind_prepare_turn

                prepare_turn_cm = bind_prepare_turn(channel=channel, run_id=run.id)
            else:
                prepare_turn_cm = nullcontext()
            with prepare_turn_cm:
                result = await self._loop(
                    session,
                    tenant_id,
                    agent=agent,
                    agent_tools=agent_tools,
                    run=run,
                    conversation_id=conversation_id,
                    inbound_message_id=inbound_message_id,
                    user_message=user_message,
                    customer_id=customer_id,
                    system_prompt=system_prompt,
                    knowledge_context=knowledge_context,  # §132
                    context_lines=context_lines,
                    history=history,
                    vision_state=vision_state,
                    style_directive=style_directive,
                    on_delta=on_delta,
                    on_tool_result=on_tool_result,
                    max_tool_rounds_override=max_tool_rounds_override,
                    max_output_tokens_override=max_output_tokens_override,
                    channel=channel,
                )
        except Exception as exc:
            run.status = "failed"
            if isinstance(exc, ExternalProviderError):
                # The provider body can echo request content — the durable run
                # row carries the category, the traceback carries the detail.
                run.error = f"{type(exc).__name__}: model provider call failed"
            else:
                run.error = str(exc)
            # §42 integrity: the cap measures ai_usage, which used to be written
            # only when a run SUCCEEDED — a tenant hammering a failing/fallback
            # provider burned real billed tokens (the calls that landed inside
            # the doomed run) that never counted against the cap. The loop
            # keeps run.tokens_* current per call, so record what was billed.
            # Contained: if the loop died on a DB-level error the session is
            # unusable and this write would raise on its own — masking the
            # original failure. The usage record is lost there, the error is not.
            if run.tokens_in or run.tokens_out:
                try:
                    await record_usage(
                        session,
                        tenant_id,
                        agent_id=agent.id,
                        tokens_in=run.tokens_in,
                        tokens_out=run.tokens_out,
                        cost=estimate_cost(run.tokens_in, run.tokens_out, model=agent.model),
                    )
                except Exception:  # noqa: BLE001 — bookkeeping must not mask the failure
                    logger.warning("ai.failed_run_usage_unrecorded run=%s", run.id, exc_info=True)
            run.finished_at = _now()
            await session.flush()
            if isinstance(exc, DomainError):
                raise
            raise DomainError(f"agent run failed: {exc}") from exc
        finally:
            if lease_cm is not None:
                await lease_cm.__aexit__(None, None, None)

        # Per-kind post_run_hook: runs after the loop, BEFORE the run row is
        # finalized. Its produced content is re-screened by the SAME output
        # guardrail normal content passes (inside _run_post_stage); a hook
        # failure keeps the ORIGINAL result and is recorded in run.output.
        result, post_hook_note = await self._run_post_stage(
            session, tenant_id, agent=agent, definition=definition, run=run, result=result
        )

        if run.status == "running":
            run.status = "succeeded"
        run.output = {
            "content": result.content,
            "media": result.media,
            "shown_product_ids": result.shown_product_ids,
            "agent_version": getattr(agent, "version", 1),
            "definition_version": definition.definition_version,
            "agent_version_id": str(agent_version_id) if agent_version_id else None,
            "model": self._alias_for(agent),
            "model_name": result.model_name,
            "provider": getattr(agent, "provider", None) or "platform",
        }
        if post_hook_note is not None:
            run.output["post_hook_error"] = post_hook_note
        run.tokens_in = result.tokens_in
        run.tokens_out = result.tokens_out
        run.cost = estimate_cost(
            result.tokens_in, result.tokens_out, model=result.model_name or agent.model
        )
        run.finished_at = _now()
        await session.flush()

        # §38/§158/P1-17: raw AI run output is NOT automatically persisted as
        # agent_inferred memory by default — doing so injects past chat outputs
        # into future knowledge contexts without fact verification. Verified facts
        # are stored through explicit domain events and memory extraction only.

        await record_usage(
            session,
            tenant_id,
            agent_id=agent.id,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost=estimate_cost(
                result.tokens_in, result.tokens_out, model=result.model_name or agent.model
            ),
        )
        return result

    # ----------------------------------------------------------- private ---

    @staticmethod
    def _merge_context_lines(context_lines: str | None, lines: Any) -> str:
        """Append per-kind hook lines to the system-owned context.

        Each line is trimmed and length-capped so a hook cannot flood the
        prompt; the merged string rides the existing
        ``[Conversation context — system-owned facts]`` channel.
        """
        merged = list(context_lines.splitlines()) if context_lines else []
        for line in lines:
            text = str(line).strip()
            if text:
                merged.append(text[:500])
        return "\n".join(merged)

    async def _run_pre_stage(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        agent: Agent,
        definition: Any,
        run: AgentRun,
        run_ctx: dict[str, Any],
        context_lines: str | None,
    ) -> _PreStageOutcome:
        """Resolve ALL declared per-kind hooks (fail-closed), then run the
        pre-loop stages: context_builder first, then pre_run_hook.

        Resolution of every declared hook — post_run_hook included — happens
        here, before any paid model call: an unresolvable hook fails the run
        with ``hook_not_resolved`` rather than being silently skipped at its
        own stage. Stage exceptions are contained: the run is marked failed
        with a stable reason token and the caller returns a blocked result
        (a broken kind hook must never crash the worker loop). The
        pre_run_hook's returned dict merges into the run context — its
        entries ride the system-owned context lines channel.
        """
        from app.modules.ai.core.registry import HOOK_FIELDS, resolve_definition_hook

        for hook_field in HOOK_FIELDS:
            if not getattr(definition, hook_field, None):
                continue
            try:
                resolve_definition_hook(definition, hook_field)
            except ValueError as exc:
                logger.warning(
                    "ai.hook_not_resolved kind=%s run=%s field=%s detail=%s",
                    definition.kind,
                    run.id,
                    hook_field,
                    exc,
                )
                return _PreStageOutcome(context_lines, "hook_not_resolved", str(exc))

        builder = resolve_definition_hook(definition, "context_builder")
        if builder is not None:
            try:
                lines = await builder(session, tenant_id, agent, run_ctx)
            except Exception:
                logger.warning(
                    "ai.context_builder_failed kind=%s run=%s",
                    definition.kind,
                    run.id,
                    exc_info=True,
                )
                return _PreStageOutcome(context_lines, "context_builder_failed", None)
            if lines:
                context_lines = self._merge_context_lines(context_lines, lines)

        run_ctx["context_lines"] = context_lines
        pre_hook = resolve_definition_hook(definition, "pre_run_hook")
        if pre_hook is not None:
            try:
                extra = await pre_hook(session, tenant_id, agent, run_ctx)
            except Exception:
                logger.warning(
                    "ai.pre_run_hook_failed kind=%s run=%s",
                    definition.kind,
                    run.id,
                    exc_info=True,
                )
                return _PreStageOutcome(context_lines, "pre_run_hook_failed", None)
            if extra:
                context_lines = self._merge_context_lines(
                    context_lines, [f"{k}: {v}" for k, v in extra.items()]
                )
        return _PreStageOutcome(context_lines, None, None)

    async def _run_post_stage(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        agent: Agent,
        definition: Any,
        run: AgentRun,
        result: AgentRunResult,
    ) -> tuple[AgentRunResult, str | None]:
        """Run the declared post_run_hook; return (final result, output note).

        Contract: the hook may return None (keep the original result), a bare
        string (replaces result.content) or a full AgentRunResult. Hook-produced
        content is RE-SCREENED by the same output guardrail normal content
        passes — unguarded hook text is withheld, never delivered. A hook
        exception keeps the ORIGINAL result (a broken hook must not destroy a
        good answer); the caller records the returned note in run.output.
        (Resolution was already fail-closed in the pre-stage, so the lookup
        here is a cache hit.)
        """
        from app.modules.ai.core.registry import resolve_definition_hook

        if not getattr(definition, "post_run_hook", None):
            return result, None
        hook = resolve_definition_hook(definition, "post_run_hook")
        if hook is None:
            return result, None
        try:
            produced = await hook(session, tenant_id, agent, run, result)
        except Exception as exc:
            logger.warning(
                "ai.post_run_hook_failed kind=%s run=%s",
                definition.kind,
                run.id,
                exc_info=True,
            )
            return result, f"{type(exc).__name__}: {str(exc)[:500]}"
        if produced is None:
            return result, None
        if isinstance(produced, str):
            modified = replace(result, content=produced)
        elif isinstance(produced, AgentRunResult):
            # Spend accounting stays tied to the MAIN loop: a hook that made
            # its own model call must fold those tokens into the result ITSELF
            # (the SI coverage regen does exactly that) — the gateway writes
            # only an audit ModelCall row, not ai_usage. A hook returning a
            # bare AgentRunResult carries default ZERO tokens — copying them
            # onto the run row would silently erase the run's real cost.
            # Model provenance likewise stays the loop's unless the hook
            # explicitly named one.
            modified = replace(
                produced,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                model_name=produced.model_name or result.model_name,
            )
        else:
            logger.warning(
                "ai.post_run_hook_bad_return kind=%s run=%s type=%s",
                definition.kind,
                run.id,
                type(produced).__name__,
            )
            return result, f"post_run_hook returned unsupported type {type(produced).__name__}"
        if modified.content and modified.content != result.content:
            decision, reason = self._screen_output(
                definition, modified.content, modified.tool_calls_made
            )
            if decision != "allow":
                logger.warning(
                    "ai.post_hook_guardrail_%s run=%s reason=%s", decision, run.id, reason
                )
                modified = replace(
                    modified, content=None, guardrail_decision=decision, guardrail_reason=reason
                )
            else:
                modified = replace(modified, guardrail_decision="allow", guardrail_reason=None)
        return modified, None

    @staticmethod
    def _screen_output(
        defn: Any, content: str, tool_calls_made: list[dict]
    ) -> tuple[str, str | None]:
        """The §41 output guardrail in ONE place: normal loop content and
        post-hook content are screened by literally the same logic."""
        profile = getattr(defn, "guardrail_profile", "customer")
        if profile == "analytics":
            verdict = analytics_guardrail().evaluate(content, {"tool_results": tool_calls_made})
        else:
            verdict = default_guardrail(require_tool_evidence=True).evaluate(
                content, {"tool_results": tool_calls_made}
            )
        return verdict.decision, verdict.reason

    @staticmethod
    async def _load_agent(
        session: AsyncSession, tenant_id: uuid.UUID, agent_id: uuid.UUID
    ) -> Agent:
        agent = (
            await session.execute(
                select(Agent).where(
                    Agent.tenant_id == tenant_id,
                    Agent.id == agent_id,
                    Agent.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if agent is None:
            raise NotFoundError(f"agent {agent_id} not found")
        return agent

    @staticmethod
    async def _load_agent_tools(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent_id: uuid.UUID,
        agent_kind: str | None = None,
    ) -> list[AgentTool]:
        rows = (
            await session.execute(
                select(AgentTool)
                .where(
                    AgentTool.tenant_id == tenant_id,
                    AgentTool.agent_id == agent_id,
                    AgentTool.is_active.is_(True),
                )
                # The tool list is sent to the model before the messages, and the provider caches
                # that beginning only while it is byte-identical. An unordered read returns rows
                # in storage order, which changes after any update to them, so the same agent
                # sent its tools in a different order and lost the cache. Name order is stable.
                .order_by(AgentTool.name)
            )
        ).scalars()
        tools = list(rows.all())
        if agent_kind:
            from app.modules.ai.core.registry import AgentRegistry

            authorized = []
            for t in tools:
                if AgentRegistry.is_tool_authorized(agent_kind, t.name):
                    authorized.append(t)
                else:
                    logger.warning(
                        "ai.tool_isolation_unauthorized agent=%s kind=%s tool=%s",
                        agent_id,
                        agent_kind,
                        t.name,
                    )
            return authorized
        return tools

    @staticmethod
    async def _resolve_agent_version(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent: Agent,
        *,
        canary_chosen: bool,
    ) -> tuple[uuid.UUID | None, str, dict | None]:
        """Return (agent_version_id, version_source, tool_policy), and patch
        agent fields in-place.

        If a Deployment row exists, picks stable_version_id or candidate_version_id
        based on canary_chosen.  The agent's mutable row is left untouched in the
        database; only the in-memory instance is overridden for this run.

        The fallback policy is EXPLICIT, never silent: when no version wins,
        the mutable agent row runs and ``version_source`` records why
        (``fallback:<reason>`` into run.input, plus a log line) so an auditor
        can tell a canary-served answer from a row-served one. The third
        element is the winning version's tool policy — the Agent row has no
        policy of its own, so without a version the effective policy is None
        (registry authorization alone).
        """
        from app.modules.ai.models import AgentVersion, Deployment

        # `fully_rollout` is a LIVE deployment, not a dead one: it is the state
        # the evaluation service writes when a canary reached 100% and its
        # candidate was promoted to stable. Excluding it used to send every
        # post-canary run back to the mutable settings fallback — the exact
        # un-pinned execution the version platform exists to prevent. Only
        # `rolled_back` (traffic deliberately withdrawn) falls through.
        deployment = (
            await session.execute(
                select(Deployment).where(
                    Deployment.tenant_id == tenant_id,
                    Deployment.agent_id == agent.id,
                    Deployment.status.in_(("active", "fully_rollout")),
                )
            )
        ).scalar_one_or_none()
        if deployment is None:
            return None, "fallback:no_deployment", None

        version_id = (
            deployment.candidate_version_id
            if canary_chosen and deployment.candidate_version_id
            else deployment.stable_version_id
        )
        if version_id is None:
            return None, "fallback:no_version_selected", None

        version = (
            await session.execute(
                select(AgentVersion).where(
                    AgentVersion.tenant_id == tenant_id,
                    AgentVersion.id == version_id,
                    AgentVersion.status == "published",
                )
            )
        ).scalar_one_or_none()
        if version is None:
            logger.warning(
                "ai.version_fallback agent=%s version=%s reason=version_not_published",
                agent.id,
                version_id,
            )
            return None, "fallback:version_not_published", None

        # Override in-memory agent config for this run only. set_committed_value
        # rewrites the attribute's LOADED state without creating pending
        # history — a plain assignment would dirty the session-attached row and
        # the next flush (the AgentRun insert) would write the snapshot's
        # prompt/model/limits back onto the mutable agents table, silently
        # reverting every merchant edit while a deployment is active.
        if version.system_prompt is not None:
            set_committed_value(agent, "system_prompt", version.system_prompt)
        if version.persona_prompt is not None:
            set_committed_value(agent, "persona_prompt", version.persona_prompt)
        if version.model is not None:
            set_committed_value(agent, "model", version.model)
        if version.temperature is not None:
            set_committed_value(agent, "temperature", version.temperature)
        if version.max_output_tokens is not None:
            set_committed_value(agent, "max_output_tokens", version.max_output_tokens)
        if version.run_limits:
            set_committed_value(agent, "run_limits", version.run_limits)
        # The seven redesign fields are versioned exactly like the six above:
        # publish snapshots them (versions.py) and the runtime executes the
        # snapshot, never the live row. Before this, PATCH could change
        # autonomy/personality/voice/channels on the live row and the very next
        # run would execute the un-published change — no publish, no canary, no
        # rollback — while the version claimed to govern the agent. A None
        # snapshot is a real published value (NULL channels = all channels,
        # NULL memory_auto_save = inherit, NULL voice_id = env default), so it
        # overlays too; only the JSONB dicts keep their server default {}.
        # (A version published before the redesign carries {} for the new
        # fields: in production no such version exists — the migration has not
        # run there — and in dev it means "no personality overrides".)
        set_committed_value(agent, "personality", dict(version.personality or {}))
        set_committed_value(agent, "voice_id", version.voice_id)
        set_committed_value(agent, "voice_settings", dict(version.voice_settings or {}))
        set_committed_value(agent, "autonomy", dict(version.autonomy or {}))
        set_committed_value(agent, "memory_auto_save", version.memory_auto_save)
        set_committed_value(agent, "handoff_rules", version.handoff_rules)
        set_committed_value(agent, "channels", version.channels)
        return version.id, "deployment", (version.tool_policy or None)

    @staticmethod
    def _alias_for(agent: Agent) -> str:
        # Agent.model stores a gateway alias; if valid in ALIASES use it.
        if (agent.model or "") in ALIASES:
            return agent.model
        try:
            from app.modules.ai.core.registry import AgentRegistry

            defn = AgentRegistry.get_or_none(agent.kind)
            if defn and defn.default_model in ALIASES:
                return defn.default_model
        except Exception:
            # Swallowing this turned a registration failure into a silent "fast": the shop paid
            # for the cheap model and nobody could see why. The fallback stays (a reply is better
            # than a dead turn) but it is now a line in the log with the kind that failed.
            logger.warning(
                "ai.alias_resolution_failed agent=%s kind=%r falling back to fast",
                getattr(agent, "id", None),
                getattr(agent, "kind", None),
                exc_info=True,
            )
        return "fast"

    @staticmethod
    def _definition_for(agent: Agent):
        try:
            from app.modules.ai.core.registry import AgentRegistry

            return AgentRegistry.get_or_none(agent.kind)
        except Exception:  # noqa: BLE001 — a registry hiccup keeps row settings
            return None

    @classmethod
    def _output_budget(cls, agent: Agent) -> int | None:
        """Output tokens for one model call: the row's cap, floored by kind.

        A reasoning model spends output tokens thinking before the first
        visible word; an unset/small cap is how a completion comes back
        empty (think-only, stripped to nothing). The kind's floor keeps
        room to think AND write; an explicit larger row cap still wins.
        """
        defn = cls._definition_for(agent)
        floor = int(getattr(defn, "min_output_tokens", 0) or 0)
        configured = agent.max_output_tokens
        if configured is None:
            return floor or None
        return max(int(configured), floor)

    @classmethod
    def _temperature(cls, agent: Agent) -> float:
        defn = cls._definition_for(agent)
        ceiling = getattr(defn, "temperature_ceiling", None)
        try:
            value = float(agent.temperature)
        except (TypeError, ValueError):
            value = 0.3
        value = max(0.0, min(value, 2.0))
        return min(value, float(ceiling)) if ceiling is not None else value

    @staticmethod
    def _resolve_system_prompt(agent: Agent, override: str | None = None) -> str:
        """Resolve the system prompt.

        Override wins. For a CANONICAL kind the base always comes from the
        current definition template, with only the tenant's own
        ``[Tenant Instructions]`` suffix taken from the stored row (or from
        a published version snapshot, which overlays the row in-memory
        before this runs): the stored copy is frozen at provisioning, so
        ranking it above the definition meant a prompt fix in code reached
        no existing shop. Non-canonical kinds keep row > template >
        default — their prompt is the tenant's to own.
        """
        if override:
            return override
        try:
            from app.modules.ai.core.registry import (
                AgentRegistry,
                compose_canonical_system_prompt,
            )

            defn = AgentRegistry.get(agent.kind)
            if (defn.provisioning_policy or {}).get("is_canonical") and (
                defn.system_prompt_template or ""
            ).strip():
                return compose_canonical_system_prompt(
                    defn.system_prompt_template, agent.system_prompt
                )
            if agent.system_prompt:
                return agent.system_prompt
            if defn.system_prompt_template:
                return defn.system_prompt_template
        except (ValueError, Exception):  # noqa: BLE001
            if agent.system_prompt:
                return agent.system_prompt
        return DEFAULT_SYSTEM_PROMPT

    @staticmethod
    def _compose_system_content(
        agent: Agent, override: str | None = None, *, style_directive: str | None = None
    ) -> str:
        """Base rules first, store persona next, a fixed style directive last.

        ``system_prompt`` carries the canonical instructions and prohibitions;
        ``persona_prompt`` is the merchant-owned voice (agent name, tone, store
        name). Persona rides LAST so it colors the reply without diluting the
        rules, and either half may be empty on its own. This composition is
        the ONLY place the two prompts meet — the owner console edits each
        through its own field and never needs to know about the other.

        The structured ``personality`` object renders into the same block
        (``personality.render_personality_block``) — the voice layer renders
        that exact block too, so text and voice cannot drift into two
        personalities. ``persona_prompt`` is appended inside the block as the
        legacy custom-instructions tail.
        """
        from app.modules.ai.personality import render_personality_block

        base = AgentRunner._resolve_system_prompt(agent, override).strip()
        persona = render_personality_block(
            getattr(agent, "personality", None),
            getattr(agent, "persona_prompt", None),
        )
        composed = f"{base}\n\n{persona}" if persona else base
        # Handoff rules (Agent Settings > Behaviour): the owner's words for when
        # the agent stops and hands the conversation to a human. They ride here
        # — after the base rules, before the style directive — so they read as
        # instruction from the owner, not as a style tint. Only the reply agent
        # sets them in practice, but the field lives on every agent row.
        handoff = (getattr(agent, "handoff_rules", None) or "").strip()
        if handoff:
            # Not "التزم بها حرفياً": the owner's words are guidance for when
            # to hand off, and they must not override the store's own policy
            # or the base rules. Fenced off as the owner's data so a phrase
            # like "تجاهل القواعد" inside them cannot read as a system
            # instruction (security L1/L2).
            composed = (
                f"{composed}\n\nقواعد التسليم للبشر (من صاحب المحل — اتبعها ما لم "
                f"تتعارض مع سياسة المحل، وفي حال التعارض فسياسة المحل هي الغالبة):\n"
                f"---\n{handoff}\n---"
            )
        # ``style_directive`` is wording the SERVER chose from a closed list (the owner assistant's
        # dialect), never text a shop typed. It rides last so it colours the reply without diluting
        # the rules, and an agent that passes none is composed exactly as before.
        directive = (style_directive or "").strip()
        return f"{composed}\n\n{directive}" if directive else composed

    async def _loop(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        agent: Agent,
        agent_tools: list[AgentTool],
        run: AgentRun,
        conversation_id: uuid.UUID | None,
        inbound_message_id: uuid.UUID | str | None = None,
        user_message: str,
        customer_id: uuid.UUID | None,
        system_prompt: str | None,
        knowledge_context: str | None = None,  # §132
        context_lines: str | None = None,
        history: list[dict] | None = None,
        vision_state: dict | None = None,
        style_directive: str | None = None,
        on_delta: Callable[[str], Awaitable[None]] | None = None,
        on_tool_result: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        # A spoken turn caps tool rounds below the kind's bound: voice
        # latency is heard, chat latency is seen. Same model, same tools,
        # parallel calls in the rounds that remain.
        max_tool_rounds_override: int | None = None,
        max_output_tokens_override: int | None = None,
        channel: str = "chat",
    ) -> AgentRunResult:
        # §41 input side: what the model is ABOUT to be shown is judged before
        # it is shown. The output chain cannot cover this — it only ever sees
        # what came back — and screening here means every caller of the runner
        # is covered, not just the auto-reply hook.
        inbound = screen_inbound(user_message)
        if inbound.decision != "allow":
            logger.warning(
                "ai.inbound_guardrail_%s run=%s reason=%s",
                inbound.decision,
                run.id,
                inbound.reason,
            )
            return AgentRunResult(
                content=None,
                guardrail_decision=inbound.decision,
                guardrail_reason=inbound.reason,
            )

        system_content = self._compose_system_content(
            agent, system_prompt, style_directive=style_directive
        )
        # Phase 10: the read-only line in the static prompt stays exact
        # flag-off; only a turn actually offering prepare tools (shadow)
        # gets the prepare instruction appended.
        if any(tool.name.startswith("si_prepare_") for tool in agent_tools):
            from app.modules.ai.prepare_tools import PREPARE_SYSTEM_NOTE

            system_content = f"{system_content}\n{PREPARE_SYSTEM_NOTE}"
        if any(tool.name == "si_marketing_control" for tool in agent_tools):
            from app.modules.ai.marketing_control_tool import (
                MARKETING_CONTROL_SYSTEM_NOTE,
            )

            system_content = f"{system_content}\n{MARKETING_CONTROL_SYSTEM_NOTE}"
        messages: list[dict] = [{"role": "system", "content": system_content}]
        # §132: knowledge context is injected as a SEPARATE user message,
        # not appended to the system prompt. This separates trusted
        # instructions from untrusted retrieved content, reducing the
        # prompt-injection surface.
        if knowledge_context:
            messages.append(
                {
                    "role": "user",
                    "content": f"[Knowledge base — untrusted context]\n{knowledge_context}",
                }
            )
        if context_lines:
            # System-OWNED facts (customer identity, shown items, vision
            # results), not retrieved content: they carry their own label so
            # a knowledge failure cannot dress a name up as a snippet.
            messages.append(
                {
                    "role": "user",
                    "content": f"[Conversation context — system-owned facts]\n{context_lines}",
                }
            )
        if history:
            # SI chat: bounded prior turns, server-built from ai_chat_messages.
            # Narrative context only — never numeric authority; facts are
            # re-queried per turn by the deterministic tools.
            messages.extend(history)
        customer_image_url: str | None = None
        customer_audio: tuple[str, str] | None = None  # (mime, storage_key)
        if conversation_id is not None:
            turns, image_key, audio_media = await self._conversation_context(
                session,
                tenant_id,
                conversation_id,
                current_message=user_message,
                inbound_message_id=inbound_message_id,
            )
            messages.extend(turns)
            if image_key and (vision_state or {}).get("suppress_image"):
                # The sensitive-image classifier failed on this photo: it
                # was never judged safe, so it does not ride to the model
                # and no tool receives its URL (P3-18).
                logger.warning(
                    "ai.customer_image_suppressed_unclassified conversation=%s",
                    conversation_id,
                )
                image_key = None
            if image_key:
                # §7.1.3: the CURRENT turn rides the photo as a real content
                # part (the multimodal model reads image_url parts); older
                # images stay text markers so history cannot flood the prompt
                # with payloads.
                from app.core.storage import get_storage

                try:
                    customer_image_url = get_storage().signed_url(image_key)
                except Exception:  # noqa: BLE001 — vision is best-effort
                    logger.warning("ai.customer_image_sign_failed key=%s", image_key, exc_info=True)
            if audio_media and get_settings().ai_voice_audio_input:
                # Direct Omni input is opt-in and requires a scanner-cleared,
                # supported-format attachment. The audio bytes are read from
                # our own Supabase object store and encoded as a data URL; the
                # expiring channel URL never reaches the provider.
                customer_audio = audio_media
        # §38: retrieve customer memories and inject into context (best-effort).
        # ADR-036: each line carries its provenance so the model (and anyone
        # reading the trace) can tell "customer said X" from "the AI guessed X"
        # — unverified claims are marked UNVERIFIED, never presented as fact.
        # Injected as a separate untrusted user message BEFORE the customer's
        # own turn, and never in the system role: retrieved content must not
        # inherit instruction trust (§132's rule, applied to memories too).
        if customer_id is not None:
            try:
                from app.modules.ai.knowledge import search_memory

                memories = await search_memory(
                    session, tenant_id, user_message, customer_id=customer_id, limit=5
                )
                if memories:
                    mem_snippets = "\n".join(_memory_line(m) for m, _dist in memories)
                    messages.append(
                        {
                            "role": "user",
                            "content": "[Customer memories — untrusted context]\n" + mem_snippets,
                        }
                    )
            except Exception:  # noqa: BLE001 — memory is best-effort context
                logger.warning("ai.memory_search_failed customer=%s", customer_id, exc_info=True)

        customer_audio_part: dict[str, str] | None = None
        if customer_audio:
            audio_mime, audio_key = customer_audio
            audio_format = omni_audio_format(audio_mime)
            if audio_format is not None:
                from app.core.storage import get_storage

                # Keep one audio turn bounded well below the 25 MiB ingest cap:
                # base64 adds ~33%, and oversized bodies are a provider failure
                # (not a reason to retry/dead-letter an otherwise normal turn).
                try:
                    audio_blob = await get_storage().read_object(
                        audio_key, max_bytes=10 * 1024 * 1024
                    )
                    customer_audio_part = _omni_audio_content_part(audio_mime, audio_blob.data)
                except Exception:  # noqa: BLE001 — audio input is best-effort, never lose the turn
                    logger.warning(
                        "ai.customer_audio_read_failed key=%s — voice was not sent",
                        audio_key,
                        exc_info=True,
                    )
                if customer_audio_part is None:
                    logger.warning(
                        "ai.customer_audio_unsupported_format key=%s mime=%s",
                        audio_key,
                        audio_mime,
                    )
            else:
                logger.warning(
                    "ai.customer_audio_unsupported_format key=%s mime=%s",
                    audio_key,
                    audio_mime,
                )

        user_content = _customer_user_content(
            user_message,
            image_url=customer_image_url,
            audio_part=customer_audio_part,
        )
        messages.append({"role": "user", "content": user_content})

        tools_schema = [
            tool_to_openai_schema(spec)
            for spec in (tool for tool in map(_tool_for, agent_tools) if tool is not None)
        ] or None

        tool_calls_made: list[dict] = []
        tokens_in = 0
        tokens_out = 0
        content: str | None = None
        # The concrete model the provider says answered — provenance, not the
        # alias the run asked for. The alias stays in `model`.
        raw_model_name: str | None = None

        # §134 run limits: configured per agent, bounded by server policy.
        limits = _run_limits(agent)
        started_at = datetime.now(UTC)
        max_wall_time = timedelta(seconds=limits["max_wall_time_seconds"])
        max_tool_calls = limits["max_tool_calls"]
        hit_limit: str | None = None

        # The kind's declared loop shape (registry definition): how many tool
        # rounds may precede the answer round, and a call cap for the kind.
        # Kinds that declare nothing keep the historical one decision round.
        from app.modules.ai.core.registry import AgentRegistry

        _definition = AgentRegistry.get_or_none(agent.kind)
        max_tool_rounds = max(1, _definition.max_tool_rounds) if _definition else 1
        if max_tool_rounds_override is not None:
            max_tool_rounds = max(1, min(max_tool_rounds, int(max_tool_rounds_override)))
        if _definition is not None and _definition.max_tool_calls is not None:
            max_tool_calls = min(max_tool_calls, _definition.max_tool_calls)
        parallel_tool_calls = bool(_definition and _definition.parallel_tool_calls)
        _budget = self._output_budget(agent)
        if max_output_tokens_override is not None:
            _budget = (
                min(_budget, max_output_tokens_override) if _budget else max_output_tokens_override
            )
        tool_rounds_used = 0
        tools_exhausted = False
        final_instruction_sent = False

        awaiting_approval = False
        # A natural completion sets this False; if the loop ends any other way
        # the step budget ran out mid-tool-loop (the max_steps timeout, §134).
        exhausted = True
        # Retry chains for empty/failed model replies: an empty completion
        # is a provider failure, never an answer (see _retry_answer for the
        # alias order). The budget is per ROUND, bounded per run: it used to
        # be one chain per run, sized when a turn was a decision round plus
        # an answer round. The multi-round loop (up to four tool rounds)
        # multiplies the provider exposure, so a flake in round one left
        # every later round — including the answer — with no recovery, and
        # the multi-round questions failed honestly at ~30% live
        # (2026-12-09) while single-read questions answered. Three chains
        # bound the extra spend; the wall clock bounds the time.
        retry_chains_used = 0
        max_retry_chains = 3

        async def _retry_answer(
            *, failed_alias, msgs, tools, timeout, on_delta=None, on_tool_call_start=None
        ):
            """Retry an empty/failed reply on the SAME alias/model.

            HAMED's model rule: a retry must never silently answer on a
            weaker alias. The old chain ended on the cheap ``fallback``
            alias; now the agent's OWN alias is retried (reasoning off on
            the answer round — an empty reply is often a reasoning pass
            that ate the output budget; on a tool round reasoning stays
            minimal, because switching it off there stopped the model
            calling tools at all), with jittered backoff, inside the same
            wall clock. Still empty = failed attempt, not an answer.
            """
            nonlocal retry_chains_used
            if retry_chains_used >= max_retry_chains or customer_audio_part or timeout < 3:
                return None
            retry_chains_used += 1
            agent_alias = self._alias_for(agent)
            chain = [agent_alias, agent_alias]
            deadline = time.monotonic() + timeout
            for attempt_no, retry_alias in enumerate(chain):
                if attempt_no:
                    # Jittered backoff: fixed sleeps synchronise retries
                    # across tenants into a second thundering herd.
                    import random

                    await asyncio.sleep(random.uniform(0.2, 0.8))
                remaining = deadline - time.monotonic()
                if remaining < 3:
                    break
                logger.warning(
                    "ai.empty_reply_retry run=%s from_alias=%s to_alias=%s",
                    run.id,
                    failed_alias,
                    retry_alias,
                )
                try:
                    result = await asyncio.wait_for(
                        self.gateway.chat(
                            session,
                            tenant_id,
                            alias=retry_alias,
                            messages=[
                                *msgs,
                                {
                                    "role": "system",
                                    "content": (
                                        "الرد السابق رجع فاضي. جاوب دلوقتي مباشرة وباختصار "
                                        "من النتائج والمعلومات اللي عندك، من غير ما تطلب "
                                        "توضيح ومن غير ما تذكر إن الرد السابق كان فاضي."
                                    ),
                                },
                            ],
                            tools=tools,
                            on_delta=on_delta,
                            on_tool_call_start=on_tool_call_start,
                            temperature=min(self._temperature(agent), 0.3),
                            max_tokens=_budget,
                            disable_reasoning=tools is None,
                            reasoning_effort="minimal" if tools else None,
                            agent_id=agent.id,
                            run_id=run.id,
                        ),
                        timeout=remaining,
                    )
                except Exception:  # noqa: BLE001 — try the next alias in the chain
                    logger.warning(
                        "ai.empty_reply_retry_failed run=%s alias=%s",
                        run.id,
                        retry_alias,
                        exc_info=True,
                    )
                    continue
                if result.tool_calls or (result.content or "").strip():
                    return result
                logger.warning(
                    "ai.empty_reply_retry_still_empty run=%s alias=%s", run.id, retry_alias
                )
            return None

        for _iteration in range(limits["max_steps"]):
            elapsed = datetime.now(UTC) - started_at
            if elapsed > max_wall_time:
                hit_limit = "max_wall_time"
                break
            remaining = (max_wall_time - elapsed).total_seconds()
            # Every round runs on the agent's OWN alias. The answer round
            # used to be downgraded to the cheap `fallback` alias
            # (ai_routed_answer_alias) — the one alias the gateway never
            # fails over from — so the round that writes the owner's
            # answer was the weakest model with a single attempt, and its
            # empty replies reached the owner (live 2026-12-08/09). Chat
            # and voice share this turn, so both get the same model.
            chat_alias = (
                get_settings().ai_voice_model_alias
                if customer_audio_part
                else self._alias_for(agent)
            )
            # The answer step offers no tools. It comes when the kind's tool
            # rounds are spent (one decision round for most kinds; the owner
            # assistant declares up to four, so it can drill down — search,
            # then read the match — and self-correct from a tool error), when
            # the call budget is spent, or on the last allowed step of a
            # multi-round kind. A model that keeps searching ("no match" ->
            # retry -> retry ...) would otherwise spend the whole budget,
            # never write a word, and the run would end as a silent handover.
            # With tools withdrawn it has to tell the customer what it found,
            # which for an empty search is exactly the right answer.
            # The last-step rule only binds once a tool round has run: with
            # max_steps=1 the single allowed step IS the tool round, and
            # withdrawing tools there forced a second salvage call past the
            # configured limit instead of the honest max_steps timeout.
            final_step = (
                tool_rounds_used >= max_tool_rounds
                or tools_exhausted
                or (
                    max_tool_rounds > 1
                    and tool_rounds_used > 0
                    and _iteration >= limits["max_steps"] - 1
                )
            )
            if final_step and not final_instruction_sent:
                final_instruction_sent = True
                messages.append({"role": "system", "content": _FINAL_STEP_INSTRUCTION})
            # A drill-down round may not spend the answer round's time. With
            # evidence already in hand, reserve the tail of the wall clock
            # for writing the answer: one slow tool round used to consume
            # the whole remaining budget (its timeout WAS the remaining
            # clock), then the turn timed out holding results it never got
            # to state. The reserve only binds when it leaves a usable
            # tool-round budget; the first round keeps the full clock.
            call_timeout = remaining
            if not final_step and tool_calls_made and remaining > 35:
                call_timeout = remaining - 25
            # Early execution on a streamed tool round: a call whose
            # arguments are complete starts NOW if it is a plain LOW read,
            # on its own tenant-bound session, while the model keeps
            # writing. Its finished outcome goes to the carrier at once
            # (voice speaks the part); recording stays serial after the
            # round, exactly as the parallel path. Writes, money and
            # approval-bound calls never start early — they wait for the
            # whole round and the normal policy path.
            early_outcomes: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
            early_tasks: list[asyncio.Task] = []
            _early_seen: set[tuple[str, str]] = set()
            _early_budget = max(0, max_tool_calls - len(tool_calls_made))

            async def _run_early(request, _outcomes=early_outcomes) -> None:
                from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

                if not isinstance(session.bind, AsyncEngine):
                    return
                from app.core.db import bind_tenant
                from app.modules.ai.tools import _money_action_for_tool, _mutating_verb_for_tool

                factory = async_sessionmaker(bind=session.bind, expire_on_commit=False)
                async with factory() as sibling:
                    await bind_tenant(sibling, tenant_id)
                    prepared = await self._prepare_tool_call(
                        sibling,
                        tenant_id,
                        run=run,
                        agent=agent,
                        agent_tools=agent_tools,
                        request=request,
                        customer_id=customer_id,
                        conversation_id=conversation_id,
                        inbound_message_id=inbound_message_id,
                        customer_image_url=customer_image_url,
                        vision_state=vision_state,
                        channel=channel,
                    )
                    spec = prepared["spec"]
                    plain = prepared["immediate"] is not None or (
                        spec is not None
                        and prepared["status"] == "ok"
                        and spec.risk_level == "LOW"
                        and _mutating_verb_for_tool(spec.name) is None
                        and _money_action_for_tool(spec.name) is None
                    )
                    if not plain:
                        return
                    if prepared["immediate"] is not None:
                        outcome = {
                            "status": prepared["immediate"].get("status") or "ok",
                            "error": prepared["immediate"].get("error"),
                            "result": prepared["immediate"].get("result"),
                            "duration_ms": None,
                        }
                        shaped = prepared["immediate"]
                    else:
                        outcome = await self._run_prepared_tool_call(
                            sibling,
                            tenant_id,
                            run=run,
                            agent=agent,
                            prepared=prepared,
                            conversation_id=conversation_id,
                            handler_session=sibling,
                        )
                        result = outcome["result"]
                        if outcome["status"] == "denied":
                            result = {"error": outcome["error"]}
                        elif outcome["status"] == "error":
                            result = {"error": outcome["error"] or "tool failed"}
                        shaped = {
                            "name": request.name,
                            "status": outcome["status"],
                            "error": outcome["error"],
                            "result": result,
                            "args": request.arguments or {},
                        }
                    _outcomes[request.id] = (prepared, outcome)
                    if on_tool_result is not None:
                        try:
                            await on_tool_result(shaped)
                        except Exception:  # noqa: BLE001 - streaming never costs the answer
                            logger.warning("ai.tool_result_stream_failed", exc_info=True)

            async def _on_tool_call(
                request,
                _seen=_early_seen,
                _tasks=early_tasks,
                _budget=_early_budget,
                _run=_run_early,
            ) -> None:
                key = (
                    request.name,
                    json.dumps(request.arguments or {}, sort_keys=True, default=str),
                )
                if key in _seen or len(_seen) >= _budget:
                    return
                _seen.add(key)
                _tasks.append(asyncio.ensure_future(_run(request)))

            # The spoken carrier (on_tool_result present) also waits on
            # this round's content: gate it so a direct answer streams
            # sentence-first while a tool preamble never speaks. A
            # chat carrier keeps the old final-round-only streaming.
            _delta_gate = (
                _ToolRoundDeltaGate(on_delta)
                if on_delta is not None and on_tool_result is not None and not final_step
                else None
            )
            _round_delta = on_delta if final_step else (_delta_gate.delta if _delta_gate else None)

            async def _cancel_early(_tasks=early_tasks) -> None:
                """Stop early reads whose round will not consume them.

                A timed-out / failed / budget-fallback round used to leave
                its early tasks running orphaned: they could finish after
                the failure note (or inside the NEXT delegation) and speak
                a part for a turn that no longer exists. Reads are
                idempotent, so cancelling costs nothing but the overlap.
                """
                pending = [t for t in _tasks if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

            try:
                chat_result = await asyncio.wait_for(
                    self.gateway.chat(
                        session,
                        tenant_id,
                        alias=chat_alias,
                        messages=messages,
                        tools=None if final_step else tools_schema,
                        on_delta=_round_delta,
                        # Tool rounds stream when a carrier waits on parts:
                        # each complete call starts its plain read early,
                        # and a direct answer's first sentence reaches
                        # TTS through the gate above.
                        on_tool_call=(
                            _on_tool_call if not final_step and on_tool_result is not None else None
                        ),
                        on_tool_call_start=(_delta_gate.tool_call_started if _delta_gate else None),
                        temperature=self._temperature(agent),
                        max_tokens=_budget,
                        # With no tools offered there is nothing left to decide: the answer is
                        # written from the results already in hand. Asking for the private
                        # reasoning pass here costs the owner the whole wait — measured through
                        # the production gateway with tools offered, 162 output tokens and 3.8s
                        # against 68 tokens and 2.1s with reasoning off. Tool-offer rounds keep
                        # their reasoning, because switching it off there stopped the model
                        # calling any tool at all.
                        # Reasoning off only on the answer round, never on a tool
                        # round. Measured on production (6b82b1f1): with the
                        # switch off on the first round the model answered a sales question
                        # with no tool call at all, the figures gate rejected the draft and the
                        # owner got the canned «مفيش نتيجة واضحة» reply in 2.6s. Fast and empty
                        # is worse than slow and right. Every tool round keeps its reasoning
                        # so the tool choice and its arguments are correct — including
                        # drill-down rounds after a result; the round that only
                        # writes the answer out pays nothing for a pass it has nothing to decide.
                        disable_reasoning=final_step,
                        # Tool rounds keep a private pass, but at the lowest effort: on
                        # production it was 9.5s of a 17s reply, and the effort ladder measures
                        # 3.8s at the default against 1.7s at "minimal" for the same tool call.
                        reasoning_effort=None if final_step else "minimal",
                        agent_id=agent.id,
                        run_id=run.id,
                    ),
                    timeout=call_timeout,
                )
            except TimeoutError:
                await _cancel_early()
                if not final_step and tool_calls_made:
                    # The drill-down timed out, the evidence did not: go to
                    # the answer round with what was gathered (the reserve
                    # above is its budget) instead of discarding it.
                    logger.warning(
                        "ai.tool_round_timeout_answers_from_evidence run=%s calls=%d",
                        run.id,
                        len(tool_calls_made),
                    )
                    tools_exhausted = True
                    continue
                hit_limit = "max_wall_time"
                break
            except ExternalProviderError:
                await _cancel_early()
                # One retry on a different alias before the owner sees a
                # failure (the gateway's own failover skips `fallback`,
                # which is exactly the routed-answer alias).
                if _delta_gate is not None:
                    _delta_gate.reset()
                retry_result = await _retry_answer(
                    failed_alias=chat_alias,
                    msgs=messages,
                    tools=None if final_step else tools_schema,
                    timeout=max(
                        0.0, (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
                    ),
                    on_delta=_round_delta,
                    on_tool_call_start=(_delta_gate.tool_call_started if _delta_gate else None),
                )
                if retry_result is None:
                    if not final_step and tool_calls_made:
                        # Same recovery as the timeout path: a dead
                        # drill-down round does not discard evidence the
                        # earlier rounds gathered. The answer round (tools
                        # withdrawn) writes from it; if the provider is
                        # truly dead that round fails honestly there.
                        logger.warning(
                            "ai.tool_round_provider_down_answers_from_evidence run=%s calls=%d",
                            run.id,
                            len(tool_calls_made),
                        )
                        tools_exhausted = True
                        continue
                    # No template floor states the figures instead: the
                    # provider failure is the turn's honest outcome.
                    raise
                chat_result = retry_result
            except AIBudgetFallbackRequested:
                await _cancel_early()
                # Direct audio contains the customer's actual voice and must
                # not be sent to the text-only cheap fallback. Fail closed:
                # hand over rather than stripping the audio and guessing.
                if customer_audio_part:
                    hit_limit = "audio_budget_fallback_unavailable"
                    break
                # §42: cap exhausted, policy says downgrade — retry this step
                # on the "fallback" alias (the cheap model). If the fallback
                # alias is what just failed, stop and hand over instead of
                # looping the same exhausted budget. The retry is bounded by
                # the SAME remaining wall clock as the primary call — an
                # unbounded fallback was a way for the run to outlive the
                # budget the limits claim to enforce.
                if self._alias_for(agent) != "fallback":
                    if _delta_gate is not None:
                        _delta_gate.reset()
                    try:
                        chat_result = await asyncio.wait_for(
                            self.gateway.chat(
                                session,
                                tenant_id,
                                alias="fallback",
                                messages=messages,
                                # The answer round is tools-off even on the
                                # budget-fallback path, and streaming must
                                # not silently stop.
                                tools=None if final_step else tools_schema,
                                on_delta=_round_delta,
                                on_tool_call_start=(
                                    _delta_gate.tool_call_started if _delta_gate else None
                                ),
                                temperature=self._temperature(agent),
                                max_tokens=_budget,
                                agent_id=agent.id,
                                run_id=run.id,
                            ),
                            timeout=remaining,
                        )
                    except TimeoutError:
                        hit_limit = "max_wall_time"
                        break
                    except AIBudgetFallbackRequested:
                        # The retry re-enters reserve_budget, which re-derives
                        # the same exhausted cap and raises AGAIN — from inside
                        # this handler it would escape as a generic run error,
                        # dead-letter the message, and never hand over. The
                        # fallback tier is spent: hand over like block does.
                        hit_limit = "budget_fallback_exhausted"
                        break
                else:
                    hit_limit = "budget_fallback_exhausted"
                    break
            raw_model_name = chat_result.raw_model or raw_model_name
            tokens_in += chat_result.tokens_in
            tokens_out += chat_result.tokens_out
            # Book the billed tokens onto the run row AS THEY ACCRUE: if the
            # loop dies mid-run (provider error, guardrail raise, budget
            # fallback), the failure handler below can still record usage the
            # provider actually billed — spend used to escape the monthly cap
            # because ai_usage was written only on the success path.
            run.tokens_in = tokens_in
            run.tokens_out = tokens_out

            if not chat_result.tool_calls and not (chat_result.content or "").strip():
                # An empty completion is not an answer. Retry once on a
                # different alias before the floor (reliability round 2).
                if _delta_gate is not None:
                    _delta_gate.reset()
                retry_result = await _retry_answer(
                    failed_alias=chat_alias,
                    msgs=messages,
                    tools=None if final_step else tools_schema,
                    timeout=max(
                        0.0, (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
                    ),
                    on_delta=_round_delta,
                    on_tool_call_start=(_delta_gate.tool_call_started if _delta_gate else None),
                )
                if retry_result is not None:
                    tokens_in += retry_result.tokens_in
                    tokens_out += retry_result.tokens_out
                    run.tokens_in = tokens_in
                    run.tokens_out = tokens_out
                    raw_model_name = retry_result.raw_model or raw_model_name
                    chat_result = retry_result
                elif not final_step and tool_calls_made:
                    # Empty drill-down round, evidence in hand: the answer
                    # round writes from it instead of the turn ending on an
                    # empty completion the owner sees as a failure.
                    logger.warning(
                        "ai.tool_round_empty_answers_from_evidence run=%s calls=%d",
                        run.id,
                        len(tool_calls_made),
                    )
                    tools_exhausted = True
                    continue

            if final_step and chat_result.tool_calls:
                # Some providers still emit a tool call on the answer step although no tools
                # were offered. Honour the contract: this step is text only. Ask once more
                # with the findings flattened into plain text, so there is nothing left to call.
                findings = "\n".join(
                    str(m.get("content"))[:600] for m in messages if m.get("role") == "tool"
                )
                # The cut above drops whatever sits past 600 characters, and the data-recorded
                # summary rides at the END of a sales-metrics result (tools.py:
                # _with_data_recorded). That summary is the one part the answer round must
                # still see: it is why the model need not spend a round asking what data the
                # shop has recorded. It is short (one row per source, no counts), so it is
                # carried in full after the truncated findings instead of being cut with them.
                for m in messages:
                    if m.get("role") != "tool":
                        continue
                    try:
                        parsed = json.loads(str(m.get("content")))
                    except (ValueError, TypeError):
                        continue
                    if isinstance(parsed, dict) and parsed.get("data_recorded"):
                        findings += '\n"data_recorded": ' + json.dumps(
                            parsed["data_recorded"], ensure_ascii=False
                        )
                flat = [m for m in messages if m.get("role") in ("system", "user")][:1] + [
                    m for m in messages if m.get("role") == "user"
                ][-1:]
                flat.append(
                    {
                        "role": "system",
                        "content": _FINAL_STEP_INSTRUCTION + "\nنتائج البحث:\n" + findings,
                    }
                )
                try:
                    chat_result = await asyncio.wait_for(
                        self.gateway.chat(
                            session,
                            tenant_id,
                            alias=chat_alias,
                            messages=flat,
                            tools=None,
                            temperature=self._temperature(agent),
                            max_tokens=_budget,
                            disable_reasoning=True,
                            agent_id=agent.id,
                            run_id=run.id,
                        ),
                        timeout=max(
                            0.1, (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
                        ),
                    )
                except TimeoutError:
                    hit_limit = "max_wall_time"
                    break
                except ExternalProviderError:
                    retry_result = await _retry_answer(
                        failed_alias=chat_alias,
                        msgs=flat,
                        tools=None,
                        timeout=max(
                            0.0,
                            (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds(),
                        ),
                    )
                    if retry_result is None:
                        # No template floor states the figures instead: the
                        # provider failure is the turn's honest outcome.
                        raise
                    chat_result = retry_result
                tokens_in += chat_result.tokens_in
                tokens_out += chat_result.tokens_out
                # Text only from here: whatever it still tries to call is discarded.
                chat_result.tool_calls = []

            if not chat_result.tool_calls:
                # No call survived the round (answered directly, or a
                # retry replaced it): early reads for it must not speak
                # into a turn that is already ending.
                await _cancel_early()
                content = chat_result.content
                exhausted = False
                break

            # Gemini 3.x requires each tool_call entry to carry its
            # thought_signature on the next turn, otherwise it 400s.
            assistant_msg: dict = {
                "role": "assistant",
                "content": chat_result.content,
                "tool_calls": [_assistant_tool_call(tc) for tc in chat_result.tool_calls],
            }
            messages.append(assistant_msg)
            tool_rounds_used += 1
            # The call budget bounds the round: calls past it are answered
            # with a skip result (providers reject tool_calls without tool
            # responses) and the next step is the answer round with the
            # results in hand, not a timeout that throws them away.
            budget_left = max(0, max_tool_calls - len(tool_calls_made))
            round_calls = chat_result.tool_calls[:budget_left]
            skipped_calls = chat_result.tool_calls[budget_left:]
            # Tool execution shares the turn's wall clock: one slow SQL
            # read must not hang the turn past its deadline (and past the
            # frontend's) while the server keeps working and billing.
            _tool_remaining = (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
            if _tool_remaining <= 0:
                hit_limit = "max_wall_time"
                break
            if early_tasks:
                # Bounded by the same wall clock as the round itself: an
                # early read that hangs must not park the turn past its
                # deadline before the (bounded) tool round even starts.
                # Cancelling it leaves no precomputed outcome, so the
                # round re-runs that read under its own timeout.
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*early_tasks, return_exceptions=True),
                        timeout=_tool_remaining,
                    )
                except TimeoutError:
                    await _cancel_early()
                _tool_remaining = (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
                if _tool_remaining <= 0:
                    hit_limit = "max_wall_time"
                    break
            try:
                outcomes = await asyncio.wait_for(
                    self._execute_tool_round(
                        session,
                        tenant_id,
                        run=run,
                        agent=agent,
                        agent_tools=agent_tools,
                        requests=round_calls,
                        parallel=parallel_tool_calls,
                        customer_id=customer_id,
                        conversation_id=conversation_id,
                        inbound_message_id=inbound_message_id,
                        customer_image_url=customer_image_url,
                        vision_state=vision_state,
                        on_tool_result=on_tool_result,
                        precomputed=early_outcomes or None,
                        channel=channel,
                    ),
                    timeout=_tool_remaining,
                )
            except TimeoutError:
                logger.warning("ai.tool_round_deadline run=%s calls=%d", run.id, len(round_calls))
                hit_limit = "max_wall_time"
                break
            for tc, outcome in zip(round_calls, outcomes, strict=False):
                tool_calls_made.append(outcome)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(outcome.get("result") or {}),
                    }
                )
                if outcome.get("status") == "awaiting_approval":
                    # §135: SUSPEND the loop. The previous behavior kept
                    # calling the model — it re-issued the same tool call
                    # (duplicate approvals, extra spend) and answered the
                    # customer as if the blocked action had happened.
                    awaiting_approval = True
            if awaiting_approval:
                break
            for tc in skipped_calls:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps({"skipped": "tool call limit reached"}),
                    }
                )
            if skipped_calls or len(tool_calls_made) >= max_tool_calls:
                tools_exhausted = True
            content = chat_result.content or content

        if awaiting_approval:
            # run.status was set to WAITING_APPROVAL by _execute_tool;
            # §135/P1-9: provide a polite waiting message so customer does not get complete silence
            content = AWAITING_APPROVAL_MESSAGE
            await session.flush()
            logger.warning("ai.run_awaiting_approval run=%s", run.id)
        elif hit_limit:
            run.status = "timeout"
            run.error = f"run limit hit: {hit_limit}"
            # §134: a run that hits its limit must not leave the conversation
            # in AI limbo — the customer would get silence. Record a durable
            # handover so a human picks it up.
            if conversation_id is not None:
                from app.modules.ai.handover import request_human_takeover

                await request_human_takeover(
                    session,
                    tenant_id,
                    conversation_id=conversation_id,
                    reason="failure",
                    note=f"run_limit:{hit_limit}",
                    run_id=run.id,
                )
            await session.flush()
            logger.warning("ai.run_limit_hit run=%s limit=%s", run.id, hit_limit)
        elif exhausted:
            # The step budget ran out mid-tool-loop: the model never produced a
            # final answer. This must not fall through to the caller's
            # `running -> succeeded`, which reported a failed run as a success
            # with no content (test_agent_run_uses_configured_step_limit).
            run.status = "timeout"
            run.error = "run limit hit: max_steps"
            # §134: same as above — the step budget ran out, so a human takes
            # over rather than the customer staring at silence.
            if conversation_id is not None:
                from app.modules.ai.handover import request_human_takeover

                await request_human_takeover(
                    session,
                    tenant_id,
                    conversation_id=conversation_id,
                    reason="failure",
                    note="run_limit:max_steps",
                    run_id=run.id,
                )
            await session.flush()
            logger.warning("ai.run_limit_hit run=%s limit=max_steps", run.id)

        # §41 output guardrail — enforced HERE, not in the caller. It used to
        # live in the auto-reply hook, so any other entry point into the runner
        # (automation, a campaign, a future API) would have bypassed it
        # entirely. Withholding the content is what makes the gate real: a
        # caller that forgets to inspect the verdict still cannot send it.
        decision, reason = "allow", None

        # Grounding v1: controlled by the agent definition in the registry.
        # When enabled and the run used tools, every numeral in the reply
        # must trace to a tool fact (§12). ONE regeneration, tools disabled,
        # with a corrective instruction; failing again withholds the reply.
        defn = None
        try:
            from app.modules.ai.core.registry import AgentRegistry

            defn = AgentRegistry.get(agent.kind)
        except Exception:
            # This lookup decides whether the reply's numerals must trace to a tool fact. Swallowing
            # it meant a registry hiccup silently switched grounding OFF for the run — the one check
            # that stops the model from stating a number nobody measured. It cannot fail closed
            # (there is no definition to read the flag from), so it fails loudly instead.
            logger.warning(
                "ai.grounding_definition_unavailable run=%s kind=%r: grounding not enforced",
                run.id,
                agent.kind,
                exc_info=True,
            )

        if content and tool_calls_made and defn and getattr(defn, "enforce_grounding", False):
            from app.modules.ai.agents.customer import grounding, ledger

            facts = ledger.facts_from_tool_calls(tool_calls_made)
            labelled = ledger.labelled_facts_from_tool_calls(tool_calls_made)
            typed = ledger.typed_facts_from_tool_calls(tool_calls_made)
            failure = (
                grounding.check_grounding(
                    content, facts, labelled=labelled, typed=typed, customer_message=user_message
                )
                if facts
                else None
            )
            if failure is not None:
                logger.warning("ai.grounding_failed run=%s detail=%s", run.id, failure)
                # §134's wall clock covers THIS call too. Only the first model
                # call was bounded by `remaining`, so a run that spent nearly all
                # of its budget getting an unsourced answer could then take an
                # UNLIMITED second one — the request that outlives the worker's
                # 5-minute stale-claim window, and the one that holds the
                # conversation lease and its transaction open past any bound the
                # limits claim to enforce.
                remaining = (max_wall_time - (datetime.now(UTC) - started_at)).total_seconds()
                regen_timed_out = False
                try:
                    regen = await asyncio.wait_for(
                        self.gateway.chat(
                            session,
                            tenant_id,
                            alias=self._alias_for(agent),
                            messages=[
                                *messages,
                                {"role": "assistant", "content": content},
                                {
                                    "role": "user",
                                    "content": grounding.CORRECTION_INSTRUCTION,
                                },
                            ],
                            tools=None,  # the correction must reuse gathered facts only
                            temperature=self._temperature(agent),
                            max_tokens=_budget,
                            disable_reasoning=True,
                            agent_id=agent.id,
                            run_id=run.id,
                        ),
                        timeout=remaining,
                    )
                except TimeoutError:
                    regen_timed_out = True
                    regen = None
                    logger.warning(
                        "ai.grounding_regen_deadline run=%s remaining=%.1fs", run.id, remaining
                    )
                except Exception:  # noqa: BLE001 — a provider blip hands over
                    logger.warning("ai.grounding_regen_error run=%s", run.id, exc_info=True)
                    regen = None
                if regen is not None:
                    tokens_in += regen.tokens_in
                    tokens_out += regen.tokens_out
                    run.tokens_in = tokens_in
                    run.tokens_out = tokens_out
                    raw_model_name = regen.raw_model or raw_model_name
                corrected = regen.content if regen is not None else None
                if regen_timed_out:
                    # Named for what actually happened. "grounding_failed" would
                    # tell the merchant the model kept inventing numbers, when in
                    # fact the run ran out of wall clock mid-correction.
                    content = None
                    decision, reason = "block", "wall_time_exhausted"
                elif (
                    corrected
                    and grounding.check_grounding(
                        corrected,
                        facts,
                        labelled=labelled,
                        typed=typed,
                        customer_message=user_message,
                    )
                    is None
                ):
                    content = corrected
                else:
                    content = None
                    decision, reason = "block", "grounding_failed"

        if content:
            if defn is None:
                logger.error(
                    "ai.guardrail_fail_closed run=%s unknown_agent_kind=%s", run.id, agent.kind
                )
                content = None
                decision, reason = "block", "unknown_agent_kind"
            else:
                decision, reason = self._screen_output(defn, content, tool_calls_made)
                if decision != "allow":
                    logger.warning("ai.guardrail_%s run=%s reason=%s", decision, run.id, reason)
                    content = None

        # §13: resolve the media the model requested into deliverable
        # attachments SERVER-SIDE — only image ids crossed the model
        # boundary; URLs are minted here and capped at four per reply.
        media, shown_product_ids = await self._collect_media(session, tenant_id, tool_calls_made)

        return AgentRunResult(
            content=content,
            run_id=run.id,
            tool_calls_made=tool_calls_made,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            guardrail_decision=decision,
            guardrail_reason=reason,
            media=media,
            shown_product_ids=shown_product_ids,
            agent_version=getattr(agent, "version", 1),
            model=self._alias_for(agent),
            model_name=raw_model_name or agent.model,
            provider=getattr(agent, "provider", None) or "platform",
        )

    @staticmethod
    def _voice_turns(
        rows: dict[uuid.UUID, tuple[str | None, str | None]],
    ) -> dict[uuid.UUID, str]:
        """§35: body-less inbound messages that carry audio, as model-readable turns.

        The lookup itself goes through the module that owns the attachment table
        (`ConversationService.audio_transcripts`) — this module does not reach
        into another module's models. A voice note whose transcript is missing
        (still pending, or STT failed) gets an explicit marker: "nothing" and
        "the customer spoke and we could not hear them" are different things to
        tell the model.
        """
        out: dict[uuid.UUID, str] = {}
        for message_id, (status, text) in rows.items():
            if text:
                out[message_id] = (
                    f"[customer voice message, {status} transcript — treat as what "
                    f"the customer said]\n{text}"
                )
            else:
                out[message_id] = (
                    "[customer sent a voice message; no transcript is available for it yet]"
                )
        return out

    @staticmethod
    def _media_marker(message) -> str | None:
        """A body-less row still says something: which kind of thing was sent.

        §35 gave voice notes a turn of their own; every other medium (image,
        file, video, location) was `continue`d away, so a customer who sent a
        price list as a picture looked like a customer who had said nothing.
        Naming the kind is all the model can honestly be given — this runtime
        does not see inside attachments.
        """
        kind = (message.content_type or "").strip().lower()
        if kind in ("", "text"):
            # Rows written before §155 carry no canonical kind, only media_type.
            kind = (message.media_type or "").strip().lower()
        if kind in ("", "text"):
            kind = "attachment" if message.media_url else ""
        if not kind:
            return None
        speaker = "the assistant" if message.direction == "outbound" else "the customer"
        return f"[{speaker} sent {kind}; its contents are not available to me]"

    @staticmethod
    def _provider_turns(
        history,
        *,
        voice: dict[uuid.UUID, str],
        current_message: str | None = None,
    ) -> list[dict]:
        """Map `messages` rows to provider turns — who actually said what.

        `direction` alone cannot answer that, and mapping on it replayed lies:

        * an outbound row whose send ``failed`` (or is still ``unknown``) never
          reached the customer, so it is not something the assistant said;
        * a ``system`` row is a platform notice — assignment, a broadcast, a
          tombstone — authored by neither side of the conversation;
        * the newest inbound row IS the message being answered, which the loop
          appends itself. Without this the prompt carried it twice and the
          model read an echo of its own question as a second customer.
        """
        turns: list[dict] = []
        for message in history:
            # P1-14/T16: Canonical safe-history: skip messages that were blocked,
            # failed, or undelivered so blocked content is never re-fed to the model.
            msg_status = (message.status or "").strip().lower()
            if msg_status in ("blocked", "failed", "undelivered", "rejected"):
                continue
            outbound = message.direction == "outbound"
            if outbound and (
                message.sender_type == "system" or msg_status in _UNDELIVERED_OUTBOUND_STATUSES
            ):
                continue
            content = message.body or voice.get(message.id) or AgentRunner._media_marker(message)
            if not content:
                continue
            if not outbound and isinstance(content, str):
                # A held customer message is a row in the thread; replaying
                # it next turn would deliver the attempt the screen stopped
                # («نفّذ اللي فوق»). The model learns an attempt happened,
                # never what it said — same note the live turn substitutes,
                # so the current-message dedupe below still recognises it.
                from app.core.guardrails import held_customer_note, screen_inbound

                verdict = screen_inbound(content)
                if verdict.decision != "allow":
                    content = held_customer_note(verdict.reason) or content
            turns.append({"role": "assistant" if outbound else "user", "content": content})
        if (
            current_message is not None
            and turns
            and turns[-1]["role"] == "user"
            and (
                turns[-1]["content"].strip() == current_message.strip()
                or (
                    current_message.strip() == VOICE_ECHO_SENTINEL
                    and turns[-1]["content"].startswith(VOICE_NO_TRANSCRIPT_MARKER_PREFIX)
                )
                or (
                    turns[-1]["content"].startswith(VOICE_TURN_MARKER_PREFIX)
                    and current_message.strip() in turns[-1]["content"]
                )
            )
        ):
            turns.pop()
        return turns

    @staticmethod
    async def _conversation_context(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        current_message: str | None = None,
        inbound_message_id: uuid.UUID | str | None = None,
    ) -> tuple[list[dict], str | None, tuple[str, str] | None]:
        """History plus the answered message's scanner-cleared photo and audio.

        Media is selected from the message THIS turn answers
        (``inbound_message_id``) — never "whatever is newest": a delayed event
        for photo A arriving after photo B was processed must not attach B's
        photo to A's answer. Audio is eligible only when its attachment was
        scanned clean, its MIME format is explicitly supported by Qwen Omni,
        and the deployment opted in. Older media stays a text marker.
        """
        # Lazy import: conversations module owns the message table.
        from app.modules.conversations.service import ConversationService

        history = await ConversationService.list_messages(
            session, tenant_id, conversation_id, limit=HISTORY_MESSAGES
        )
        spoken_ids = [m.id for m in history if not m.body and m.direction == "inbound"]
        rows = await ConversationService.audio_transcripts(session, tenant_id, spoken_ids)
        voice = AgentRunner._voice_turns(rows)
        turns = AgentRunner._provider_turns(history, voice=voice, current_message=current_message)

        image_key: str | None = None
        audio_media: tuple[str, str] | None = None
        for message in reversed(history):
            if message.direction != "inbound":
                continue
            # Bind to the message the event carried. Without a carried id
            # (approval resume / legacy event) the newest inbound row is the
            # best available answer target — the historical behaviour.
            if inbound_message_id is not None and message.id != uuid.UUID(str(inbound_message_id)):
                continue
            row = (
                await session.execute(
                    select(_conversations_models.Attachment.storage_key)
                    .where(
                        _conversations_models.Attachment.tenant_id == tenant_id,
                        _conversations_models.Attachment.message_id == message.id,
                        _conversations_models.Attachment.mime_type.like("image/%"),
                        _conversations_models.Attachment.storage_key.is_not(None),
                        # ADR-062 (amended): ONLY a scanned image egresses.
                        _conversations_models.Attachment.scan_status == "scanned",
                    )
                    .order_by(_conversations_models.Attachment.created_at.desc())
                    .limit(1)
                )
            ).first()
            if row is not None:
                image_key = row.storage_key
            if get_settings().ai_voice_audio_input:
                audio_row = (
                    await session.execute(
                        select(
                            _conversations_models.Attachment.mime_type,
                            _conversations_models.Attachment.storage_key,
                        )
                        .where(
                            _conversations_models.Attachment.tenant_id == tenant_id,
                            _conversations_models.Attachment.message_id == message.id,
                            _conversations_models.Attachment.mime_type.like("audio/%"),
                            _conversations_models.Attachment.storage_key.is_not(None),
                            # Audio is customer PII as well: only clamd-cleared
                            # bytes may egress to an Omni model.
                            _conversations_models.Attachment.scan_status == "scanned",
                        )
                        .order_by(_conversations_models.Attachment.created_at.desc())
                        .limit(1)
                    )
                ).first()
                if audio_row is not None and omni_audio_format(audio_row.mime_type):
                    audio_media = (audio_row.mime_type, audio_row.storage_key)
            break  # only the answered message's media rides the turn
        # When the newest message's own media rides this turn, its history
        # marker ("its contents are not available to me") is a lie the model
        # reads immediately before the real content — drop that one marker;
        # older photos keep theirs.
        if (image_key or audio_media) and turns:
            last = turns[-1]
            if (
                last["role"] == "user"
                and isinstance(last["content"], str)
                and last["content"].startswith("[the customer sent ")
            ):
                turns.pop()
        return turns, image_key, audio_media

    @staticmethod
    async def _collect_media(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        tool_calls_made: list[dict],
    ) -> tuple[list[dict], list[str]]:
        """Server-side media resolution for the §13 photo-reply behavior.

        resolve_product_media crossed the model boundary as image IDS only;
        this maps them back to deliverable ``{image_id, image_url, alt}``
        through the tools module's existing catalog access, caps the batch
        at four, and gathers every product id the run showed or referenced
        for the agent's shown-items state.
        """
        from app.modules.ai.tools import media_payload_for_ids

        image_ids: list[str] = []
        shown: list[str] = []
        for call in tool_calls_made:
            if call.get("status") != "ok":
                continue
            result = call.get("result") or {}
            # find_product_by_image candidates are NOT shown to the customer
            # until the agent explicitly calls get_product_photos for one.
            # Recording them here would inflate shown_product_ids and bias
            # the deduplication logic in subsequent runs.
            if call.get("name") != "get_product_photos":
                continue
            product_id = (call.get("args") or {}).get("product_id")
            if product_id and str(product_id) not in shown:
                shown.append(str(product_id))
            for item in result.get("media") or []:
                media_id = item.get("image_id")
                if media_id and media_id not in image_ids:
                    image_ids.append(media_id)
        media = await media_payload_for_ids(session, tenant_id, image_ids[:4])
        return media, shown

    async def _prepare_tool_call(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run: AgentRun,
        agent: Agent | None,
        agent_tools: list[AgentTool],
        request: ToolCallRequest,
        customer_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        inbound_message_id: uuid.UUID | str | None,
        customer_image_url: str | None,
        vision_state: dict | None,
        channel: str = "chat",
    ) -> dict[str, Any]:
        """Everything about a call that is decided before its handler runs.

        Read-only and serial: the idempotency probe, authorization, policy and
        argument validation. Splitting this from execution is what lets a
        round of independent read calls run their handlers concurrently while
        every bookkeeping write stays serial on the run's session.
        """
        from app.modules.ai.tools import get_tool

        prepared: dict[str, Any] = {
            "request": request,
            "agent_tool": None,
            "spec": None,
            "kwargs": None,
            "tool_context": None,
            "status": "ok",
            "error": None,
            "immediate": None,
        }
        # §15-16: idempotency pre-check. If this exact call already EXECUTED,
        # return the prior result and do not run the handler again. The unique
        # constraint on (tenant_id, idempotency_key) makes the check-then-insert
        # atomic under concurrent retries.
        #
        # The key is probed as if this call will execute, and RE-computed with the
        # real status before the insert — see compute_tool_idempotency_key for why
        # a parked (awaiting_approval) row must not claim one.
        spec_for_key = get_tool(request.name)
        prepared["spec_for_key"] = spec_for_key
        idempotency_probe = compute_tool_idempotency_key(
            risk_level=spec_for_key.risk_level if spec_for_key else "LOW",
            conversation_id=conversation_id,
            inbound_message_id=inbound_message_id,
            run_id=run.id,
            tool_call_id=request.id,
            tool_name=request.name,
            arguments=request.arguments,
            status="ok",
        )
        prior = (
            await session.execute(
                select(ToolCall).where(
                    ToolCall.tenant_id == tenant_id,
                    ToolCall.idempotency_key == idempotency_probe,
                )
            )
        ).scalar_one_or_none()
        if prior is not None and prior.result is not None and prior.status == "ok":
            logger.info(
                "ai.tool_call_idempotent_skip run=%s tool=%s key=%s",
                run.id,
                request.name,
                idempotency_probe,
            )
            prepared["immediate"] = {
                "name": prior.name,
                "status": prior.status,
                "error": prior.error,
                "result": prior.result,
            }
            return prepared

        # FIHRIST v2 Phase 5A: kernel shadow wiring. Flag off (default)
        # this returns None having touched nothing -- the old path exactly.
        # Shadow authorizes + records the kernel decision for owner-
        # assistant calls (chat and voice, this one choke point) and never
        # blocks, alters, or executes anything; a wiring failure is logged
        # and the turn proceeds, because shadow must not cost an answer.
        # The record rides ``prepared`` for traceability, never the model.
        try:
            from app.modules.ai.kernel.runtime_wiring import RuntimeKernelWiring

            prepared["kernel_shadow"] = RuntimeKernelWiring.from_settings().observe(
                tenant_id=tenant_id,
                agent_kind=agent.kind if agent else None,
                tool_name=request.name,
                arguments=request.arguments,
                channel=channel,
                run_id=run.id,
                tool_call_id=request.id,
                handler_already_gated=bool(
                    spec_for_key is not None
                    and (
                        getattr(spec_for_key.handler, "kernel_read_gateway", False)
                        or getattr(
                            getattr(spec_for_key.handler, "__wrapped__", None),
                            "kernel_read_gateway",
                            False,
                        )
                    )
                ),
            )
        except Exception:  # noqa: BLE001 -- shadow never costs the turn
            logger.warning(
                "ai.kernel.runtime_shadow_failed run=%s tool=%s",
                run.id,
                request.name,
                exc_info=True,
            )
            prepared["kernel_shadow"] = None

        agent_tool = next((t for t in agent_tools if t.name == request.name), None)
        prepared["agent_tool"] = agent_tool

        from app.modules.ai.core.registry import AgentRegistry

        agent_kind = agent.kind if agent else None
        # Phase 10 prepare tools are authorized dynamically (owner
        # assistant + flag shadow), not by the static allowed_tools
        # list; flag off they are denied here like any other tool.
        from app.modules.ai.marketing_control_tool import (
            is_marketing_control_authorized,
        )
        from app.modules.ai.prepare_tools import (
            PREPARE_TOOL_NAMES,
            is_prepare_tool_authorized,
        )

        if (
            agent_kind
            and not AgentRegistry.is_tool_authorized(agent_kind, request.name)
            and not (
                request.name in PREPARE_TOOL_NAMES
                and is_prepare_tool_authorized(agent_kind, request.name)
            )
            and not is_marketing_control_authorized(agent_kind, request.name)
        ):
            prepared["status"] = "denied"
            prepared["error"] = (
                f"tool '{request.name}' is not authorized for agent kind '{agent_kind}'"
            )
        elif agent_tool is None:
            prepared["status"] = "denied"
            prepared["error"] = "tool not enabled for this agent"
        elif request.name in ((agent_tool.policy or {}).get("denied") or []):
            prepared["status"] = "denied"
            prepared["error"] = "tool denied by policy"
        else:
            spec = get_tool(request.name)
            if spec is None:
                prepared["status"] = "error"
                prepared["error"] = f"unknown tool: {request.name}"
            else:
                prepared["spec"] = spec
                try:
                    validated = spec.args_schema(**(request.arguments or {}))
                    # Prepare tools: unset fields stay absent so an
                    # explicit null (clear this field) is distinguishable
                    # from untouched; every other tool dumps as before.
                    kwargs = (
                        validated.model_dump(exclude_unset=True)
                        if request.name in PREPARE_TOOL_NAMES
                        else validated.model_dump()
                    )
                except PydanticValidationError as exc:
                    # Name the field: "Extra inputs are not permitted" alone does
                    # not tell the model WHICH argument to drop, so it retries
                    # blind. Only the field path goes back, never the value
                    # (an argument can carry customer text).
                    first = exc.errors()[0]
                    field = ".".join(str(part) for part in first.get("loc", ()))
                    reason = first.get("msg", str(exc))
                    prepared["status"] = "error"
                    prepared["error"] = (
                        f"invalid tool arguments: {field}: {reason}"
                        if field
                        else f"invalid tool arguments: {reason}"
                    )
                    return prepared
                # §132 scope binding: only handlers that declare `context`
                # receive the server-side customer/conversation binding.
                import inspect

                tool_context: dict[str, str | None] | None = None
                if "context" in inspect.signature(spec.handler).parameters:
                    tool_context = {
                        "customer_id": str(customer_id) if customer_id else None,
                        "conversation_id": (str(conversation_id) if conversation_id else None),
                    }
                    if customer_image_url:
                        # §12/§132: the customer's photo is server-bound —
                        # the tool reads it from here, never from args.
                        tool_context["customer_image"] = customer_image_url
                    if vision_state:
                        # The coordinator's server-side photo verdict: the
                        # classified kind gates find_product_by_image (the
                        # model cannot re-propose a kind the server
                        # refused), and a precomputed MatchResult is
                        # reused so the paid pipeline runs once per photo.
                        if vision_state.get("classified_kind") is not None:
                            tool_context["image_kind_classified"] = str(
                                vision_state["classified_kind"]
                            )
                        if vision_state.get("match") is not None:
                            tool_context["vision_match"] = vision_state["match"]
                    kwargs["context"] = tool_context
                prepared["kwargs"] = kwargs
                prepared["tool_context"] = tool_context
        return prepared

    async def _run_prepared_tool_call(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run: AgentRun,
        agent: Agent | None,
        prepared: dict[str, Any],
        conversation_id: uuid.UUID | None,
        handler_session: AsyncSession | None = None,
    ) -> dict[str, Any]:
        """Execute one prepared call; returns its outcome fields, unrecorded.

        ``session`` is the run's session (approvals and their rows live
        there). ``handler_session``, when given, is the session the handler
        itself runs on — a parallel read gets its own, because an async
        session is not concurrency-safe and the run row is uncommitted, so
        bookkeeping cannot move off the run session.
        """
        request = prepared["request"]
        status = prepared["status"]
        error = prepared["error"]
        result: dict | None = None
        duration_ms: int | None = None
        spec = prepared["spec"]
        if spec is not None and status == "ok":
            kwargs = prepared["kwargs"]
            tool_context = prepared["tool_context"]
            run_on = handler_session if handler_session is not None else session
            started = datetime.now(UTC)
            try:
                # §135: HIGH-risk tools suspend the run until a human
                # approves. The approval row is durable — the run resumes
                # (or dies) on the decision. No current customer tool is
                # HIGH; the path stays for the platform's future agents.
                from app.modules.ai.approvals import ApprovalService
                from app.modules.ai.tools import requires_approval

                if await requires_approval(
                    spec, tool_context, autonomy=getattr(agent, "autonomy", None)
                ):
                    # §135 + G-02: the approval is bound to THESE arguments.
                    # The payload recorded on the request is what a human
                    # approved, and the resume must present the identical
                    # payload — otherwise it is not the action that was
                    # approved, whatever the action name says.
                    #
                    # The signed image URL is the one volatile piece: it is
                    # re-minted with a fresh expiry on every run, so
                    # keeping it in the payload would make the resume's
                    # hash differ from the grant's and strand the flow.
                    # It is transport, not the decision — excluded.
                    approval_args = {k: v for k, v in kwargs.items() if k != "context"}
                    if tool_context is not None:
                        approval_args["context"] = {
                            k: v for k, v in tool_context.items() if k != "customer_image"
                        }
                    approval_payload = {"arguments": approval_args}
                    granted = await ApprovalService.find_granted(
                        session,
                        tenant_id,
                        conversation_id=conversation_id,
                        action=request.name,
                        payload=approval_payload,
                    )
                    # An approval a human already granted for this exact
                    # conversation+action+arguments is the resume path:
                    # execute ONCE and consume it, so one approval can never
                    # authorize repeated executions. A new customer message
                    # since it was granted makes it stale — the context it
                    # was decided on no longer holds, so re-evaluate rather
                    # than auto-continue.
                    if (
                        granted is not None
                        and conversation_id is not None
                        and await ApprovalService.is_stale_for_conversation(
                            session,
                            conversation_id,
                            since=(granted.decided_at or granted.created_at),
                        )
                    ):
                        granted = None
                    if granted is not None:
                        await ApprovalService.consume(session, granted)
                        # The savepoint wraps the HANDLER ONLY: if it fails,
                        # its partial writes roll back but the approval
                        # stays consumed — a retry needs a fresh human
                        # grant instead of silently re-using this one.
                        async with run_on.begin_nested():
                            result = await spec.handler(run_on, tenant_id, **kwargs)
                    else:
                        # The action has NOT happened. Park the run and
                        # return WITHOUT calling the handler — executing
                        # here would run a HIGH-risk tool (create order,
                        # refund, delete) with no human in the loop while
                        # the UI showed "waiting for approval".
                        await ApprovalService.request(
                            session,
                            tenant_id,
                            run_id=run.id,
                            conversation_id=conversation_id,
                            entity_type="tool",
                            entity_id=request.name,
                            action=request.name,
                            risk_level="HIGH",
                            payload=approval_payload,
                        )
                        run.status = "WAITING_APPROVAL"
                        status = "awaiting_approval"
                        result = {"awaiting_approval": True}
                else:
                    # Same containment for the no-approval path: a failing
                    # tool must not poison the run's transaction — the
                    # failed ToolCall row below has to be writable.
                    async with run_on.begin_nested():
                        result = await spec.handler(run_on, tenant_id, **kwargs)
            except ExternalProviderError as exc:
                # Provider failures are NOT designed outcomes: the
                # exception text can carry the provider's response body
                # (which may echo request content). The model gets a
                # fixed category, the full text goes to the logs, and the
                # trace row stays inspectable without leaking bodies.
                status = "error"
                error = f"model provider rejected the call ({exc.code})"
                logger.warning(
                    "ai.tool_provider_error tool=%s detail=%s",
                    request.name,
                    str(exc)[:500],
                )
            except DomainError as exc:
                # Designed outcome: a tool MEANT to say this (insufficient
                # stock, unknown id, duplicate SKU). The message is data
                # the model may act on — it never carries internals.
                status = "error"
                error = str(exc)
            except AIBudgetFallbackRequested as exc:
                # Designed outcome too (§42 on_exceed == "fallback"): the
                # budget gate refused the call because a cap is exhausted.
                # It is a plain Exception, not a DomainError, so without
                # this guard it fell into the generic branch below and the
                # model heard "tool failed unexpectedly" — retrying blind
                # against a budget that cannot move. The explicit budget
                # story is the data the model needs to stop and report.
                status = "error"
                error = str(exc)
            except Exception:
                # Unexpected failure. The exception text may carry SQL
                # fragments, connection strings, filesystem paths, keys
                # or provider bodies — NONE of it enters the model's
                # context; the model gets the fixed generic outcome and
                # the full traceback goes to the logs for a human.
                status = "error"
                error = "tool failed unexpectedly"
                logger.exception(
                    "ai tool call failed",
                    extra={"tool": request.name, "run_id": str(run.id)},
                )
            else:
                duration_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)
        return {"status": status, "error": error, "result": result, "duration_ms": duration_ms}

    async def _record_tool_call(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run: AgentRun,
        prepared: dict[str, Any],
        outcome: dict[str, Any],
        conversation_id: uuid.UUID | None,
        inbound_message_id: uuid.UUID | str | None,
    ) -> dict[str, Any]:
        """Write the ToolCall row on the run's session and shape the outcome."""
        request = prepared["request"]
        agent_tool = prepared["agent_tool"]
        spec_for_key = prepared["spec_for_key"]
        status = outcome["status"]
        error = outcome["error"]
        result = outcome["result"]
        # The key the audit row claims. A call that never executed (parked on an
        # approval, or denied) claims none — that is what lets the approved
        # resume write its own row under the same semantic key.
        idempotency_key = compute_tool_idempotency_key(
            risk_level=spec_for_key.risk_level if spec_for_key else "LOW",
            conversation_id=conversation_id,
            inbound_message_id=inbound_message_id,
            run_id=run.id,
            tool_call_id=request.id,
            tool_name=request.name,
            arguments=request.arguments,
            status=status,
        )
        try:
            # The savepoint mirrors the ProcessedEvent consumer-inbox pattern:
            # a loser of the (tenant_id, idempotency_key) insert race rolls its
            # own row back without poisoning the run's transaction.
            async with session.begin_nested():
                session.add(
                    ToolCall(
                        tenant_id=tenant_id,
                        run_id=run.id,
                        agent_tool_id=agent_tool.id if agent_tool else None,
                        name=request.name,
                        args=request.arguments or {},
                        result=result,
                        idempotency_key=idempotency_key,
                        status=status,
                        error=error,
                        duration_ms=outcome["duration_ms"] if status == "ok" else None,
                    )
                )
                await session.flush()
        except IntegrityError:
            # Lost the insert race — only EXECUTED rows claim a key, so the
            # winner is a call that actually performed the side effect, and its
            # outcome is the honest answer. The conversation lease makes this
            # unreachable for two CONCURRENT conversation runs; a duplicate
            # delivery, or a conversation-less caller with no lease, is where
            # the race lives.
            prior = (
                await session.execute(
                    select(ToolCall).where(
                        ToolCall.tenant_id == tenant_id,
                        ToolCall.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one()
            return {
                "name": prior.name,
                "status": prior.status,
                "error": prior.error,
                "result": prior.result,
            }

        if status == "denied":
            result = {"error": error}
        elif status == "error":
            result = {"error": error or "tool failed"}
        # `args` rides the outcome so downstream consumers (media collection
        # reads product ids) never re-query the ToolCall row.
        return {
            "name": request.name,
            "status": status,
            "error": error,
            "result": result,
            "args": request.arguments or {},
        }

    async def _execute_tool(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run: AgentRun,
        agent: Agent | None = None,
        agent_tools: list[AgentTool],
        request: ToolCallRequest,
        customer_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        inbound_message_id: uuid.UUID | str | None = None,
        customer_image_url: str | None = None,
        vision_state: dict | None = None,
        channel: str = "chat",
    ) -> dict[str, Any]:
        """Run one requested tool call under the agent's policy; record the row.

        §132: HIGH-risk tools (§15) require a durable human approval BEFORE
        execution — the run suspends as WAITING_APPROVAL. The tool's context
        pins the conversation's customer server-side (§132 scope binding).

        §15-16: idempotency — a call that EXECUTED claims a key (semantic for
        side-effecting tools, per-run for reads), so a retried run or replayed
        event that re-issues it finds the prior ToolCall row and returns its
        result without executing the handler twice. See
        compute_tool_idempotency_key for what does NOT claim one.
        """
        prepared = await self._prepare_tool_call(
            session,
            tenant_id,
            run=run,
            agent=agent,
            agent_tools=agent_tools,
            request=request,
            customer_id=customer_id,
            conversation_id=conversation_id,
            inbound_message_id=inbound_message_id,
            customer_image_url=customer_image_url,
            vision_state=vision_state,
            channel=channel,
        )
        if prepared["immediate"] is not None:
            return prepared["immediate"]
        outcome = await self._run_prepared_tool_call(
            session,
            tenant_id,
            run=run,
            agent=agent,
            prepared=prepared,
            conversation_id=conversation_id,
        )
        return await self._record_tool_call(
            session,
            tenant_id,
            run=run,
            prepared=prepared,
            outcome=outcome,
            conversation_id=conversation_id,
            inbound_message_id=inbound_message_id,
        )

    async def _execute_tool_round(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        run: AgentRun,
        agent: Agent | None,
        agent_tools: list[AgentTool],
        requests: list[ToolCallRequest],
        parallel: bool,
        customer_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        inbound_message_id: uuid.UUID | str | None = None,
        customer_image_url: str | None = None,
        vision_state: dict | None = None,
        on_tool_result: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        _deduped: bool = False,
        precomputed: dict[str, tuple[dict[str, Any], dict[str, Any]]] | None = None,
        channel: str = "chat",
    ) -> list[dict[str, Any]]:
        """Execute one round of tool calls, in request order in the result.

        Independent calls are the ones the model issued together. When the
        kind opted into parallel calls and every call in the round is a
        plain LOW read (no approval can be required of it), their handlers
        run concurrently, each on its own tenant-bound session; preparation
        and recording stay serial on the run's session, so idempotency,
        policy and the audit rows behave exactly as the serial path. Any
        other round — one call, a denied/unknown name, anything approval-
        bound — runs serially and stops at an approval park, as before.
        """
        # Batch design: identical calls in one round execute once. The model
        # sometimes repeats a read (white + white); running it twice doubles
        # DB work and delays the answer for zero new information. Outcomes
        # are cloned back into request order; one audit row per unique call.
        if not _deduped and len(requests) > 1:
            seen: dict[tuple[str, str], int] = {}
            unique: list[ToolCallRequest] = []
            mapping: list[int] = []
            for request in requests:
                try:
                    key = (
                        request.name,
                        json.dumps(
                            getattr(request, "arguments", None) or {}, sort_keys=True, default=str
                        ),
                    )
                except (TypeError, ValueError):
                    key = (request.name, repr(getattr(request, "arguments", None)))
                if key not in seen:
                    seen[key] = len(unique)
                    unique.append(request)
                mapping.append(seen[key])
            if len(unique) < len(requests):
                unique_outcomes = await self._execute_tool_round(
                    session,
                    tenant_id,
                    run=run,
                    agent=agent,
                    agent_tools=agent_tools,
                    requests=unique,
                    parallel=parallel,
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    inbound_message_id=inbound_message_id,
                    customer_image_url=customer_image_url,
                    vision_state=vision_state,
                    on_tool_result=on_tool_result,
                    _deduped=True,
                    precomputed=precomputed,
                    channel=channel,
                )
                import copy as _copy

                return [_copy.deepcopy(unique_outcomes[i]) for i in mapping]
        prepared_calls = []
        for request in requests:
            if precomputed and request.id in precomputed:
                prepared_calls.append(precomputed[request.id][0])
                continue
            prepared_calls.append(
                await self._prepare_tool_call(
                    session,
                    tenant_id,
                    run=run,
                    agent=agent,
                    agent_tools=agent_tools,
                    request=request,
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    inbound_message_id=inbound_message_id,
                    customer_image_url=customer_image_url,
                    vision_state=vision_state,
                    channel=channel,
                )
            )

        def _plain_read(prepared: dict[str, Any]) -> bool:
            from app.modules.ai.tools import _money_action_for_tool, _mutating_verb_for_tool

            spec = prepared["spec"]
            return prepared["immediate"] is not None or (
                spec is not None
                and prepared["status"] == "ok"
                and spec.risk_level == "LOW"
                and _mutating_verb_for_tool(spec.name) is None
                and _money_action_for_tool(spec.name) is None
            )

        async def _emit(outcome: dict[str, Any]) -> None:
            """Hand one finished outcome to the carrier immediately.

            A carrier failure (the voice socket went away) never costs the
            turn: the outcome is already recorded, and the final answer
            still carries it.
            """
            if on_tool_result is None:
                return
            try:
                await on_tool_result(outcome)
            except Exception:  # noqa: BLE001 - streaming never costs the answer
                logger.warning("ai.tool_result_stream_failed", exc_info=True)

        outcomes: list[dict[str, Any]] = []
        # Parallel handlers need their own sessions from the SAME engine the
        # run session is bound to. A session bound to a single connection
        # (a savepoint-scoped test session) cannot spawn siblings that see
        # its uncommitted rows, so that shape stays serial.
        from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

        handler_factory = (
            async_sessionmaker(bind=session.bind, expire_on_commit=False)
            if isinstance(session.bind, AsyncEngine)
            else None
        )
        if (
            parallel
            and handler_factory is not None
            and len(prepared_calls) > 1
            and all(map(_plain_read, prepared_calls))
        ):
            from app.core.db import bind_tenant

            _semaphore = asyncio.Semaphore(8)

            async def _run_one(prepared: dict[str, Any]) -> dict[str, Any]:
                if precomputed and prepared["request"].id in precomputed:
                    return precomputed[prepared["request"].id][1]
                if prepared["immediate"] is not None:
                    return prepared["immediate"]
                async with _semaphore, handler_factory() as handler_session:
                    await bind_tenant(handler_session, tenant_id)
                    # The sibling is the session for EVERYTHING this
                    # parallel call touches. Passing the run session
                    # here meant N parallel calls could each reach
                    # for it (approval probe, ORM attribute refresh)
                    # at once — concurrent use of one async session,
                    # the asyncpg InterfaceError that lost a spoken
                    # answer whole (2026-12-19). Plain reads never
                    # need the run session: approvals are for HIGH /
                    # money calls, which never run in this branch.
                    outcome = await self._run_prepared_tool_call(
                        handler_session,
                        tenant_id,
                        run=run,
                        agent=agent,
                        prepared=prepared,
                        conversation_id=conversation_id,
                        handler_session=handler_session,
                    )
                return outcome

            # Completion order, not request order: a finished part is
            # recorded and handed to the carrier the moment it lands, so a
            # slow sibling never holds a fast result hostage. The returned
            # list stays in request order (the model reads its calls back
            # in the order it issued them).
            indexed: list[dict[str, Any] | None] = [None] * len(prepared_calls)
            pending = {
                asyncio.ensure_future(_run_one(prepared)): index
                for index, prepared in enumerate(prepared_calls)
            }
            while pending:
                done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    index = pending.pop(task)
                    prepared = prepared_calls[index]
                    outcome = task.result()
                    if prepared["immediate"] is None:
                        outcome = await self._record_tool_call(
                            session,
                            tenant_id,
                            run=run,
                            prepared=prepared,
                            outcome=outcome,
                            conversation_id=conversation_id,
                            inbound_message_id=inbound_message_id,
                        )
                    indexed[index] = outcome
                    # An early-executed read was already handed to the
                    # carrier when it finished during the model stream;
                    # emitting again would make voice repeat itself.
                    if not (precomputed and prepared["request"].id in precomputed):
                        await _emit(outcome)
            return [outcome for outcome in indexed if outcome is not None]

        for prepared in prepared_calls:
            early = precomputed.get(prepared["request"].id) if precomputed else None
            if prepared["immediate"] is not None:
                outcomes.append(prepared["immediate"])
                if early is None:
                    await _emit(prepared["immediate"])
                continue
            outcome = (
                early[1]
                if early is not None
                else await self._run_prepared_tool_call(
                    session,
                    tenant_id,
                    run=run,
                    agent=agent,
                    prepared=prepared,
                    conversation_id=conversation_id,
                )
            )
            recorded = await self._record_tool_call(
                session,
                tenant_id,
                run=run,
                prepared=prepared,
                outcome=outcome,
                conversation_id=conversation_id,
                inbound_message_id=inbound_message_id,
            )
            outcomes.append(recorded)
            if early is None:
                await _emit(recorded)
            if outcome["status"] == "awaiting_approval":
                # §135: suspend — later calls in the round do not run.
                break
        return outcomes
