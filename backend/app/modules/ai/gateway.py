"""AI gateway — model routing, cost recording and monthly budget enforcement.

Reads the tenant's ``model_configs`` row for the requested alias; chat aliases
then fall back to the deployment-wide primary provider settings, while
``embedding`` falls back only to its own ``AI_EMBEDDING_*`` settings and
``omni`` has no settings fallback at all (a chat model is neither). Every call writes a
``model_calls`` row (tokens, latency, cost estimate). The gateway NEVER
commits — it flushes inside the caller's transaction.

The deployment-wide primary provider is configured by ``AI_PROVIDER_PRIMARY``
/ ``AI_MODEL_PRIMARY`` / ``AI_BASE_URL_PRIMARY`` / ``AI_API_KEY_PRIMARY``, all
declared in ``app/core/config.py``. The model name is read as a declared field,
not through ``getattr``: a missing field used to degrade the request to
``model="openai"`` (the provider name), and ``extra="ignore"`` swallowed the
env var, so the misconfiguration was invisible until the provider returned a
400 that no tenant could attribute to configuration.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors as _errors
from app.core.circuit_breaker import PROVIDER_AI, get_breaker
from app.core.config import get_settings
from app.core.errors import ValidationError
from app.modules.ai import budget as _budget
from app.modules.ai.models import ModelCall, ModelConfig
from app.modules.ai.providers import (
    TEXT_EMBEDDING_DIMENSIONS,
    AIProvider,
    ChatCompletionResult,
    EmbeddingProvider,
    JinaMultimodalEmbeddingProvider,
    MultimodalContent,
    MultimodalEmbeddingProvider,
    RerankerProvider,
)
from app.modules.ai.usage import PLATFORM_BUCKET, AgentBucket, book_usage_best_effort

# Budget management & financial guardrails (Section 42): the implementation
# lives in budget.py; the gateway is the surface runtime, the message worker
# and the test suite import these names FROM. Plain assignments, not aliased
# imports: a lint sweep that read aliased re-exports as dead imports crashed
# the workers service at import time (2026-10-17) - assignments survive it.
BUDGET_ALERT_THRESHOLDS = _budget.BUDGET_ALERT_THRESHOLDS
BUDGET_LOCK_WAIT_SECONDS = _budget.BUDGET_LOCK_WAIT_SECONDS
MONTHLY_BUDGET_CAP = _budget.MONTHLY_BUDGET_CAP
RESERVATION_TTL_MINUTES = _budget.RESERVATION_TTL_MINUTES
_COST_PER_INPUT_TOKEN = _budget._COST_PER_INPUT_TOKEN
_COST_PER_OUTPUT_TOKEN = _budget._COST_PER_OUTPUT_TOKEN
_IMAGE_TOKEN_FLOOR = _budget._IMAGE_TOKEN_FLOOR
_daily_cap = _budget._daily_cap
_day_spend = _budget._day_spend
_default_cap = _budget._default_cap
_month_spend = _budget._month_spend
_on_budget_exceeded = _budget._on_budget_exceeded
_raise_budget_alerts = _budget._raise_budget_alerts
_reserved_spend = _budget._reserved_spend
_resolve_cap = _budget._resolve_cap
_tenant_budget_lock_id = _budget._tenant_budget_lock_id
AIBudgetExhaustedError = _budget.AIBudgetExhaustedError
AIKillSwitchError = _budget.AIKillSwitchError
ai_kill_switch_engaged = _budget.ai_kill_switch_engaged
AIBudgetFallbackRequested = _budget.AIBudgetFallbackRequested
RateLimitExceededError = _errors.RateLimitExceededError
enforce_budget = _budget.enforce_budget
estimate_cost = _budget.estimate_cost
expire_stale_reservations = _budget.expire_stale_reservations
reserve_budget = _budget.reserve_budget
settle_reservation = _budget.settle_reservation

logger = logging.getLogger(__name__)

#: Rough characters per token for the reservation estimate. The provider bills exact tokens;
#: this only has to be honest about the ORDER of the input, because it is what the hard cap
#: holds before the call.
_CHARS_PER_TOKEN = 4


def _estimate_input_tokens(messages: list[dict], tools: list[dict] | None = None) -> int:
    """Everything that goes over the wire as input, not just the messages.

    The tool schemas ride in the same request as the messages and are billed as input on
    EVERY call of the turn — measured at 6644 characters (~1661 tokens) for the three
    assistant tools, against ~950 tokens of messages for a real turn. The reservation used to
    count only the messages, so each call held roughly a third of what it was about to spend
    and a shop could pass the hard cap by that factor before the gate noticed. The estimate is
    deliberately generous in the same direction the old one was not: a reservation that is
    too small is a cap that does not hold, and a reservation that is too big is released by
    settle_reservation the moment the call returns.
    """
    payload = len(str(messages)) + len(str(tools or ()))
    return payload // _CHARS_PER_TOKEN


# Single source of truth for gateway model aliases. Registry validation
# (core/registry.py) and the runtime's _alias_for both import THIS set —
# a new alias is added here and nowhere else.
ALIASES = frozenset({"fast", "strong", "cheap", "embedding", "fallback", "omni"})

#: Statuses that mean "this upstream is having a moment", not "this request is wrong". Measured on
#: production (fecc1d47): two of three questions came back to the owner as HTTP 409 because the
#: primary model answered 503 «Service temporarily unavailable» and the turn had no second attempt,
#: even though a healthy fallback model is configured on the same key (its own rate-limit window).
_PROVIDER_TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


# §43: PII redaction. Applied to message content before sending to an
# external AI provider when the tenant's AIProviderPolicy has
# pii_redaction_required=True. The detector is policy.py's — the same one
# classification uses — so redaction masks exactly what classification
# flagged as restricted (emails, real phone shapes, Luhn-valid cards,
# structured national IDs, IBANs) and leaves ordinary business figures
# and dates intact for the model. The previous gateway-local patterns
# duplicated the classifier's and shared its flaw: any long digit run
# (an ISO date in the system context) counted as a phone number.


def _contains_nontext_media(messages: list[dict]) -> bool:
    """Whether a provider payload contains image/audio/video bytes or URLs."""
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        if any(
            isinstance(part, dict)
            and part.get("type") in {"image_url", "input_audio", "audio_url", "video_url"}
            for part in content
        ):
            return True
    return False


def _redact_pii(messages: list[dict]) -> list[dict]:
    """§43: mask PII in message content before sending to an AI provider.

    Returns a NEW list (does not mutate the input). EVERY message's
    ``content`` is scanned whatever its role, and tool-call arguments
    with it — exactly the text classification scans, so a customer
    phone inside a tool result (or echoed into a tool call, or riding
    a role this function did not list) is masked here rather than
    re-flagged restricted after redaction and blocking the turn, or
    leaving unredacted under a policy that demanded redaction. The
    role list this used to carry was a classify/redact mismatch: a
    payload could classify restricted on text redaction never touched.
    """
    from app.modules.ai.policy import redact_pii_text

    redacted: list[dict] = []
    for msg in messages:
        out = dict(msg)
        content = msg.get("content")
        if isinstance(content, str):
            out["content"] = redact_pii_text(content)
        elif isinstance(content, list):
            parts = []
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                ):
                    parts.append({**part, "text": redact_pii_text(part["text"])})
                else:
                    parts.append(part)
            out["content"] = parts
        calls = msg.get("tool_calls")
        if isinstance(calls, list):
            masked_calls = []
            for call in calls:
                if isinstance(call, dict) and isinstance(call.get("function"), dict):
                    function = dict(call["function"])
                    if isinstance(function.get("arguments"), str):
                        function["arguments"] = redact_pii_text(function["arguments"])
                    masked_calls.append({**call, "function": function})
                else:
                    masked_calls.append(call)
            out["tool_calls"] = masked_calls
        redacted.append(out)
    return redacted


# Resolved alias -> provider config, keyed by tenant and alias, for a few seconds only.
#
# Every chat turn resolves the alias at least once, and the answer round resolves it again on the
# same turn's critical path — each resolution is a SELECT on a table that changes only when an
# operator edits a model, i.e. never during a conversation. Measured on fihrist.world, the gap
# between the read landing and the model request starting was 762 ms (trace a4cf5039), and this
# lookup sat inside it. A five-second life is short enough that an edited model is picked up by the
# next turn a person can notice, and long enough that a burst of questions pays for one read.
#
# Only the RESOLVED config is cached, never a failure: an unresolvable alias must keep raising so a
# misconfigured tenant hears about it instead of being served a stale model.
_MODEL_CONFIG_TTL_SECONDS = 5.0
_MODEL_CONFIG_CACHE: dict[tuple[UUID, str], tuple[float, dict[str, Any]]] = {}


def forget_model_config(tenant_id: UUID, alias: str | None = None) -> None:
    """Drop the cached resolution for a tenant, so an edit is visible on the next call."""
    stale = [
        key
        for key in _MODEL_CONFIG_CACHE
        if key[0] == tenant_id and (alias is None or key[1] == alias)
    ]
    for key in stale:
        _MODEL_CONFIG_CACHE.pop(key, None)


async def resolve_model_config(
    session: AsyncSession, tenant_id: UUID, alias: str
) -> dict[str, Any]:
    """Resolve alias -> provider config (tenant model_configs row, then settings).

    Returns {"provider", "model", "base_url", "api_key"}.
    """
    if alias not in ALIASES:
        raise ValidationError(f"unknown model alias: {alias}")

    cached = _MODEL_CONFIG_CACHE.get((tenant_id, alias))
    if cached is not None and (time.monotonic() - cached[0]) < _MODEL_CONFIG_TTL_SECONDS:
        return dict(cached[1])

    resolved = await _resolve_model_config_uncached(session, tenant_id, alias)
    _MODEL_CONFIG_CACHE[(tenant_id, alias)] = (time.monotonic(), dict(resolved))
    return resolved


async def _resolve_model_config_uncached(
    session: AsyncSession, tenant_id: UUID, alias: str
) -> dict[str, Any]:
    row = (
        await session.execute(
            select(ModelConfig).where(
                ModelConfig.tenant_id == tenant_id,
                ModelConfig.alias == alias,
                ModelConfig.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        config = dict(row.config or {})
        api_key = str(config.get("api_key") or "")
        # §68: secret_ref overrides the inlined api_key when present.
        if row.secret_ref:
            from app.core.secrets import get_secret_store
            from app.core.tenancy import tenant_scope

            # The secret store resolves its scope from the CONTEXT variable,
            # not this session — an HTTP request binds it in identity/deps,
            # but a worker (or any future caller) may reach here without it.
            # The tenant_id is a parameter of THIS function: bind it for the
            # lookup instead of failing closed one layer away from the bug.
            async with tenant_scope(session, tenant_id):
                secret_value = await get_secret_store().get_or_none(row.secret_ref)
            if secret_value:
                api_key = secret_value
        return {
            "provider": row.provider,
            "model": row.model,
            "base_url": str(config.get("base_url") or ""),
            "api_key": api_key,
            "extra": config,
        }

    settings = get_settings()

    # `embedding` and `omni` NEVER fall back to the chat primary settings.
    # They are different model kinds: sending the chat model name to
    # /embeddings earned a provider 404 that failed a merchant's policy save
    # (2026-12-13), and an omni voice turn on a text chat model would fail
    # the same unattributable way. Each resolves only from its own config —
    # a tenant model_configs row (above) or, for embedding, the dedicated
    # AI_EMBEDDING_* deployment settings — and otherwise raises
    # ValidationError, which the knowledge/policy write paths turn into
    # "stored pending, unindexed" instead of a failed save.
    if alias == "embedding":
        model = (getattr(settings, "ai_embedding_model", "") or "").strip()
        base_url = (getattr(settings, "ai_embedding_base_url", "") or "").strip()
        if not model or not base_url:
            missing = [
                name
                for name, value in (
                    ("AI_EMBEDDING_MODEL", model),
                    ("AI_EMBEDDING_BASE_URL", base_url),
                )
                if not value
            ]
            raise ValidationError(
                "no embedding model configured: set "
                + " and ".join(missing)
                + " or add an 'embedding' model_configs row for this tenant"
            )
        dimensions = int(getattr(settings, "ai_embedding_dimensions", 0) or 0)
        return {
            "provider": (getattr(settings, "ai_embedding_provider", "") or "").strip() or "openai",
            "model": model,
            "base_url": base_url,
            "api_key": getattr(settings, "ai_embedding_api_key", "") or "",
            "extra": {"dimensions": dimensions} if dimensions > 0 else {},
        }
    if alias == "omni":
        raise ValidationError(
            "no omni model configured: add an 'omni' model_configs row for "
            "this tenant (the chat primary is not an omni model)"
        )

    provider = getattr(settings, "ai_provider_primary", "") or ""
    if not provider:
        raise ValidationError(f"no model configured for alias {alias}")
    model = getattr(settings, "ai_model_primary", "") or ""
    if not model:
        # Never fall back to the provider name: an OpenAI-compatible endpoint
        # rejects `model="openai"`, and the operator needs to hear WHICH knob
        # is missing rather than debug a tenant's chat failures.
        raise ValidationError(
            f"no model name configured for alias {alias}: set AI_MODEL_PRIMARY "
            "or add a model_configs row for this tenant"
        )
    return {
        "provider": provider,
        "model": model,
        "base_url": getattr(settings, "ai_base_url_primary", "") or "",
        "api_key": getattr(settings, "ai_api_key_primary", "") or "",
    }


# Budget management functions & guardrails (§42) are implemented in
# app.modules.ai.budget and re-exported above for backward compatibility.


class AIGateway:
    """Single entry point for model calls — resolves config, records spend."""

    def __init__(self, provider: AIProvider | None = None) -> None:
        self._provider = provider or AIProvider()
        self._embeddings = EmbeddingProvider()
        self._vision_embeddings = MultimodalEmbeddingProvider()
        self._vision_embeddings_jina = JinaMultimodalEmbeddingProvider()
        self._reranker = RerankerProvider()

    def _provider_breaker(self, config: dict[str, Any]):
        """The breaker for THIS provider endpoint — not for all providers at once.

        §47 first wired the chat request behind the process-wide ``provider.ai``
        breaker, which named ONE breaker for every provider on the platform: a
        tenant's self-hosted or misconfigured endpoint failing repeatedly opened
        that single breaker and blocked every OTHER tenant's calls to completely
        different providers — one bad endpoint became a platform-wide AI outage,
        the opposite of the degradation-not-catastrophe goal. The breaker name is
        therefore scoped to the endpoint's HOST: every tenant of the same
        upstream (api.openai.com) still backs off together, because that IS one
        downstream dependency, while a dead private endpoint cannot reach across
        the network boundary to anyone else. Host, not URL: path/query noise
        must not fragment one provider into N breakers (N failures before any
        backoff is the bug the registry exists to prevent).
        """
        host = (urlsplit(config.get("base_url") or "").hostname or "").lower()
        return get_breaker(f"{PROVIDER_AI}:{host or 'unspecified'}")

    async def chat(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        alias: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        disable_reasoning: bool = False,
        reasoning_effort: str | None = None,
        agent_id: UUID | None = None,
        run_id: UUID | None = None,
        # Hand the answer over as the provider writes it. Only the WRITE-OUT round streams (tools
        # are not offered there): a half-written tool call cannot be acted on. ``None`` (every
        # caller that is not a streaming chat turn) is byte-for-byte the old behaviour.
        on_delta: Callable[[str], Awaitable[None]] | None = None,
        # Each tool call the moment its arguments complete on a streamed
        # tool round, so a plain read starts while the model still writes.
        on_tool_call: Callable[[Any], Awaitable[None]] | None = None,
        # Fired the moment a streamed round's first tool-call fragment
        # arrives, so buffered content can be dropped unspoken.
        on_tool_call_start: Callable[[], Awaitable[None]] | None = None,
        _client: Any | None = None,
    ) -> ChatCompletionResult:
        # v1 kill switch first: an engaged switch refuses before the
        # reservation, the trace, config resolution and any provider spend.
        _budget.enforce_ai_kill_switch(f"chat:{alias}")
        # §42 reserve: hold budget BEFORE anything else, so a run that cannot
        # afford to proceed fails fast (and before config resolution, which is
        # the order callers already rely on). Reserving up front is also what
        # stops N concurrent runs from all passing the same read-only preflight
        # and overshooting the cap.
        # Priced for the deployment primary model: config resolution (a
        # possible tenant override) happens after the hold by design, and
        # the actual booking below re-prices for the model that ran. The
        # hold only has to be the right order of money, not the invoice.
        estimated = estimate_cost(
            tokens_in=_estimate_input_tokens(messages, tools),
            tokens_out=max_tokens or 1024,
            model=getattr(get_settings(), "ai_model_primary", "") or None,
        )
        # Two independent round trips: the budget hold is a write on THIS request's
        # session, the trace start is a write on the trace's own connection, and neither
        # reads the other's result. Paying for them one after the other is time the owner
        # waits for no answer. The hold still happens before the call and before config
        # resolution, so a run that cannot afford to proceed still fails fast; a hold that
        # fails leaves at most an unclosed start event on a row that is about to be marked
        # failed, which no reader shows.
        from app.modules.ai.chat import trace as chat_trace

        # Config resolution joins the same gather ONLY when the
        # reservation runs on its own short transaction (voice/chat
        # turns): then the three are independent round trips and
        # serialising them was silence before the model started.
        # Without that mark the reservation writes on THIS session,
        # and gathering a second query on it is concurrent use of one
        # async session — the asyncpg InterfaceError that lost a
        # whole spoken answer (2026-12-19). That path keeps the old
        # serial order exactly.
        if _budget._wants_short_transaction(session):
            gathered = await asyncio.gather(
                reserve_budget(session, tenant_id, agent_id=agent_id, estimated_cost=estimated),
                chat_trace.start("model", tools_offered=len(tools or [])),
                resolve_model_config(session, tenant_id, alias),
                return_exceptions=True,
            )
            reservation_id, trace_id, config = gathered
            if isinstance(reservation_id, BaseException):
                raise reservation_id
            if isinstance(trace_id, BaseException):
                trace_id = None  # a trace line never costs the answer
            if isinstance(config, BaseException):
                # The hold was taken in parallel; settle it here, the
                # finally below has not been entered yet.
                with contextlib.suppress(Exception):
                    await asyncio.shield(settle_reservation(session, reservation_id))
                    await asyncio.shield(session.flush())
                raise config
        else:
            reservation_id, trace_id = await asyncio.gather(
                reserve_budget(session, tenant_id, agent_id=agent_id, estimated_cost=estimated),
                chat_trace.start("model", tools_offered=len(tools or [])),
            )
            config = None  # resolved inside the try, as before

        # ── Everything below MUST settle the reservation, even if a pre-send
        #    gate (fairness, egress policy) rejects the call.  A single outer
        #    try…finally guarantees settle_reservation runs.
        started = time.perf_counter()
        status = "ok"
        result: ChatCompletionResult | None = None
        # Tokens charged to the tenant's daily fairness counter before the call (0 until charged).
        fairness_charged = 0
        fairness_user = None  # bound asker for the per-user share, if any
        # The owner's assistant times each model call onto the answer being written (a no-op
        # anywhere else); started above, in parallel with the budget hold.
        try:
            if config is None:
                config = await resolve_model_config(session, tenant_id, alias)
            # §144: tenant fairness budget — a single tenant's AI consumption
            # must not starve the rest of the platform. This is a token-level
            # gate (estimated tokens), separate from the cost-level gate (§42)
            # which is about money.
            from app.core.fairness import ResourceType
            from app.core.fairness import consume as consume_fairness

            fairness_charged = (len(str(messages)) // 4) + (max_tokens or 1024)

            # §43: data-egress policy — is this tenant allowed to send data to
            # this provider/model? This is NOT authorization (the entitlement
            # check already happened); it is a DATA-CLASSIFICATION gate. A
            # provider with no policy row is allowed (fail-open; see policy.py).
            #
            # The spec's pre-send order is honored literally:
            # Classify → Redact where required → Apply policy → Send. Redaction
            # can downgrade the class (masked PII is no longer restricted), so
            # the gate is evaluated with the class the payload actually has when
            # it would leave this process.
            #
            # Fairness (Redis) and egress evaluation (one policy SELECT)
            # are independent round trips on the pre-model path; paying
            # them serially was silence the caller hears. The fairness
            # refusal still wins exactly as before.
            from app.modules.ai.policy import AIProviderPolicyService, classify_data

            region = str((config.get("extra") or {}).get("region") or "")
            data_class = classify_data(messages)
            # Per-user fairness (Batch N): when a staff asker is bound,
            # their daily share is charged beside the tenant budget so
            # one member cannot burn the shop's whole day. No bound
            # user (customer agent, jobs) = tenant cap only, as before.
            from app.core.fairness import consume_user, current_fairness_user

            fairness_user = current_fairness_user()
            fairness_ok, user_fairness_ok, egress_decision = await asyncio.gather(
                consume_fairness(tenant_id, ResourceType.AI_TOKENS, units=fairness_charged),
                consume_user(tenant_id, fairness_user, units=fairness_charged),
                AIProviderPolicyService.evaluate(
                    session,
                    tenant_id,
                    provider=config["provider"],
                    model=config["model"],
                    data_class=data_class,
                    region=region or None,
                ),
            )
            if not fairness_ok:
                # Deliberately NOT a ValidationError: the worker treats that as
                # a permanent failure and dead-letters the customer's message
                # immediately. A spent fairness budget is a spend ceiling, and
                # the auto-reply hook turns it into a human handover.
                raise AIBudgetExhaustedError(
                    "tenant AI token fairness budget exhausted — daily limit reached"
                )
            if not user_fairness_ok:
                raise AIBudgetExhaustedError(
                    "per-user AI token fairness budget exhausted — daily limit reached"
                )

            # One egress gate for every send this call makes — primary
            # here, failover below. The decision gathered above is the
            # primary's first evaluation; the gate redacts/re-evaluates
            # when the policy demands it and refuses what stays blocked.
            async def _egress_gate(active: dict, msgs: list[dict], decision=None) -> list[dict]:
                active_region = str((active.get("extra") or {}).get("region") or "")
                active_class = classify_data(msgs)
                if decision is None:
                    decision = await AIProviderPolicyService.evaluate(
                        session,
                        tenant_id,
                        provider=active["provider"],
                        model=active["model"],
                        data_class=active_class,
                        region=active_region or None,
                    )
                if decision.redact_required:
                    if _contains_nontext_media(msgs) and decision.policy_id is not None:
                        # Text redaction cannot remove spoken PII, labels
                        # embedded in a photo, or the media itself. Do not
                        # send any multimodal payload under a policy that
                        # requires redaction we cannot faithfully perform.
                        raise ValidationError(
                            "AI provider policy requires redaction, but this request "
                            "contains non-text media that cannot be redacted"
                        )
                    # §43: actually redact PII before sending.
                    class_before_redaction = active_class
                    msgs = _redact_pii(msgs)
                    active_class = classify_data(msgs)
                    decision = await AIProviderPolicyService.evaluate(
                        session,
                        tenant_id,
                        provider=active["provider"],
                        model=active["model"],
                        data_class=active_class,
                        region=active_region or None,
                    )
                    if (
                        not decision.allowed
                        and decision.policy_id is None
                        and _contains_nontext_media(msgs)
                    ):
                        # Text is redacted; what remains restricted is the
                        # media itself, governed under the no-policy
                        # default by scan + signed URL, not refusal. An
                        # explicit redaction policy still blocks above.
                        from app.modules.ai.policy import PolicyDecision

                        decision = PolicyDecision(
                            allowed=True,
                            reason="no policy; text redacted, scan-cleared media allowed",
                            redact_required=False,
                            policy_id=None,
                        )
                    logger.info(
                        "ai.provider_redaction_applied tenant=%s provider=%s "
                        "class_before=%s class_after=%s allowed=%s",
                        tenant_id,
                        active["provider"],
                        class_before_redaction,
                        active_class,
                        decision.allowed,
                    )
                if not decision.allowed:
                    raise ValidationError(
                        f"AI provider blocked by data-egress policy: {decision.reason}"
                    )
                return msgs

            messages = await _egress_gate(config, messages, egress_decision)

            # §47: the ONE provider HTTP request goes through the breaker for
            # THIS provider endpoint (see _provider_breaker), so a dead or slow
            # provider is backed off instead of hammered — and its failure does
            # not stop a different provider.
            #
            # CircuitOpenError is a DomainError and is re-raised unchanged by the
            # handler below, so an open breaker stays visible as an open breaker.
            # Streaming is for the round that only WRITES the answer: with tools offered the
            # model may be deciding, and a half-written tool call cannot be acted on. A streamed
            # send returns the same complete, accounted result, so everything below is unchanged.
            # A tool round streams too when a carrier waits on its
            # content: a direct answer (no tool call) is written in
            # that round, and waiting for the whole round before the
            # first sentence reached TTS was the measured voice delay
            # (2026-12-19: brain 7.17s, model 3.38s, first audio
            # 7.40s, streamed_sentences=1 at turn end). The caller
            # gates the content (see runtime's delta gate): nothing
            # is spoken until a sentence completes with no tool call
            # started, and on_tool_call_start drops the buffer.
            _stream = on_delta is not None or on_tool_call is not None

            async def _send(active: dict) -> ChatCompletionResult:
                if _stream:
                    return await self._provider_breaker(active).call(
                        self._provider.chat_stream,
                        base_url=active["base_url"],
                        api_key=active["api_key"],
                        model=active["model"],
                        messages=messages,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        # The streamed round is the ANSWER round: dropping
                        # the reasoning controls here (as this branch used
                        # to) ran a full reasoning pass inside the output
                        # budget and returned think-only empties.
                        disable_reasoning=disable_reasoning,
                        reasoning_effort=reasoning_effort,
                        on_delta=on_delta,
                        on_tool_call=on_tool_call,
                        on_tool_call_start=on_tool_call_start,
                        _client=_client,
                    )
                return await self._provider_breaker(active).call(
                    self._provider.chat,
                    base_url=active["base_url"],
                    api_key=active["api_key"],
                    model=active["model"],
                    messages=messages,
                    tools=tools,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    disable_reasoning=disable_reasoning,
                    reasoning_effort=reasoning_effort,
                    _client=_client,
                )

            try:
                result = await _send(config)
            except _errors.ExternalProviderError as exc:
                status_code = int((exc.details or {}).get("status_code") or 0)
                if status_code not in _PROVIDER_TRANSIENT_STATUSES or alias == "fallback":
                    raise
                fallback = await resolve_model_config(session, tenant_id, "fallback")
                if (
                    fallback.get("model") == config.get("model")
                    and fallback.get("provider") == config.get("provider")
                    and fallback.get("base_url") == config.get("base_url")
                ):
                    raise
                logger.warning(
                    "ai.provider_failover alias=%s model=%s status=%s to=%s",
                    alias,
                    config.get("model"),
                    status_code,
                    fallback.get("model"),
                )
                config = fallback
                # Failover is a NEW egress: the primary's policy verdict
                # says nothing about this provider/model/region. A
                # fallback the tenant denied, or one that demands
                # redaction the primary did not, must be re-evaluated
                # (and redacted) before the payload leaves — the old
                # path re-sent the primary-cleared payload unchecked.
                _budget.enforce_ai_kill_switch(f"chat:{alias}:failover")
                messages = await _egress_gate(config, messages)
                result = await _send(config)
            if result is not None and not result.tool_calls and not (result.content or "").strip():
                # An empty completion is a provider failure the caller
                # retries; name its shape here so the next one is evidence
                # (finish_reason=length + tokens_out spent = reasoning ate
                # the budget), not another mystery «الرد رجع فاضي».
                logger.warning(
                    "ai.empty_completion alias=%s model=%s finish_reason=%s "
                    "tokens_in=%s tokens_out=%s streamed=%s first_token_ms=%s "
                    "first_tool_call_ms=%s cached_tokens=%s",
                    alias,
                    config.get("model") if config else None,
                    getattr(result, "finish_reason", None),
                    result.tokens_in,
                    result.tokens_out,
                    _stream,
                    result.first_token_ms,
                    result.first_tool_call_ms,
                    result.cached_tokens,
                )
            return result
        except Exception:
            status = "error"
            raise
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "ai.model_call alias=%s model=%s latency_ms=%s first_token_ms=%s "
                "first_tool_call_ms=%s tools_offered=%s tool_calls=%s "
                "tokens_in=%s tokens_out=%s status=%s",
                alias,
                config.get("model") if config else None,
                latency_ms,
                result.first_token_ms if result else None,
                result.first_tool_call_ms if result else None,
                len(tools or []),
                len(result.tool_calls) if result else 0,
                result.tokens_in if result else 0,
                result.tokens_out if result else 0,
                status,
            )
            tokens_in = result.tokens_in if result else 0
            tokens_out = result.tokens_out if result else 0
            if trace_id is not None:
                thinking, cut = chat_trace.clip_reasoning(result.reasoning if result else None)
                await chat_trace.end(
                    trace_id,
                    "model",
                    latency_ms,
                    ok=status == "ok",
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    tools_called=[c.name for c in (result.tool_calls if result else [])],
                    answered=bool(result and result.content),
                    reasoning=thinking,
                    reasoning_cut=cut,
                )
            session.add(
                ModelCall(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    alias=alias,
                    provider=(config["provider"] if config else "unknown"),
                    model=(config["model"] if config else "unknown"),
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost=(
                        estimate_cost(
                            tokens_in,
                            tokens_out,
                            model=(result.raw_model if result else None)
                            or (config["model"] if config else None),
                            pricing=((config or {}).get("extra") or {}).get("pricing"),
                        )
                        if result
                        else Decimal(0)
                    ),
                    latency_ms=latency_ms,
                    status=status,
                )
            )
            # §144: the counter was charged an ESTIMATE before the call (prompt length / 4 plus
            # 1024 reply tokens). Settle it to what the call really used: give back the unused part
            # (a model that answers in 150 tokens is not billed 1024, a failed or refused call is
            # not billed at all) and add what the estimate missed (the tool schemas are not in
            # `messages`, so a real prompt runs ~1.5k tokens above the estimate; measured live, a
            # question was charged 4.6k of 6.9k used). Best effort and never raises.
            if fairness_charged:
                from app.core.fairness import ResourceType as _RT
                from app.core.fairness import charge_extra as charge_fairness_extra
                from app.core.fairness import refund as refund_fairness

                if result is None:
                    delta = -fairness_charged  # the call never completed: nothing was spent
                elif result.tokens_in + result.tokens_out > 0:
                    delta = (result.tokens_in + result.tokens_out) - fairness_charged
                else:
                    # A provider that reports no usage reads as 0/0 here. That is "unknown", not
                    # "free": keep the estimate, or a silent provider would open the budget wide.
                    delta = 0
                if delta < 0:
                    await asyncio.shield(refund_fairness(tenant_id, _RT.AI_TOKENS, units=-delta))
                elif delta > 0:
                    await asyncio.shield(
                        charge_fairness_extra(tenant_id, _RT.AI_TOKENS, units=delta)
                    )
                # Settle the per-user share by the same delta.
                if fairness_user is not None and delta:
                    from app.core.fairness import charge_extra_user, refund_user

                    if delta < 0:
                        await asyncio.shield(refund_user(tenant_id, fairness_user, units=-delta))
                    else:
                        await asyncio.shield(
                            charge_extra_user(tenant_id, fairness_user, units=delta)
                        )
            # §42 settle (P1-2): release the hold whether the call succeeded or not —
            # a failed or cancelled call must not hold budget until its TTL expires.
            # Shielded against asyncio.wait_for cancellation so the hold is always released.
            try:
                await asyncio.shield(settle_reservation(session, reservation_id))
                await asyncio.shield(session.flush())
            except Exception:
                logger.warning(
                    "ai.settle_reservation_failed reservation=%s",
                    reservation_id,
                    exc_info=True,
                )

    async def embed(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        texts: list[str],
        run_id: UUID | None = None,
        agent_id: UUID | AgentBucket | None = None,
        _client: Any | None = None,
    ) -> list[list[float]]:
        """Embed texts through the tenant's 'embedding' alias (recorded too).

        ``agent_id`` attributes the spend to the calling agent's bucket when the caller knows
        it; genuinely agent-less spend (knowledge ingestion) stays on PLATFORM_BUCKET.
        """
        _budget.enforce_ai_kill_switch("embed")
        # Resolve BEFORE reserving: with no embedding model configured this
        # raises ValidationError, and a reservation taken first would leak
        # (nothing settles it on that path) on every policy/knowledge write.
        config = await resolve_model_config(session, tenant_id, "embedding")
        # Stored vectors are Vector(1536); a configured dimensions other
        # than 1536 (AI_EMBEDDING_DIMENSIONS or a tenant row's config)
        # can only produce un-storable vectors. Refuse HERE — before the
        # budget reservation, the egress evaluation, and any provider
        # spend — so a misconfigured deployment does not book a
        # reservation + error ModelCall per tenant on every backfill
        # pass. Writes land pending with this reason named, instead of
        # failing at flush.
        configured_dimensions = (config.get("extra") or {}).get("dimensions")
        if isinstance(configured_dimensions, bool) or (
            isinstance(configured_dimensions, float) and not configured_dimensions.is_integer()
        ):
            raise ValidationError(
                f"embedding dimensions={configured_dimensions!r} is not a whole number; "
                f"set AI_EMBEDDING_DIMENSIONS={TEXT_EMBEDDING_DIMENSIONS} or remove it"
            )
        try:
            configured_dimensions = (
                int(configured_dimensions) if configured_dimensions is not None else None
            )
        except (TypeError, ValueError):
            raise ValidationError(
                f"embedding dimensions={configured_dimensions!r} is not a number; "
                f"set AI_EMBEDDING_DIMENSIONS={TEXT_EMBEDDING_DIMENSIONS} or remove it"
            ) from None
        if configured_dimensions not in (None, 0, TEXT_EMBEDDING_DIMENSIONS):
            raise ValidationError(
                f"embedding dimensions={configured_dimensions} does not match the "
                f"stored {TEXT_EMBEDDING_DIMENSIONS}-dim columns; set "
                f"AI_EMBEDDING_DIMENSIONS={TEXT_EMBEDDING_DIMENSIONS} or remove it"
            )
        # §42: embeddings spend budget like chat — reserve up front so the cap
        # holds under concurrency, then settle after the call.
        estimated_tokens = sum(len(t) for t in texts) // 4
        estimated = estimate_cost(
            tokens_in=estimated_tokens,
            tokens_out=0,
            model=config["model"],
            pricing=(config.get("extra") or {}).get("pricing"),
        )
        reservation_id = await reserve_budget(
            session, tenant_id, agent_id=None, estimated_cost=estimated
        )

        # §43: data-egress policy on the embedding path too — embeddings
        # carry customer text to a provider, so the same gate applies (same
        # Classify → Redact → Apply order as chat).
        from app.modules.ai.policy import AIProviderPolicyService, classify_data

        region = str((config.get("extra") or {}).get("region") or "")
        data_class = classify_data(texts)
        egress_decision = await AIProviderPolicyService.evaluate(
            session,
            tenant_id,
            provider=config["provider"],
            model=config["model"],
            data_class=data_class,
            region=region or None,
        )
        if egress_decision.redact_required:
            # §43: redact PII in embedding texts too — embeddings carry
            # customer text to a provider, so the same gate applies.
            texts = [_redact_pii([{"role": "user", "content": t}])[0]["content"] for t in texts]
            data_class = classify_data(texts)
            egress_decision = await AIProviderPolicyService.evaluate(
                session,
                tenant_id,
                provider=config["provider"],
                model=config["model"],
                data_class=data_class,
                region=region or None,
            )

        started = time.perf_counter()
        status = "ok"
        vectors: list[list[float]] = []
        try:
            if not egress_decision.allowed:
                # Inside the try on purpose: the old raise sat BEFORE it, so an egress-blocked
                # call booked nothing but also never settled its reservation — the hold leaked
                # until its TTL. A blocked call never reached the provider, so it books zero
                # (refund-to-zero, like a failed chat call) and the hold is released below.
                raise ValidationError(
                    f"AI embedding provider blocked by data-egress policy: {egress_decision.reason}"
                )
            # §47: embeddings spend the per-endpoint breaker for THEIR endpoint
            # (see _provider_breaker). Wrapping only `chat` left a dead
            # provider reachable through the embedding path — it would be
            # hammered there while the chat breaker sat open.
            vectors = await self._provider_breaker(config).call(
                self._embeddings.embed,
                base_url=config["base_url"],
                api_key=config["api_key"],
                model=config["model"],
                texts=texts,
                dimensions=configured_dimensions or None,
                expected_dimensions=TEXT_EMBEDDING_DIMENSIONS,
                _client=_client,
            )
            return vectors
        except BaseException:
            # CancelledError too: a deadline-cancelled call (the backfill
            # sweep's hard pass budget) must book ZERO like any failed
            # call, not the full estimate as if it had succeeded. The
            # finally bookkeeping below still runs to settle the hold.
            status = "error"
            raise
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            # Failed or blocked attempts book ZERO (refund-to-zero, the chat rule): the old
            # code booked the full estimate for a call the provider never billed, so the cap
            # and the usage card charged the shop for spend that never happened.
            booked_tokens = estimated_tokens if status == "ok" else 0
            booked_cost = estimated if status == "ok" else Decimal(0)
            session.add(
                ModelCall(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    alias="embedding",
                    provider=config["provider"],
                    model=config["model"],
                    tokens_in=booked_tokens,
                    tokens_out=0,
                    cost=booked_cost,
                    latency_ms=latency_ms,
                    status=status,
                )
            )
            # §42 ledger: the reservation above only HOLDS budget; the spend itself lands in
            # ai_usage here, or the cap and the usage summary never see it (the runner books
            # only its own chat calls). Best effort: a booking failure must not cost the caller
            # its vectors.
            await book_usage_best_effort(
                session,
                tenant_id,
                agent_id=agent_id if agent_id is not None else PLATFORM_BUCKET,
                tokens_in=booked_tokens,
                tokens_out=0,
                cost=booked_cost,
            )
            # §42 settle: release the hold whether the call succeeded or not.
            try:
                await asyncio.shield(settle_reservation(session, reservation_id))
                await asyncio.shield(session.flush())
            except Exception:
                logger.warning(
                    "ai.settle_reservation_failed reservation=%s",
                    reservation_id,
                    exc_info=True,
                )

    async def embed_vision(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        contents: list[MultimodalContent],
        run_id: UUID | None = None,
        agent_id: UUID | AgentBucket | None = None,
        _client: Any | None = None,
    ) -> list[list[float]]:
        """Embed image/text contents through the vision embedding provider.

        Same governance skeleton as embed() — budget reservation, data-egress
        policy, endpoint breaker, ModelCall row. The vision modules used to
        call MultimodalEmbeddingProvider directly: real provider spend with no
        reservation and no record, so a tenant over its cap could still burn
        money by sending photos.

        Captions can be redacted; an image URL cannot (redacting one destroys
        the request), so redaction applies to text parts only. The image
        token floor is a billing abstraction — the provider bills per image,
        the exact number is opaque, and the budget cap needs a positive
        estimate to enforce anything at all.
        """
        _budget.enforce_ai_kill_switch("embed_vision")
        settings = get_settings()
        if not contents:
            raise ValueError("contents must not be empty")
        provider = settings.ai_embedding_vision_provider
        model = settings.ai_embedding_vision_model
        base_url = settings.ai_embedding_vision_base_url
        api_key = settings.ai_embedding_vision_api_key
        if not base_url or not api_key:
            raise ValidationError("vision embedding provider is not configured")

        estimated_tokens = sum(
            (len(c.text) // 4 if c.text else 0) + (_IMAGE_TOKEN_FLOOR if c.image else 0)
            for c in contents
        )
        estimated = estimate_cost(tokens_in=estimated_tokens, tokens_out=0, model=model)
        reservation_id = await reserve_budget(
            session, tenant_id, agent_id=None, estimated_cost=estimated
        )

        from app.modules.ai.policy import AIProviderPolicyService, classify_data

        started = time.perf_counter()
        status = "ok"
        vectors: list[list[float]] = []
        try:

            def _classify() -> str:
                return classify_data(
                    [
                        {
                            "role": "user",
                            "content": c.text if c.text is not None else c.image,
                        }
                        for c in contents
                    ]
                )

            decision = await AIProviderPolicyService.evaluate(
                session,
                tenant_id,
                provider=provider,
                model=model,
                data_class=_classify(),
                region=None,
            )
            if decision.redact_required:
                contents = [
                    MultimodalContent(
                        text=(
                            _redact_pii([{"role": "user", "content": c.text}])[0]["content"]
                            if c.text is not None
                            else None
                        ),
                        image=c.image,
                    )
                    for c in contents
                ]
                decision = await AIProviderPolicyService.evaluate(
                    session,
                    tenant_id,
                    provider=provider,
                    model=model,
                    data_class=_classify(),
                    region=None,
                )
            if not decision.allowed:
                raise ValidationError(
                    f"AI vision provider blocked by data-egress policy: {decision.reason}"
                )

            embedder = (
                self._vision_embeddings_jina if provider == "jina" else self._vision_embeddings
            )
            vectors = await self._provider_breaker({"base_url": base_url}).call(
                embedder.embed,
                base_url=base_url,
                api_key=api_key,
                model=model,
                contents=contents,
                expected_dimensions=settings.ai_embedding_vision_dimensions,
                _client=_client,
            )
            return vectors
        except Exception:
            status = "error"
            raise
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            # Refund-to-zero, like chat and embed(): an egress-blocked or failed vision
            # call never reached the provider, so it books no tokens and no cost.
            booked_tokens = estimated_tokens if status == "ok" else 0
            booked_cost = estimated if status == "ok" else Decimal(0)
            session.add(
                ModelCall(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    alias="vision_embedding",
                    provider=provider,
                    model=model,
                    tokens_in=booked_tokens,
                    tokens_out=0,
                    cost=booked_cost,
                    latency_ms=latency_ms,
                    status=status,
                )
            )
            # §42 ledger: same as embed() — the reservation only holds budget; the spend lands
            # in ai_usage here, or vision spend stays invisible to the cap and the usage card.
            await book_usage_best_effort(
                session,
                tenant_id,
                agent_id=agent_id if agent_id is not None else PLATFORM_BUCKET,
                tokens_in=booked_tokens,
                tokens_out=0,
                cost=booked_cost,
            )
            try:
                await asyncio.shield(settle_reservation(session, reservation_id))
                await asyncio.shield(session.flush())
            except Exception:
                logger.warning(
                    "ai.settle_reservation_failed reservation=%s",
                    reservation_id,
                    exc_info=True,
                )

    async def rerank_vision(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        query: str,
        documents: list[dict[str, str]],
        top_n: int | None = None,
        run_id: UUID | None = None,
        agent_id: UUID | AgentBucket | None = None,
        _client: Any | None = None,
    ) -> list:
        """Rerank through the reranker provider under the same governance.

        The payload is image URLs plus the query URL — nothing redactable, so
        a policy that demands redaction blocks the call instead of sending
        unredacted data.
        """
        _budget.enforce_ai_kill_switch("rerank_vision")
        settings = get_settings()
        provider = settings.ai_reranker_provider
        model = settings.ai_reranker_model
        base_url = settings.ai_reranker_base_url
        api_key = settings.ai_reranker_api_key
        if not base_url or not api_key:
            raise ValidationError("reranker provider is not configured")

        estimated_tokens = (len(query) // 4) + _IMAGE_TOKEN_FLOOR * len(documents)
        estimated = estimate_cost(tokens_in=estimated_tokens, tokens_out=0, model=model)
        reservation_id = await reserve_budget(
            session, tenant_id, agent_id=None, estimated_cost=estimated
        )

        from app.modules.ai.policy import AIProviderPolicyService, classify_data

        started = time.perf_counter()
        status = "ok"
        results: list = []
        try:
            data_class = classify_data(
                [{"role": "user", "content": query}]
                + [{"role": "user", "content": d.get("image", "")} for d in documents]
            )
            decision = await AIProviderPolicyService.evaluate(
                session,
                tenant_id,
                provider=provider,
                model=model,
                data_class=data_class,
                region=None,
            )
            if not decision.allowed or decision.redact_required:
                raise ValidationError(
                    f"AI reranker blocked by data-egress policy: {decision.reason}"
                )

            results = await self._provider_breaker({"base_url": base_url}).call(
                self._reranker.rerank,
                base_url=base_url,
                api_key=api_key,
                model=model,
                query=query,
                documents=documents,
                top_n=top_n,
                _client=_client,
            )
            return results
        except Exception:
            status = "error"
            raise
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            # Refund-to-zero, like chat and embed(): an egress-blocked or failed rerank
            # never reached the provider, so it books no tokens and no cost.
            booked_tokens = estimated_tokens if status == "ok" else 0
            booked_cost = estimated if status == "ok" else Decimal(0)
            session.add(
                ModelCall(
                    tenant_id=tenant_id,
                    run_id=run_id,
                    alias="vision_rerank",
                    provider=provider,
                    model=model,
                    tokens_in=booked_tokens,
                    tokens_out=0,
                    cost=booked_cost,
                    latency_ms=latency_ms,
                    status=status,
                )
            )
            # §42 ledger: same as embed() — the reservation only holds budget; the spend lands
            # in ai_usage here, or rerank spend stays invisible to the cap and the usage card.
            await book_usage_best_effort(
                session,
                tenant_id,
                agent_id=agent_id if agent_id is not None else PLATFORM_BUCKET,
                tokens_in=booked_tokens,
                tokens_out=0,
                cost=booked_cost,
            )
            try:
                await asyncio.shield(settle_reservation(session, reservation_id))
                await asyncio.shield(session.flush())
            except Exception:
                logger.warning(
                    "ai.settle_reservation_failed reservation=%s",
                    reservation_id,
                    exc_info=True,
                )
