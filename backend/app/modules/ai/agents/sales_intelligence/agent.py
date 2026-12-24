"""The SI agent orchestrator — the shop's one main brain, chat and voice.

Runs a question through the platform AgentRunner with the SI tools
registered: THE MODEL decides what to read (tool calls), what knowledge to
use and what to say. There is no deterministic router, no keyword intent
matching and no template/floor answer anywhere in this path (HAMED,
2026-12-09). The server's only post-pass is number-grounding validation:
every figure in the model's draft must trace to a tool result or the
carried knowledge, and a rejected draft is rewritten BY THE MODEL once.
When the model cannot produce a provable answer after the runner's
retries, the turn raises an honest provider error — the chat row lands
``failed`` with a retry, voice speaks the failure note — never a canned
answer dressed as the assistant's words.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

# Re-export: the provisioning single-source test imports the canonical prompt
# FROM this module (the agent module is the prompt's public face) — the alias
# form keeps it alive under any lint sweep.
from app.core.errors import ExternalProviderError
from app.core.guardrails import screen_inbound as _screen_inbound
from app.modules.ai.agents.sales_intelligence import (
    permissions as _permissions,
)
from app.modules.ai.agents.sales_intelligence import (
    tools as _si_tools,  # noqa: F401 — registers the SI tools at import
)
from app.modules.ai.agents.sales_intelligence.coverage import (
    regenerate_on_rejected_answer,
)
from app.modules.ai.agents.sales_intelligence.prompts import (  # noqa: F401,E402
    SI_SYSTEM_PROMPT as SI_SYSTEM_PROMPT,
)
from app.modules.ai.agents.sales_intelligence.response import (
    allowed_numbers_from_facts,
    derived_numbers_from_facts,
    item_only_numbers,
    labelled_item_facts,
    note_for_the_model,
    period_dates_from_evidence,
    recorded_days_from_evidence,
    stock_scope_totals,
    typed_evidence_from_facts,
    validate_answer,
    window_days_from_evidence,
)
from app.modules.ai.chat import trace as chat_trace
from app.modules.analytics.capabilities import (
    CapabilityContext,
    EvidenceStore,
    load_store_metric_profile,
)
from app.modules.analytics.contracts import (
    AnalysisPeriod,
    Comparison,
    DataQuality,
    DataQualityStatus,
    DriverResult,
    EvidencePack,
    Finding,
    MaturityPolicy,
    MaturityStatus,
    MetricFact,
    Outcome,
)


def _note_span(mark: float, key: str) -> float:
    """Note how long the stretch that began at ``mark`` took, and hand back a fresh mark.

    The chat turn's summary could only say «other» for the time between the model and the
    tools, because nothing measured it: a live answer measured 5,147 ms with 416 ms named and
    2,875 ms unattributed. Each boundary that costs real time (the started event, the whole
    runner call so its own overhead separates from the model round, the evidence/pack build,
    the number gate) now writes its own number, so the next cut is aimed at a measured stretch
    instead of a guess.
    """
    now = time.perf_counter()
    chat_trace.note_ms(key, (now - mark) * 1000)
    return now


logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AnalysisResult:
    """§12.2 — the agent boundary result (no HTTP/UI knowledge)."""

    outcome: Outcome
    answer: str
    findings: list[Finding] = field(default_factory=list)
    facts: list[dict] = field(default_factory=list)
    evidence_hash: str | None = None
    analysis_id: uuid.UUID | None = None
    saved_evidence_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    tool_calls_made: list[dict] = field(default_factory=list)
    data_quality: DataQuality = field(
        default_factory=lambda: DataQuality(status=DataQualityStatus.COMPLETE)
    )
    _t_span = time.perf_counter()
    guardrail_reason: str | None = None
    provider: str | None = None
    model: str | None = None
    model_version: str | None = None
    agent_version: int = 1
    prompt_version: str | None = "1"
    # KPI/findings cards ride only when figures were asked for. A how-to
    # answer («أعمل مرتجع ازاي؟») that happened to read returns carried an
    # unrequested returns card (live 2026-12-08); the text is the answer.
    show_kpi_cards: bool = True
    # The facts that may become evidence cards, when the question's shape
    # decides them (stock ask → the available count, never the price card
    # beside it). None keeps every fact under the card rules in chat/turns.
    card_facts: list[dict] | None = None
    # Chart specs the metric reads earned (metric_tools.chart_for), stored
    # on the same turn row chat and voice share, rendered as chart blocks.
    chart_blocks: list[dict] = field(default_factory=list)
    # The shop's currency, so a money card can say ج.م instead of nothing.
    currency: str = "EGP"


class AnalysisRequest(BaseModel):
    """§12.1 — AnalysisInput v1: one question, no session chain yet."""

    question: str = Field(min_length=1, max_length=2000)
    agent_id: uuid.UUID | None = None


class FindingOut(BaseModel):
    statement: str
    type: str
    relationship: str
    confidence: str
    confidence_reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class FindingStoredOut(BaseModel):
    """A stored finding as the GET route returns it."""

    statement: str
    type: str
    relationship: str
    confidence: str
    confidence_reasons: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    materiality: str


class AnalysisStoredOut(BaseModel):
    """§12.4 — a stored analysis as the GET route returns it (typed: the
    AI contract refuses open bodies on the ai surface)."""

    analysis_id: uuid.UUID
    run_id: uuid.UUID | None = None
    question: str
    outcome: str
    content_hash: str
    model: str | None = None
    # P1-12: the alias is not the model. Both halves of the provenance ship
    # with the stored answer so a reader can tell what produced it.
    provider: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None
    created_at: str
    pack: EvidencePack
    findings: list[FindingStoredOut]


class AnalysisOut(BaseModel):
    """§12.2 — the rendered result the dashboard consumes."""

    analysis_id: uuid.UUID | None = None
    outcome: str
    answer: str
    findings: list[FindingOut]
    facts: list[dict]
    data_quality_status: str
    guardrail_reason: str | None = None


class DeepAnalysisQueuedOut(BaseModel):
    """§13 — the 202 body: what was queued and where to poll."""

    job_id: uuid.UUID
    analysis_id: uuid.UUID
    status: str


#: Agents whose SI tools this process already verified, with the monotonic
#: time of the check. Provisioning is idempotent and tools are never
#: detached by this path, so re-reading agent_tools on EVERY turn — voice
#: silence before the model even starts — buys nothing. The TTL bounds
#: how long a manual detach can go unnoticed.
_SI_TOOLS_VERIFIED: dict[tuple[uuid.UUID, uuid.UUID], float] = {}
_SI_TOOLS_TTL_SECONDS = 600.0


async def ensure_si_tools(session: AsyncSession, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> None:
    """Idempotently attach the SI tools to the agent (§4.4). Read-only
    tools on the owner's own agent — no policy surface is bypassed."""
    key = (tenant_id, agent_id)
    verified_at = _SI_TOOLS_VERIFIED.get(key)
    if verified_at is not None and time.monotonic() - verified_at < _SI_TOOLS_TTL_SECONDS:
        return
    from app.modules.ai.agents.sales_intelligence.tools import SI_TOOLS
    from app.modules.ai.models import AgentTool

    existing = {
        row.name
        for row in (
            await session.execute(
                select(AgentTool).where(
                    AgentTool.tenant_id == tenant_id,
                    AgentTool.agent_id == agent_id,
                    AgentTool.name.in_(SI_TOOLS),
                )
            )
        ).scalars()
    }
    missing = [name for name in SI_TOOLS if name not in existing]
    if not missing:
        _SI_TOOLS_VERIFIED[key] = time.monotonic()
        return
    try:
        # Two analyses can provision concurrently. The loser of the unique
        # (tenant, agent, tool) race must roll back only its insert, not poison
        # the caller's transaction.
        async with session.begin_nested():
            for name in missing:
                session.add(AgentTool(tenant_id=tenant_id, agent_id=agent_id, name=name, policy={}))
            await session.flush()
    except IntegrityError:
        logger.info(
            "si.tools_already_provisioned tenant=%s agent=%s",
            tenant_id,
            agent_id,
        )
    _SI_TOOLS_VERIFIED[key] = time.monotonic()


def _rebuild_evidence(tool_calls_made: list[dict]) -> dict[str, list[dict]]:
    """Evidence payloads from every OK owner-assistant tool result.
    Collects facts, comparisons, dimensions, drivers, summaries,
    and full tool results (Report 4285 #6, #8)."""
    facts: list[dict] = []
    comparisons: list[dict] = []
    dimensions: list[dict] = []
    drivers: list[dict] = []
    summaries: list[dict] = []
    tool_results: list[dict] = []
    charts: list[dict] = []
    for call in tool_calls_made:
        if str(call.get("name", "")) not in _si_tools.SI_TOOLS or call.get("status") != "ok":
            continue
        res = call.get("result") or {}
        tool_results.append(res)
        facts.extend(res.get("facts") or [])
        comparisons.extend(res.get("comparisons") or [])
        dimensions.extend(res.get("dimensions") or [])
        drivers.extend(res.get("drivers") or [])
        if res.get("summary"):
            s = res.get("summary")
            summaries.append(s if isinstance(s, dict) else {"summary": s})
        if isinstance(res.get("chart"), dict):
            charts.append(res["chart"])
    return {
        "facts": facts,
        "comparisons": comparisons,
        "dimensions": dimensions,
        "drivers": drivers,
        "summaries": summaries,
        "tool_results": tool_results,
        "charts": charts,
    }


async def _recorded_days(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    actor_permissions: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """The first and last day each of the shop's sources was recorded, as dates only.

    An answer often says when the last order was ("the last order was on 17 September"), and the
    model writes it whether or not it called the data-status tool this turn, so the date was
    refused as unmeasured and the owner got a generic text instead of a correct answer. The server
    reads it itself, the same read-only query the tool runs, and hands the gate DATES ONLY: no
    counts, so no number becomes legal. A failure returns nothing and the answer is judged as
    before.
    """
    from app.modules.ai.agents.sales_intelligence.tools import _si_data_status

    try:
        result = await _si_data_status(session, tenant_id)
    except Exception:  # noqa: BLE001 — containment: the answer is still judged without it
        logger.warning("si.recorded_days_unread tenant=%s", tenant_id, exc_info=True)
        return []
    # Fail closed per source, like the data-status summary itself: a source
    # the asker may not read contributes no dates ("last order was on X"
    # needs orders:read). Unknown asker = no sources.
    from app.modules.ai.agents.sales_intelligence.tools import _RECORDED_SOURCE_PERMISSION

    held = set(actor_permissions or ())
    days: list[str] = []
    for row in (result.get("summary") or {}).get("sources") or []:
        if not isinstance(row, dict):
            continue
        needed = _RECORDED_SOURCE_PERMISSION.get(row.get("source"))
        if needed is None or needed not in held:
            continue
        days.extend(v for v in (row.get("first"), row.get("last")) if isinstance(v, str))
    return sorted(set(days))


def _rebuild_facts(tool_calls_made: list[dict]) -> list[dict]:
    """MetricFact payloads from every OK owner-assistant tool result."""
    return _rebuild_evidence(tool_calls_made)["facts"]


def _parse_period_boundary(value: str, fact_tz: str, *, is_end: bool) -> datetime:
    """Parse a period boundary in the FACT's own timezone, never naive-UTC.

    `_fact_payload` now emits full ISO datetimes (the store timezone is part
    of the payload), but legacy rows/events carry bare `YYYY-MM-DD` dates: a
    date is interpreted as the fact's LOCAL day — start at 00:00 local, end
    at the last instant of that local day — not as midnight UTC, which prior
    `replace(tzinfo=UTC)` quietly claimed (§15.2: that call relabels the
    timezone without converting a local time).
    """
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(fact_tz)
    if len(value) == 10:
        d = datetime.strptime(value, "%Y-%m-%d").date()
        t = datetime.max.time() if is_end else datetime.min.time()
        return datetime.combine(d, t, tzinfo=tz)
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def _facts_to_contracts(
    payloads: list[dict], timezone: str = "Africa/Cairo"
) -> dict[str, MetricFact]:
    """Rebuild the run-scoped evidence needed for findings/coverage (P1-20).
    Rebuilds facts transferring provenance fields from tool payload."""
    facts: dict[str, MetricFact] = {}
    now = datetime.now(UTC)
    for payload in payloads:
        fact_tz = payload.get("timezone") or timezone
        data_as_of = (
            datetime.fromisoformat(payload["data_as_of"]) if payload.get("data_as_of") else now
        )
        computed_at = (
            datetime.fromisoformat(payload["computed_at"]) if payload.get("computed_at") else now
        )

        period = AnalysisPeriod(
            start=_parse_period_boundary(payload["period_start"], fact_tz, is_end=False),
            end=_parse_period_boundary(payload["period_end"], fact_tz, is_end=True),
            timezone=fact_tz,
            attribution_basis=payload.get("attribution_basis", "placed_at"),
            maturity_policy=MaturityPolicy(kind=payload.get("maturity_policy", "immediate")),
            maturity_status=MaturityStatus(payload["maturity"]),
            data_as_of=data_as_of,
        )
        facts[payload["id"]] = MetricFact(
            id=payload["id"],
            metric=payload["metric"],
            value=Decimal(str(payload["value"])),
            unit=payload.get("unit", "orders"),
            period=period,
            # P1-12: the bucket a fact belongs to travels with it. The id is a
            # digest of metric+window+filters, so a rebuild that dropped the
            # filters would hold facts that no longer explain their own ids.
            filters=payload.get("filters") or {},
            source=payload.get("source", "orders"),
            computed_at=computed_at,
            data_as_of=data_as_of,
            maturity_status=MaturityStatus(payload["maturity"]),
        )
    return facts


async def _owner_notes_for_prompt(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID | None
) -> str:
    """The asker's own notes as a labelled block, or "" when there is nothing to show.

    Memory is a convenience, never a dependency: any failure reads as "no notes", and the read runs
    in a savepoint so a failed statement cannot poison the transaction the answer still needs."""
    if user_id is None:
        return ""
    from app.modules.ai.owner_memory import OwnerMemoryService

    try:
        async with session.begin_nested():
            return await OwnerMemoryService(session, tenant_id, user_id).render_for_prompt()
    except Exception:  # noqa: BLE001 - a memory problem must never cost the owner an answer
        logger.warning("owner_memory.read_failed tenant=%s", tenant_id, exc_info=True)
        return ""


def _shop_now(zone):
    """The current instant in the shop's zone. A seam so a test can pin the clock."""
    from app.modules.ai.agents.sales_intelligence.today import now_in

    return now_in(zone)


def _system_directive_for(
    stored: str | None, currency: str | None, tenant_id: uuid.UUID, merchant_tz: str
) -> str | None:
    """What rides last in the system message: the shop's dialect, then what day it is.

    Both are conveniences, never dependencies: each is built on its own, and a failure in one reads
    as "that part is absent" so the owner still gets an answer (and never loses the other part)."""
    from zoneinfo import ZoneInfo

    from app.modules.ai.agents.sales_intelligence.today import today_context

    parts: list[str] = []
    dialect_part = _style_directive_for(stored, currency, tenant_id)
    if dialect_part:
        parts.append(dialect_part)
    try:
        zone = ZoneInfo(merchant_tz)
        parts.append(today_context(_shop_now(zone), zone))
    except Exception:  # noqa: BLE001 - a date problem must never cost the owner an answer
        logger.warning("si_today.context_failed tenant=%s", tenant_id, exc_info=True)
    return "\n\n".join(parts) if parts else None


def _style_directive_for(
    stored: str | None, currency: str | None, tenant_id: uuid.UUID
) -> str | None:
    """The shop's dialect directive, or ``None`` when it cannot be worked out.

    Style is a convenience, never a dependency: any failure reads as "no directive" so the owner
    still gets an answer, in the model's default voice."""
    from app.modules.ai.agents.sales_intelligence import dialect

    try:
        return dialect.directive_for_shop(stored, currency)
    except Exception:  # noqa: BLE001 - a style problem must never cost the owner an answer
        logger.warning("si_dialect.directive_failed tenant=%s", tenant_id, exc_info=True)
        return None


async def _book_regen_usage(session, tenant_id, agent_id, result, regen_tokens) -> None:
    """Book the tokens of a second model call against the run and the monthly cap.

    The provider billed the call whether or not its text survived the gates. The runner already
    finalized the run row AND wrote its ai_usage record before returning (this stage runs AFTER
    run()), so folding into the in-memory result alone would mutate an object nobody re-persists:
    the cap reads SUM(ai_usage.cost) and the gateway writes only an audit ModelCall row. The delta
    is booked durably, in this transaction (deep self-review round 3, CRITICAL).
    """
    from app.modules.ai.budget import estimate_cost
    from app.modules.ai.models import AgentRun as _AgentRun
    from app.modules.ai.usage import record_usage

    result.tokens_in += regen_tokens[0]
    result.tokens_out += regen_tokens[1]
    if result.run_id is not None:
        run_row = await session.get(_AgentRun, result.run_id)
        if run_row is not None:
            run_row.tokens_in += regen_tokens[0]
            run_row.tokens_out += regen_tokens[1]
            run_row.cost = (run_row.cost or 0) + estimate_cost(
                *regen_tokens, model=getattr(result, "model_name", None)
            )
    await record_usage(
        session,
        tenant_id,
        agent_id=agent_id,
        tokens_in=regen_tokens[0],
        tokens_out=regen_tokens[1],
        cost=estimate_cost(*regen_tokens, model=getattr(result, "model_name", None)),
    )


def _card_facts_for(facts: list[dict], tool_results: list[dict]) -> list[dict] | None:
    """The facts that prove THIS answer, decided by what the model read.

    A card is evidence for the answer given, so the read's own shape decides
    it — never keywords in the question (no intent matching in the
    assistant): a product read cards its available count and price, a
    purchases read the purchased total, a sales read gross/net/orders/
    collected as measured. ``None`` (no shape matched) keeps every fact
    under the generic card rules in chat/turns.
    """
    capabilities = {str(r.get("capability") or "") for r in tool_results if isinstance(r, dict)}

    analytics = any(c.startswith("analytics_") for c in capabilities)
    if analytics:
        # The metric envelope's own headline value(s) prove an analytics
        # answer; when the headline was suppressed the labelled
        # current-period support facts the read marked ``card`` prove it.
        # Row facts and n/coverage facts are support, never cards — and
        # an analytics read with neither must not fall through to the
        # generic pool, which carded the bare ``*_n`` fact («2», live
        # 2026-12-09). Other reads' own shapes below may still card.
        chosen = [f for f in facts if f.get("headline") or f.get("card")]
        if chosen:
            return chosen

    def only(*metrics: str) -> list[dict]:
        return [f for f in facts if str(f.get("metric") or "") in metrics]

    if "channels" in capabilities:
        return []  # connection state is the answer; a count card proves nothing
    if "product_detail" in capabilities:
        # One available card with the product's total — per-variant facts
        # with different values would read as a contradiction and the card
        # rules would drop the very number asked for. The price rides beside
        # it: both are what the read measured about the one product.
        for result in tool_results:
            matches = result.get("matches") or [] if isinstance(result, dict) else []
            if len(matches) == 1 and matches[0].get("available_total") is not None:
                cards = [
                    {
                        "metric": "product_available_total",
                        "value": str(matches[0]["available_total"]),
                        "unit": "count",
                        "window": "",
                    }
                ]
                cards.extend(only("variant_price")[:1])
                return cards
        return only("product_available_total", "stock_available", "variant_price")
    if "purchases" in capabilities:
        return only("purchased_total")
    if "find_customer" in capabilities:
        return only("customer_total_spent", "customer_order_count")
    if "reply_agent_oversight" in capabilities:
        return only(
            "reply_agent_runs",
            "reply_agent_failed_runs",
            "reply_agent_open_escalations",
            "reply_agent_pending_approvals",
        )
    metrics = {str(f.get("metric") or "") for f in facts}
    if metrics & {"delivered_revenue", "pos_sales_total", "net_revenue", "pos_net_sales"}:
        chosen = only(
            "delivered_revenue",
            "pos_sales_total",
            "net_revenue",
            "pos_net_sales",
            "orders_placed",
            "collected_revenue",
        )
        # The net card: code computes delivered - refund from the measured
        # components when no net fact rode along (net_revenue is a composite
        # the compiler will not compute directly).
        by_metric = {str(f.get("metric") or ""): f for f in facts}
        if "net_revenue" not in by_metric and {"delivered_revenue", "refund_amount"} <= set(
            by_metric
        ):
            try:
                net = Decimal(str(by_metric["delivered_revenue"]["value"])) - Decimal(
                    str(by_metric["refund_amount"]["value"])
                )
            except Exception:  # noqa: BLE001 — a card is evidence, never a guess
                net = None
            if net is not None and net != Decimal(str(by_metric["delivered_revenue"]["value"])):
                # The net is computed from this read's components, so it was
                # measured over their period: it inherits the bounds, not
                # just the window length (live 2026-12-09 the net card for
                # yesterday was badged «النهارده» like the rest).
                gross = by_metric["delivered_revenue"]
                chosen.append(
                    {
                        "metric": "net_revenue",
                        "value": format(net.normalize(), "f"),
                        "unit": "money",
                        "window": gross.get("window", ""),
                        **{
                            key: gross[key]
                            for key in ("period_start", "period_end", "timezone", "data_as_of")
                            if gross.get(key)
                        },
                    }
                )
        return chosen
    return [] if analytics else None


async def _recorded_days_concurrent(session, tenant_id, *, actor_permissions=None):
    """Recorded-days on a sibling session, started before the model round.

    It used to run AFTER the runner: seven sequential source counts of
    pure post-model overhead on every reply. On an engine-bound session
    it overlaps the model call; a connection-bound session (tests)
    keeps the serial read after, exactly as before.
    """
    from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

    if not isinstance(session.bind, AsyncEngine):
        return None
    from app.core.db import bind_tenant

    factory = async_sessionmaker(bind=session.bind, expire_on_commit=False)
    async with factory() as sibling:
        await bind_tenant(sibling, tenant_id)
        return await _recorded_days(sibling, tenant_id, actor_permissions=actor_permissions)


async def _parallel_prep(session, tenant_id, *, agent_id, user_id):
    """ensure_si_tools + profile + owner notes, overlapped when possible.

    Sibling sessions need an engine-bound session; a connection-bound
    (test) session keeps the exact serial reads. ensure_si_tools stays
    on the main session because it may provision (write) tool rows.
    """
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

    if not isinstance(session.bind, AsyncEngine):
        await ensure_si_tools(session, tenant_id, agent_id)
        profile = await load_store_metric_profile(session, tenant_id)
        owner_notes = await _owner_notes_for_prompt(session, tenant_id, user_id)
        return profile, owner_notes

    from app.core.db import bind_tenant

    factory = async_sessionmaker(bind=session.bind, expire_on_commit=False)

    async def _profile():
        async with factory() as sibling:
            await bind_tenant(sibling, tenant_id)
            return await load_store_metric_profile(sibling, tenant_id)

    async def _notes():
        async with factory() as sibling:
            await bind_tenant(sibling, tenant_id)
            return await _owner_notes_for_prompt(sibling, tenant_id, user_id)

    _, profile, owner_notes = await asyncio.gather(
        ensure_si_tools(session, tenant_id, agent_id), _profile(), _notes()
    )
    return profile, owner_notes


def _default_period_hint(setting) -> str | None:
    """The chosen reporting period as a directive, or None.

    Only a period the shop actually chose is instructed. The registry
    default ("30d") is not a choice: injecting it made the model pass
    days=30 explicitly on questions naming no period — supplier
    purchases included — so the all-recorded reads never ran (live
    2026-12-11, «في آخر 30 يوم … المتحدة» twice). Even a chosen period
    scopes to sales/analytics reporting, never supplier records.
    """
    value = getattr(setting, "value", None)
    if not value or getattr(setting, "is_default", True):
        return None
    return (
        f"Default reporting period: {value}."
        " Use this for sales/analytics reporting questions that do not"
        " specify a time range. It never applies to supplier or purchase"
        " record questions: with no period named those read all recorded"
        " purchases, so omit days there."
    )


async def run_sales_analysis(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    agent_id: uuid.UUID,
    question: str,
    runner=None,
    history: list[dict] | None = None,
    actor_permissions: set[str] | frozenset[str] | None = None,
    user_id: uuid.UUID | None = None,
    # Where the owner is standing in the app, when the caller knows it.
    # Ranking hint for system-knowledge retrieval only («الزرار ده» means
    # the page in front of them); never an authority, never stored.
    current_path: str | None = None,
    # A live-stream turn hands this down so the answer reaches the reader as it is written. It
    # rides the write-out round only (see AgentRunner.run); ``None`` is the synchronous path.
    on_delta: Callable[[str], Awaitable[None]] | None = None,
    # Each finished tool outcome, in completion order (live voice streams
    # a finished part instead of waiting for the whole turn).
    on_tool_result=None,
    visual_numbers: tuple[str, ...] = (),
    spoken: bool = False,
    human_turn: bool = True,
    prefetched_context: str | None = None,
    prefetched_numbers: tuple[str, ...] = (),
    # Topic-scoped tool routing (Batch N): declared topics narrow the
    # offered si_* set (topics.py). None derives the topic from the
    # explicit ``current_path`` page context when the caller supplied
    # one; with neither, the full surface is offered as before. The
    # question's words never route — the model still decides.
    tool_topics: tuple[str, ...] | None = None,
) -> AnalysisResult:
    """One sales question → an evidence-backed answer (or a safe one).

    ``user_id`` is the person asking. It selects THEIR owner notes, which ride to the model in the
    untrusted-context slot. Absent (a scheduled job, an unknown asker) means no notes, never all."""
    from sqlalchemy import text as sa_text

    from app.modules.ai.gateway import AIGateway
    from app.modules.ai.runtime import AgentRunner

    # §settings: analytics_agent.enabled gates whether the agent runs at all.
    from app.modules.settings.service import SettingsService

    _settings = SettingsService(session, tenant_id)
    # One batched settings read for the whole turn: four sequential
    # resolve_many round-trips before the model even starts were pure
    # latency on every reply.
    _agent_settings = await _settings.resolve_many(
        [
            "analytics_agent.enabled",
            "analytics_agent.default_period",
            "analytics_agent.include_branches",
            "analytics_agent.min_confidence",
        ],
        with_history=False,
    )
    agent_enabled = _agent_settings["analytics_agent.enabled"].value
    if not agent_enabled:
        # Disabled is a system state, not an answer: raise the honest error
        # (chat lands a failed row with its reason, voice speaks the failure
        # instruction) instead of a hard-coded sentence dressed as the
        # assistant's own words.
        raise ExternalProviderError(
            "assistant is disabled in shop settings",
            details={"reason": "assistant_disabled"},
        )

    # The merchant zone is the one every fact's period is stamped through —
    # caller → tenant → deployment → UTC (analytics timekit, §6.5/P1-19). This
    # query used to COALESCE a hardcoded 'Africa/Cairo' over a NULL
    # tenants.timezone, and every tenant that never declared a zone then
    # failed its own evidence pack: the facts carried UTC, the pack demanded
    # Africa/Cairo, and validate_pack_inputs raised before the answer shipped.
    from app.modules.analytics.service import resolve_report_timezone

    merchant_tz = str(await resolve_report_timezone(session, tenant_id))
    tenant_row = (
        await session.execute(
            sa_text("SELECT COALESCE(currency, 'EGP'), dialect FROM tenants WHERE id = :tid"),
            {"tid": str(tenant_id)},
        )
    ).first()
    merchant_currency = tenant_row[0] if tenant_row else "EGP"
    style_directive = _system_directive_for(
        tenant_row[1] if tenant_row else None, merchant_currency, tenant_id, merchant_tz
    )
    # §settings: analytics_agent.default_period — a chosen period only;
    # see _default_period_hint for why the registry default stays silent.
    _period_hint = _default_period_hint(_agent_settings["analytics_agent.default_period"])
    if _period_hint:
        style_directive = (
            f"{style_directive}\n\n{_period_hint}" if style_directive else _period_hint
        )

    # §settings: analytics_agent.include_branches — scope the analysis to the
    # specified branch IDs. Empty = all branches. ENFORCED in code: the
    # turn binds scope.branch_scope around the runner below and every
    # branch-bearing read predicates on it; the directive only tells the
    # model what it will (not) see, it is not the control.
    include_branches = _agent_settings["analytics_agent.include_branches"].value
    if include_branches:
        branch_ids = ", ".join(str(b) for b in include_branches)
        _branch_hint = (
            f"Scope: analyse only these branch IDs: {branch_ids}."
            " Data from any other branch is excluded by the tools."
        )
        style_directive = (
            f"{style_directive}\n\n{_branch_hint}" if style_directive else _branch_hint
        )

    # Attach any tool the agent row does not have yet. Only the old /ai/sales route used to do
    # this, so an agent created before a tool existed never received it on the chat path: in
    # production 11 of 12 agents held three tools and answered "no stock data" with the stock tool
    # deployed. It adds the missing ones and never removes or re-enables anything.
    # The assistant knows FIHRIST itself, within the app's boundary
    # (HAMED, 2026-12-08): the boundary lines always ride, and the
    # knowledge chunks this question touches ride with them — a figures
    # question carries none and runs exactly as before. Trusted,
    # server-generated text, so it joins the system directive next to the
    # dialect. A knowledge failure must never cost the owner an answer.
    knowledge_chunks: list = []
    try:
        from app.modules.ai.system_knowledge import render_context

        knowledge_block, knowledge_chunks = render_context(question, current_path=current_path)
        style_directive = (
            f"{style_directive}\n\n{knowledge_block}" if style_directive else knowledge_block
        )
    except Exception:  # noqa: BLE001 - knowledge is a convenience, never a dependency
        logger.warning("si_knowledge.context_failed tenant=%s", tenant_id, exc_info=True)
        knowledge_chunks = []

    # Parallel composite preparation: tool provisioning (main session),
    # metric profile and owner notes (sibling sessions) are independent
    # reads — serially they were pure pre-model silence on every turn.
    profile, owner_notes = await _parallel_prep(
        session, tenant_id, agent_id=agent_id, user_id=user_id
    )

    if spoken:
        # Heard, not read: two short sentences, figure first. Same brain,
        # same tools, same facts — only the shape and the round budget
        # differ, because voice latency is silence in the owner's ear.
        _spoken = (
            "This answer will be SPOKEN aloud: at most two short sentences, "
            "the figure first, no lists — unless a tool result says to name "
            "every item (a complete low-stock list, say): completeness "
            "outranks brevity, so name them all, grouped, however many "
            "sentences that takes. Make the FIRST sentence very short — "
            "a few words carrying the figure — then put any detail in the "
            "second: speech starts at the first sentence, so a long first "
            "sentence is silence in the owner's ear. Call every tool you "
            "need in parallel in your first round; there is no second "
            "tool round."
        )
        style_directive = f"{style_directive}\n\n{_spoken}" if style_directive else _spoken
    if spoken and history:
        # Voice is heard, not read: the last two exchanges resolve «ده/منها»
        # follow-ups; twelve history lines only slow every model round.
        # The visual-card entry rides last and is kept.
        history = history[-5:] if len(history) > 5 else history
    runner = runner or AgentRunner(gateway=AIGateway())
    analysis_id = uuid.uuid4()
    from app.modules.analytics.events import emit_analysis_event

    _t_span = time.perf_counter()
    await emit_analysis_event(
        session,
        tenant_id,
        event_type="ai.analysis.started",
        analysis_id=analysis_id,
        run_id=None,
        payload={"question": question, "currency": merchant_currency},
    )
    _t_span = _note_span(_t_span, "analysis_started")
    # A message the shared guard would stop (it tries to change or read the assistant's own
    # instructions, or asks for another shop's data) must still be ANSWERED BY THE MODEL, in the
    # shop's voice: a fixed sentence is a prepared reply. The model must not read the hostile text
    # itself, so it is given a note about what happened instead of what was typed. The runner
    # screens whatever it is handed, and the note is written to pass that screen.
    held = _screen_inbound(question)
    note = note_for_the_model(held.reason) if held.decision != "allow" else None
    message_for_the_model = note or question
    result = None
    import asyncio

    _recorded_task = asyncio.create_task(
        _recorded_days_concurrent(session, tenant_id, actor_permissions=actor_permissions)
    )
    _t_runner = time.perf_counter()
    try:
        # A tool that covers several reads checks the permission of the read it was asked for, and
        # the shared runner does not hand it the asker's permissions, so they travel in a context
        # variable around the run. With none known the tool can only refuse (it fails closed).
        from app.modules.ai.agents.sales_intelligence.scope import branch_scope
        from app.modules.ai.agents.sales_intelligence.topics import topic_for_path

        _page_topic = topic_for_path(current_path)
        _tool_topics = tool_topics or ((_page_topic,) if _page_topic else None)
        with (
            _permissions.asking_with(
                actor_permissions,
                user_id=user_id,
                channel="voice" if spoken else "chat",
                human_turn=human_turn,
            ),
            branch_scope(include_branches),
        ):
            result = await runner.run(
                session,
                tenant_id,
                agent_id=agent_id,
                user_message=message_for_the_model,
                # No `system_prompt` here on purpose. `_resolve_system_prompt` ranks an
                # override above everything, so passing SI_SYSTEM_PROMPT would bypass
                # the tenant's own `[Tenant Instructions]` suffix. For this canonical
                # kind it composes the CURRENT definition base with that suffix, so
                # prompt fixes reach existing shops and merchant additions survive.
                history=history,
                actor_permissions=actor_permissions,
                # The owner's notes are free text, so they travel as UNTRUSTED context (a separate
                # user message the model is told is data), never in the system prompt and never
                # as system-owned facts.
                knowledge_context=(
                    "\n\n".join(
                        part
                        for part in (
                            owner_notes,
                            ("[Measured shop snapshot — system-owned facts]\n" + prefetched_context)
                            if prefetched_context
                            else None,
                        )
                        if part
                    )
                    or None
                ),
                # The dialect is trusted wording the server picked from a closed list, so it goes
                # in the system prompt; the notes above are free text and never do.
                style_directive=style_directive,
                on_delta=on_delta,
                on_tool_result=on_tool_result,
                max_tool_rounds_override=1 if spoken else None,
                # Two spoken sentences need no chat-sized output budget;
                # generation length is heard as waiting.
                max_output_tokens_override=320 if spoken else None,
                # One brain, one policy: voice is an interface, recorded
                # as the channel by the v2 kernel shadow wiring.
                channel="voice" if spoken else "chat",
                tool_topics=_tool_topics,
            )
    except Exception:
        _recorded_task.cancel()
        # A started event with no counterpart reads as "stuck forever" to
        # anything pairing them. Best-effort: a poisoned transaction (the
        # statement-timeout case the chat turn handler knows about) can refuse
        # even this write — the original failure is re-raised either way.
        try:
            await emit_analysis_event(
                session,
                tenant_id,
                event_type="ai.analysis.failed",
                analysis_id=analysis_id,
                run_id=None,
                payload={"question": question, "currency": merchant_currency},
            )
        except Exception:  # noqa: BLE001 — containment, never masks the run failure
            logger.warning(
                "ai.analysis.failed_event_unwritten analysis=%s", analysis_id, exc_info=True
            )
        raise

    _t_span = _note_span(_t_runner, "runner_wall")
    run_id = result.run_id
    _t_span = time.perf_counter()
    evidence = _rebuild_evidence(result.tool_calls_made)
    _recorded = await _recorded_task
    evidence["recorded_days"] = (
        _recorded
        if _recorded is not None
        else await _recorded_days(session, tenant_id, actor_permissions=actor_permissions)
    )

    # §settings: analytics_agent.min_confidence — filter findings below the
    # tenant's confidence threshold so low-certainty suggestions are excluded.
    min_confidence = _agent_settings["analytics_agent.min_confidence"].value
    if min_confidence is None:
        min_confidence = 0.7

    payloads = evidence["facts"]
    facts_contracts = _facts_to_contracts(payloads, timezone=merchant_tz)

    from app.modules.analytics.evidence import build_pack
    from app.modules.analytics.findings import build_findings

    store = (
        _store_from(
            facts_contracts,
            comparisons=evidence["comparisons"],
            dimensions=evidence["dimensions"],
            drivers=evidence["drivers"],
        )
        if facts_contracts
        else EvidenceStore()
    )
    findings = build_findings(store) if facts_contracts else []
    # §settings: analytics_agent.min_confidence — filter findings below threshold.
    _conf_order = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    _min_level = 3 if min_confidence >= 0.8 else (2 if min_confidence >= 0.5 else 1)
    findings = [f for f in findings if _conf_order.get(f.confidence, 0) >= _min_level]
    allowed = allowed_numbers_from_facts(evidence, findings)
    # The focused card's typed measured numbers (server-read, permission-
    # gated upstream) are measured facts for this turn, voice and chat.
    for _n in (*(visual_numbers or ()), *(prefetched_numbers or ())):
        if isinstance(_n, str) and _n.strip():
            allowed.add(_n.strip())
    # Arithmetic over the measured fact values (difference, percent change)
    # is provable like the values: «نزلت 100%» over two value reads carries
    # no comparison delta in evidence, and rejecting it made the rewrite
    # the whole answer for why-questions (live 2026-12-09).
    allowed |= derived_numbers_from_facts(evidence)
    # The net-after-returns figure code derives from two measured components
    # (delivered - processed refunds) is a proven number like any fact:
    # without it the gate refused «صافي 450» over a till that recorded
    # gross 560 and returns 110 (live 2026-12-08).
    _by_metric = {str(f.get("metric") or ""): f for f in payloads if isinstance(f, dict)}
    if {"delivered_revenue", "refund_amount"} <= set(_by_metric):
        try:
            _net = Decimal(str(_by_metric["delivered_revenue"]["value"])) - Decimal(
                str(_by_metric["refund_amount"]["value"])
            )
            allowed.add(format(_net.normalize(), "f"))
            allowed.add(str(_net))
        except Exception:  # noqa: BLE001 — no derived number on a parse failure
            pass
    # A figure the carried knowledge itself states (a plan price, a limit)
    # is proven exactly like a tool result; only this turn's chunks count.
    if knowledge_chunks:
        from app.modules.ai.system_knowledge import knowledge_numbers

        allowed |= knowledge_numbers(knowledge_chunks)
    # A figure measured on ONE item is not the shop's total. The presence gate accepts it because
    # it IS a fact; this set lets the validator refuse it when the sentence claims the whole shop.
    item_only = item_only_numbers(evidence)
    stock_totals = stock_scope_totals(evidence)
    evidence_hash = None
    pack = None
    if facts_contracts:
        # P1-12: the pack is validated against the timezone and currency the
        # facts were actually measured in. `build_pack` defaults to UTC/EGP, and
        # every fact rebuilt here carries the MERCHANT's zone — so a tenant that
        # set a zone failed validation at publish time, after the model call was
        # already paid for.
        pack = build_pack(
            store,
            CapabilityContext(tenant_id=tenant_id, profile=profile),
            question=question,
            timezone=merchant_tz,
            currency=merchant_currency,
        )
        evidence_hash = pack.content_hash

    _t_span = _note_span(_t_span, "evidence_pack")
    # The answer is the model's, or there is no answer. A draft the number
    # gate rejects is rewritten by the model once; a draft that still
    # cannot be proven, and a run that produced no draft at all after the
    # runner's retries, fail the turn honestly (chat: failed row + retry;
    # voice: the spoken failure note). No deterministic floor states the
    # figures in the assistant's place.
    guardrail_reason: str | None = None
    if not (result.content or "").strip():
        reason = (held.reason if note else None) or result.guardrail_reason or "model_failed"
        logger.warning("si.answer_missing tenant=%s reason=%s", tenant_id, reason)
        raise ExternalProviderError(
            "assistant model produced no answer",
            details={"reason": reason},
        )
    problems = validate_answer(
        result.content,
        allowed,
        findings,
        period_dates=period_dates_from_evidence(evidence),
        yearless_dates=period_dates_from_evidence(evidence, boundaries_only=True),
        recorded_dates=recorded_days_from_evidence(evidence),
        item_only=item_only,
        stock_totals=stock_totals,
        window_days=window_days_from_evidence(evidence),
        labelled_facts=labelled_item_facts(evidence),
        typed_facts=typed_evidence_from_facts(evidence),
    )
    rewritten: str | None = None
    if problems:
        logger.warning("si.answer_rejected tenant=%s problems=%s", tenant_id, problems)
        # one rewrite by the model before the turn is failed
        rewritten, rewrite_tokens = await regenerate_on_rejected_answer(
            session,
            tenant_id,
            agent_id=agent_id,
            run_id=result.run_id,
            history=history,
            draft=result.content,
            problems=problems,
            evidence=evidence,
            allowed_numbers=allowed,
            findings=findings,
            tool_calls_made=result.tool_calls_made,
            question=question,
            style_directive=style_directive,
        )
        if rewrite_tokens is not None:
            await _book_regen_usage(session, tenant_id, agent_id, result, rewrite_tokens)
    if problems and rewritten is None:
        raise ExternalProviderError(
            "assistant answer could not be grounded in measured data",
            details={"reason": "si_response_invalid", "problems": problems[:5]},
        )
    outcome = Outcome.ANSWERED
    # The validated text ships byte-identical: no post-gate regex rewrite.
    # Internal identifiers are a gate problem the model rewrites itself.
    answer = rewritten if rewritten is not None else result.content

    _t_span = _note_span(_t_span, "number_gate")
    saved_evidence_id = None
    # Provenance never invents an alias: unknown stays unknown (None).
    model_name = getattr(result, "model", None)
    provider_name = getattr(result, "provider", None) or "platform"
    agent_ver = getattr(result, "agent_version", 1)
    if pack is not None:
        from app.modules.analytics.persistence import save_analysis

        _t_save = time.perf_counter()
        saved_evidence_id = await save_analysis(
            session,
            tenant_id,
            question=question,
            outcome=outcome.value,
            pack=pack,
            findings=findings,
            run_id=result.run_id,
            model=model_name,
            # P1-12: provenance the stored answer can be audited against.
            provider=provider_name,
            model_version=getattr(result, "model_name", None),
            prompt_version=str(agent_ver),
        )

        chat_trace.note_ms("save_analysis", (time.perf_counter() - _t_save) * 1000)
    _t_emit = time.perf_counter()
    await emit_analysis_event(
        session,
        tenant_id,
        event_type="ai.analysis.completed",
        analysis_id=analysis_id,
        run_id=run_id,
        payload={
            "outcome": outcome.value,
            "findings": len(findings),
        },
    )
    chat_trace.note_ms("emit_event", (time.perf_counter() - _t_emit) * 1000)
    return AnalysisResult(
        outcome=outcome,
        answer=answer,
        findings=findings,
        facts=payloads,
        evidence_hash=evidence_hash,
        analysis_id=analysis_id,
        saved_evidence_id=saved_evidence_id,
        run_id=run_id,
        tool_calls_made=result.tool_calls_made,
        guardrail_reason=guardrail_reason,
        provider=provider_name,
        model=model_name,
        # The concrete model behind the alias; AgentRunResult.model_name is the
        # run's own record of what answered, not what was asked for.
        model_version=getattr(result, "model_name", None),
        agent_version=agent_ver,
        prompt_version=str(agent_ver),
        show_kpi_cards=bool(payloads),
        card_facts=_card_facts_for(payloads, evidence["tool_results"]),
        chart_blocks=evidence.get("charts") or [],
        currency=merchant_currency,
    )


async def _record_run_output(
    session: AsyncSession, run_id: uuid.UUID | None, key: str, value: dict
) -> None:
    """Merge one observability key into the run row's output.

    The runner finalized (but did not commit) the AgentRun row in this same
    transaction, so the merge is a plain dict update + flush — no second
    session, no race with the run's own write.
    """
    if run_id is None:
        return
    from app.modules.ai.models import AgentRun

    row = await session.get(AgentRun, run_id)
    if row is None:
        return
    output = dict(row.output or {})
    output[key] = value
    row.output = output
    await session.flush()


def _store_from(
    facts: dict[str, MetricFact],
    *,
    comparisons: list[dict] | None = None,
    dimensions: list[dict] | None = None,
    drivers: list[dict] | None = None,
) -> EvidenceStore:
    """Wrap rebuilt evidence in the store shape the findings builder reads."""
    store = EvidenceStore()
    for fact_id, fact in facts.items():
        store.facts[fact_id] = fact

    for idx, c in enumerate(comparisons or []):
        left_id = c.get("left_fact_id", "")
        right_id = c.get("right_fact_id", "")
        if left_id in store.facts and right_id in store.facts:
            ref = f"C{idx + 1}"
            store.comparisons[ref] = Comparison(
                label=c.get("label", ""),
                left_fact_id=left_id,
                right_fact_id=right_id,
                delta=Decimal(str(c.get("delta", 0))),
                delta_pct=Decimal(str(c["delta_pct"])) if c.get("delta_pct") is not None else None,
            )

    for drv_idx, drv in enumerate(drivers or []):
        ord_contrib = Decimal(str(drv.get("orders_contribution", 0)))
        aov_contrib = Decimal(str(drv.get("aov_contribution", 0)))
        tot_delta = Decimal(str(drv.get("total_delta", 0)))
        if ord_contrib + aov_contrib == tot_delta:
            ref = f"D{drv_idx + 1}"
            store.drivers[ref] = DriverResult(
                kind=drv.get("kind", "orders_vs_aov"),
                orders_contribution=ord_contrib,
                aov_contribution=aov_contrib,
                total_delta=tot_delta,
            )

    return store
